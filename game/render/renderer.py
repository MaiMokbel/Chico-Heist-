"""The rendering layer: the ONLY file in the project that talks to OpenGL.

This uses "legacy" (fixed-function) OpenGL: we describe shapes with
glBegin / glVertex2f / glEnd and set colors with glColor4f. It is older than
modern shader-based OpenGL, but it is short and easy to read, which makes it
a good way to learn. Every OpenGL call is written as `gl.something(...)` so
you can spot them at a glance.

The Renderer knows nothing about game rules and never decides WHERE things
are: it reads positions from a TileMap (game/world/tilemap.py) and draws them.
Creating the window and its OpenGL context is the job of the Game class; the
Renderer must be created AFTER that window exists.

(pygame.font is used in one place only: to turn room-name text into an image
that OpenGL can draw as a texture.)
"""

import logging
import math
from contextlib import contextmanager

import OpenGL.GL as gl
import pygame

from game import settings
from game.chat_ui import SPEAKER_CHICO, SPEAKER_PLAYER, SPEAKER_SYSTEM
from game.render import route_drawing
from game.render.lighting import glow_polygon, lamp_furniture, lamp_polygon, light_fan
from game.render.minimap import minimap_rect, viewport_y
from game.world.tilemap import TILE_DOOR, TILE_FLOOR, TILE_WALL

GENERATED_END_HINT = "R replays this level, G new level, ESC menu"

logger = logging.getLogger(__name__)

# Sizes of drawing details, in pixels.
WALL_EDGE_THICKNESS = 4      # light rim along the floor side of a wall
FLOOR_SHADOW_THICKNESS = 6   # soft shadow on floors next to a wall
FURNITURE_INSET = 2          # gap between furniture and its tile edges
FURNITURE_SHADOW_OFFSET = 3  # how far furniture shadows reach
LABEL_PADDING = (8, 3)       # (left/right, top/bottom) around room names


# --- Small pure helpers (no OpenGL, so they can be unit-tested) -----------------

def color_to_float(color):
    """Convert an (r, g, b) color from 0-255 values to 0.0-1.0 values.

    OpenGL colors use the range 0.0 to 1.0, but 0-255 is friendlier to read
    in settings.py.
    """
    red, green, blue = color
    return red / 255.0, green / 255.0, blue / 255.0


def shade(color, amount):
    """Lighten (positive amount) or darken (negative) an RGB color."""
    return tuple(max(0, min(255, channel + amount)) for channel in color[:3])


# --- Tiny drawing tools (all pixel coordinates; they only call OpenGL) ---------

def _set_color(color):
    """Set the current drawing color from a 3- or 4-value 0-255 tuple."""
    red, green, blue = color_to_float(color[:3])
    alpha = color[3] / 255.0 if len(color) == 4 else 1.0
    gl.glColor4f(red, green, blue, alpha)


def _quad(x, y, width, height):
    """Send the four corners of a rectangle. Must be called between
    glBegin(GL_QUADS) and glEnd(); lets many rectangles share one glBegin."""
    gl.glVertex2f(x, y)                   # top-left
    gl.glVertex2f(x + width, y)           # top-right
    gl.glVertex2f(x + width, y + height)  # bottom-right
    gl.glVertex2f(x, y + height)          # bottom-left


def _rect(x, y, width, height, color):
    """Fill one rectangle. (x, y) is its top-left corner."""
    _set_color(color)
    gl.glBegin(gl.GL_QUADS)
    _quad(x, y, width, height)
    gl.glEnd()


def _outline(x, y, width, height, color, thickness=2):
    """Draw just the border of a rectangle, from four thin filled rectangles."""
    _rect(x, y, width, thickness, color)
    _rect(x, y + height - thickness, width, thickness, color)
    _rect(x, y, thickness, height, color)
    _rect(x + width - thickness, y, thickness, height, color)


def _circle(center_x, center_y, radius, color, segments=24):
    """Fill a circle (a fan of thin triangles around the center)."""
    _set_color(color)
    gl.glBegin(gl.GL_TRIANGLE_FAN)
    gl.glVertex2f(center_x, center_y)
    for step in range(segments + 1):
        angle = 2 * math.pi * step / segments
        gl.glVertex2f(center_x + math.cos(angle) * radius,
                      center_y + math.sin(angle) * radius)
    gl.glEnd()


def _ring(center_x, center_y, inner_radius, outer_radius, color, segments=32):
    """Fill the band between two circles (a circle outline of any thickness)."""
    _set_color(color)
    gl.glBegin(gl.GL_TRIANGLE_STRIP)
    for step in range(segments + 1):
        angle = 2 * math.pi * step / segments
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        gl.glVertex2f(center_x + cos_a * inner_radius, center_y + sin_a * inner_radius)
        gl.glVertex2f(center_x + cos_a * outer_radius, center_y + sin_a * outer_radius)
    gl.glEnd()


def _oriented_rect(center_x, center_y, dir_x, dir_y, length, width, color):
    """Fill a rectangle that points along the unit vector (dir_x, dir_y).

    `length` is measured along that direction and `width` across it.
    """
    side_x, side_y = -dir_y, dir_x  # perpendicular to the direction
    half_length, half_width = length / 2, width / 2
    _set_color(color)
    gl.glBegin(gl.GL_QUADS)
    for along, across in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        gl.glVertex2f(center_x + dir_x * half_length * along + side_x * half_width * across,
                      center_y + dir_y * half_length * along + side_y * half_width * across)
    gl.glEnd()


def _box(x, y, width, height, color):
    """The base of most furniture: soft shadow, filled body, darker outline.

    Returns the (x, y, width, height) of the body so decorations can be
    drawn inside it.
    """
    x += FURNITURE_INSET
    y += FURNITURE_INSET
    width -= 2 * FURNITURE_INSET
    height -= 2 * FURNITURE_INSET
    offset = FURNITURE_SHADOW_OFFSET
    _rect(x + offset, y + offset, width, height, settings.COLOR_SHADOW)
    _rect(x, y, width, height, color)
    _outline(x, y, width, height, shade(color, -45))
    return x, y, width, height


def _round_piece(x, y, width, height, color, radius_scale):
    """Shadow + outlined circle centered in a rectangle (chairs, plants, bins)."""
    center_x, center_y = x + width / 2, y + height / 2
    radius = min(width, height) * radius_scale
    _circle(center_x + FURNITURE_SHADOW_OFFSET - 1, center_y + FURNITURE_SHADOW_OFFSET - 1,
            radius, settings.COLOR_SHADOW)
    _circle(center_x, center_y, radius + 2, shade(color, -45))
    _circle(center_x, center_y, radius, color)
    return center_x, center_y, radius


# --- Furniture drawings -------------------------------------------------------
# Each function draws one furniture TYPE inside the rectangle (x, y, w, h)
# given in pixels. `tile` is the tile size. Types without their own function
# are drawn as a plain box.

def _draw_box_furniture(x, y, width, height, color, tile):
    _box(x, y, width, height, color)


def _draw_drawer_lines(bx, by, bw, bh, color, tile):
    """Seams between drawers/doors, one per tile along the long side."""
    line_color = shade(color, -40)
    if bw >= bh:
        for i in range(1, int(bw // tile) + 1):
            _rect(bx + i * tile - FURNITURE_INSET - 1, by + 2, 2, bh - 4, line_color)
    else:
        for i in range(1, int(bh // tile) + 1):
            _rect(bx + 2, by + i * tile - FURNITURE_INSET - 1, bw - 4, 2, line_color)


def _draw_cabinet(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    _draw_drawer_lines(bx, by, bw, bh, color, tile)


def _draw_rug(x, y, width, height, color, tile):
    # Rugs lie flat on the floor, so no shadow and no thick outline.
    _rect(x + 2, y + 2, width - 4, height - 4, color)
    _outline(x + 2, y + 2, width - 4, height - 4, shade(color, -40), 3)
    _outline(x + 9, y + 9, width - 18, height - 18, shade(color, 28), 2)


def _draw_sofa(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    back = tile * 0.6
    arm = tile * 0.5
    seat_height = bh - back
    _rect(bx, by + seat_height, bw, back, shade(color, -35))  # backrest (bottom)
    _rect(bx, by, arm, seat_height, shade(color, -20))        # left arm
    _rect(bx + bw - arm, by, arm, seat_height, shade(color, -20))
    cushions = max(1, int(width // (tile * 2)))
    cushion_width = (bw - 2 * arm) / cushions
    for i in range(cushions):
        _rect(bx + arm + i * cushion_width + 2, by + 3,
              cushion_width - 4, seat_height - 6, shade(color, 20))


def _draw_armchair(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    back = tile * 0.5
    seat_height = bh - back
    _rect(bx, by + seat_height, bw, back, shade(color, -35))  # backrest (bottom)
    _rect(bx + 3, by + 3, bw - 6, seat_height - 6, shade(color, 20))  # seat cushion


def _draw_bed(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    head = tile * 0.4
    _rect(bx, by, bw, head, settings.COLOR_WOOD_DARK)         # headboard
    pillow_width = (bw - 3 * 6) / 2
    for i in range(2):
        pillow_x = bx + 6 + i * (pillow_width + 6)
        _rect(pillow_x, by + head + 5, pillow_width, tile * 0.8, (255, 255, 255))
        _outline(pillow_x, by + head + 5, pillow_width, tile * 0.8, (205, 205, 212), 2)
    blanket_top = by + head + tile * 1.3
    _rect(bx, blanket_top, bw, by + bh - blanket_top, settings.COLOR_BLANKET)
    _rect(bx, blanket_top, bw, 8, shade(settings.COLOR_BLANKET, 30))  # folded edge


def _draw_plant(x, y, width, height, color, tile):
    center_x, center_y, radius = _round_piece(x, y, width, height, color, 0.42)
    _circle(center_x - 3, center_y - 3, radius * 0.5, shade(color, 30))
    _circle(center_x + 4, center_y + 4, radius * 0.25, settings.COLOR_WOOD_DARK)


def _draw_chair(x, y, width, height, color, tile):
    _round_piece(x, y, width, height, color, 0.34)


def _draw_bin(x, y, width, height, color, tile):
    center_x, center_y, radius = _round_piece(x, y, width, height, color, 0.36)
    _circle(center_x, center_y, radius * 0.55, shade(color, -30))


def _draw_stove(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    radius = min(bw, bh) * 0.17
    for fx in (0.27, 0.73):
        for fy in (0.27, 0.73):
            _circle(bx + bw * fx, by + bh * fy, radius, (48, 50, 58))
            _circle(bx + bw * fx, by + bh * fy, radius * 0.45, (210, 90, 70))


def _draw_sink(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    _rect(bx + 6, by + 6, bw - 12, bh - 12, (164, 206, 232))
    _outline(bx + 6, by + 6, bw - 12, bh - 12, (120, 160, 190), 2)
    _circle(bx + bw / 2, by + 11, 3, (150, 156, 166))         # the tap


def _draw_fridge(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    _rect(bx + bw - 9, by + 7, 4, bh - 14, (150, 164, 176))   # handle
    _rect(bx + 4, by + bh * 0.4, bw - 16, 2, shade(color, -40))  # door seam


def _draw_tv_stand(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    _rect(bx + 5, by + 4, bw - 10, bh - 8, (126, 156, 186))   # the screen
    _rect(bx + 9, by + 6, bw * 0.3, 3, (196, 220, 240))       # a bit of shine


def _draw_bookshelf(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    books = settings.COLOR_BOOKS
    for i in range(int((bw - 6) // 7)):
        _rect(bx + 3 + i * 7, by + 3, 5, bh - 6, books[i % len(books)])


def _draw_desk(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    laptop_x, laptop_y = bx + bw * 0.38, by + bh * 0.22
    _rect(laptop_x, laptop_y, tile * 0.95, tile * 0.65, (62, 66, 76))
    _rect(laptop_x + 3, laptop_y + 3, tile * 0.95 - 6, tile * 0.65 - 12, (150, 190, 230))
    _circle(bx + bw * 0.82, by + bh * 0.5, 5, (240, 240, 240))   # a coffee mug


def _draw_safe(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    center_x, center_y = bx + bw / 2, by + bh / 2
    _circle(center_x, center_y, min(bw, bh) * 0.32, (84, 90, 102))
    _circle(center_x, center_y, min(bw, bh) * 0.2, (196, 202, 210))
    _rect(center_x - 1, center_y - min(bw, bh) * 0.2, 2, min(bw, bh) * 0.2, (60, 64, 72))


def _draw_nightstand(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    _circle(bx + bw / 2, by + bh / 2, min(bw, bh) * 0.28, (250, 226, 140))  # a lamp


def _draw_wardrobe(x, y, width, height, color, tile):
    bx, by, bw, bh = _box(x, y, width, height, color)
    seam_color = shade(color, -40)
    if bh >= bw:
        _rect(bx + bw / 2 - 1, by + 2, 2, bh - 4, seam_color)
    else:
        _rect(bx + 2, by + bh / 2 - 1, bw - 4, 2, seam_color)


def _draw_coat_rack(x, y, width, height, color, tile):
    center_x, center_y, radius = _round_piece(x, y, width, height, color, 0.3)
    _circle(center_x, center_y, radius * 0.45, shade(color, 40))


_FURNITURE_DRAWERS = {
    "rug": _draw_rug,
    "sofa": _draw_sofa,
    "armchair": _draw_armchair,
    "bed": _draw_bed,
    "plant": _draw_plant,
    "chair": _draw_chair,
    "bin": _draw_bin,
    "stove": _draw_stove,
    "sink": _draw_sink,
    "fridge": _draw_fridge,
    "tv_stand": _draw_tv_stand,
    "bookshelf": _draw_bookshelf,
    "desk": _draw_desk,
    "safe": _draw_safe,
    "nightstand": _draw_nightstand,
    "wardrobe": _draw_wardrobe,
    "coat_rack": _draw_coat_rack,
    "dresser": _draw_cabinet,
    "filing_cabinet": _draw_cabinet,
    "shoe_cabinet": _draw_cabinet,
}


# --- Guards, flashlight beams and alert markers -------------------------------------
# These read a Guard's public fields (position, facing, vision polygon, state)
# and draw them. Nothing here decides what a guard can see.

def _draw_beam(polygon, vision_range, alert):
    """Draw a flashlight beam as a fan of triangles from the guard to each ray's end.

    The polygon already stops at walls and solid furniture (see vision.py).
    The beam is strongest next to the guard and fades toward full range; a
    ray that ends at a nearby wall is therefore bright there, like light on a
    close surface. It turns red once the guard has spotted the thief.
    """
    if len(polygon) < 3:
        return
    origin_x, origin_y = polygon[0]
    color = settings.COLOR_VISION_ALERT if alert else settings.COLOR_VISION
    near, far = settings.VISION_ALPHA_NEAR, settings.VISION_ALPHA_FAR

    gl.glBegin(gl.GL_TRIANGLE_FAN)
    _set_color((*color, near))
    gl.glVertex2f(origin_x, origin_y)
    for x, y in polygon[1:]:
        fraction = min(math.hypot(x - origin_x, y - origin_y) / vision_range, 1.0)
        _set_color((*color, near + (far - near) * fraction))
        gl.glVertex2f(x, y)
    gl.glEnd()


def _draw_guard_figure(guard):
    """A top-down guard: navy uniform, gold studs, a cap with a visor and badge,
    and a flashlight held out in the right hand, all turned to face guard.facing."""
    x, y = guard.x, guard.y
    face_x, face_y = guard.facing
    side_x, side_y = -face_y, face_x  # the guard's right-hand side
    radius = guard.width / 2
    alert = guard.is_spotting

    _circle(x + 2, y + 3, radius + 1, settings.COLOR_SHADOW)                     # shadow
    _circle(x, y, radius + 1.5, settings.COLOR_GUARD_UNIFORM_DARK)               # outline
    _circle(x, y, radius, settings.COLOR_GUARD_UNIFORM)                          # shoulders

    for side in (-1, 1):                                                         # gold studs
        _circle(x + side_x * side * radius * 0.72 - face_x * 2,
                y + side_y * side * radius * 0.72 - face_y * 2, 2.2, settings.COLOR_GUARD_GOLD)

    # Left hand, and the right hand holding the flashlight out in front.
    _circle(x - side_x * radius * 0.85 + face_x * 3,
            y - side_y * radius * 0.85 + face_y * 3, 3.2, settings.COLOR_GUARD_SKIN)
    hand_x = x + side_x * radius * 0.85 + face_x * 3
    hand_y = y + side_y * radius * 0.85 + face_y * 3
    _oriented_rect(hand_x + face_x * 6, hand_y + face_y * 6, face_x, face_y,
                   12, 4.5, settings.COLOR_FLASHLIGHT)
    _circle(hand_x + face_x * 12.5, hand_y + face_y * 12.5, 3, settings.COLOR_FLASHLIGHT_LENS)
    _circle(hand_x, hand_y, 3.2, settings.COLOR_GUARD_SKIN)

    # Head, then the cap on top of it. The cap turns red when the thief is spotted.
    head_x, head_y = x + face_x, y + face_y
    cap = settings.COLOR_GUARD_CAP_ALERT if alert else settings.COLOR_GUARD_CAP
    _circle(head_x, head_y, radius * 0.66, settings.COLOR_GUARD_SKIN)
    _circle(head_x - face_x * 1.5, head_y - face_y * 1.5, radius * 0.62, cap)
    _oriented_rect(head_x + face_x * radius * 0.55, head_y + face_y * radius * 0.55,
                   face_x, face_y, 5, radius * 1.0, shade(cap, -25))             # visor
    _circle(head_x + face_x * 0.5, head_y + face_y * 0.5, 1.8, settings.COLOR_GUARD_GOLD)  # badge


def _draw_alert_bubble(center_x, center_y, scale=1.0):
    """A red speech bubble with a white "!", pointing down at what is below it."""
    radius = 9 * scale
    _set_color(settings.COLOR_ALERT)
    gl.glBegin(gl.GL_TRIANGLES)                                  # the pointer under the bubble
    gl.glVertex2f(center_x - 4 * scale, center_y + radius * 0.7)
    gl.glVertex2f(center_x + 4 * scale, center_y + radius * 0.7)
    gl.glVertex2f(center_x, center_y + radius + 6 * scale)
    gl.glEnd()
    _circle(center_x, center_y, radius + 1.5 * scale, (255, 255, 255))
    _circle(center_x, center_y, radius, settings.COLOR_ALERT)
    _rect(center_x - 1.4 * scale, center_y - 5.5 * scale, 2.8 * scale, 6.5 * scale,
          (255, 255, 255))                                       # the stroke of the "!"
    _circle(center_x, center_y + 5 * scale, 1.7 * scale, (255, 255, 255))  # and its dot


# --- The Renderer --------------------------------------------------------------

class Renderer:
    """Sets up 2D OpenGL drawing and draws each frame's graphics."""

    def __init__(self, width, height):
        self.width = width
        self.height = height

        self._tilemap = None
        self._map_list = None       # OpenGL display list: floors, doors, rugs (the ground)
        self._foreground_list = None  # display list: walls and solid furniture, drawn after the beams
        self._minimap_list = None   # display list: the minimap's floors, walls, furniture, exit
        self._map_offset = (0, 0)   # where the map's top-left corner sits on screen
        self._font = pygame.font.Font(None, settings.LABEL_FONT_SIZE)
        self._textures = {}         # label text -> (texture id, width, height)
        self._dynamic_textures = {} # (text, color, size) -> (texture id, width, height)
        self._labels = []           # (text, center_x, center_y) in map pixels
        self.camera = None          # Follow mode: a game.camera.Camera; None = the whole map
        # Darkness mode (optional, visual only).
        self.darkness_on = False
        self._lamps = []            # lamp light polygons of this map, made once in load_map
        self._glow_cache = {}       # owner -> (position, polygon): glows are re-cast only on a move

        self._init_opengl()
        self.darkness_supported = self._check_darkness_support()

    @property
    def map_offset(self):
        """Where the map's top-left corner sits on screen, as (x, y) pixels."""
        return self._map_offset

    def _init_opengl(self):
        """One-time OpenGL setup. Requires an existing OpenGL context."""
        # Use the whole window as the drawing area.
        gl.glViewport(0, 0, self.width, self.height)

        # PROJECTION matrix: how the scene is mapped onto the screen.
        # glOrtho(left, right, bottom, top, near, far) makes a flat 2D view.
        # We pass bottom=height and top=0 so that (0, 0) is the TOP-LEFT
        # corner and y grows downward, just like Pygame and tile grids.
        # After this, one OpenGL unit equals exactly one screen pixel.
        gl.glMatrixMode(gl.GL_PROJECTION)
        gl.glLoadIdentity()
        gl.glOrtho(0, self.width, self.height, 0, -1, 1)

        # MODELVIEW matrix: how objects are positioned. We leave it as the
        # identity matrix, meaning "draw exactly where I say".
        gl.glMatrixMode(gl.GL_MODELVIEW)
        gl.glLoadIdentity()

        # A flat 2D game has no use for depth testing (3D "what is in front").
        gl.glDisable(gl.GL_DEPTH_TEST)

        # Blending lets colors with alpha < 255 (shadows, label backgrounds)
        # mix with whatever is already on screen instead of replacing it.
        gl.glEnable(gl.GL_BLEND)
        gl.glBlendFunc(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA)

    # --- Per-frame calls ----------------------------------------------------

    def begin_frame(self):
        """Clear the previous frame. Call once at the start of each frame."""
        gl.glClearColor(*color_to_float(settings.COLOR_BACKGROUND), 1.0)
        gl.glClear(gl.GL_COLOR_BUFFER_BIT)

    @contextmanager
    def _map_space(self):
        """Draw in "map pixels" while inside a `with` block.

        The origin is moved to the map's top-left corner, so tile (x, y) starts
        at x*32, y*32, and the centering offset is applied automatically.
        """
        gl.glPushMatrix()
        self._apply_map_transform()
        try:
            yield
        finally:
            gl.glPopMatrix()

    def set_camera(self, camera):
        """Follow mode: draw the map through this game.camera.Camera. None = Full map."""
        self.camera = camera

    def _apply_map_transform(self):
        """Multiply the map transform onto the MODELVIEW matrix (call between
        glPushMatrix and glPopMatrix, so it is undone afterwards).

        Full map: one translation to where the map sits in the window (as always).
        Follow: zoom in around the camera's point. OpenGL applies these calls to each
        vertex in REVERSE order (the last call first), so read them bottom-up:
          3. glTranslatef(screen centre + shake): put that point in the middle of the
             window (plus this frame's shake, in screen pixels).
          2. glScalef(zoom): make everything zoom times bigger around that point.
          1. glTranslatef(-camera): move the map so the camera's point is at (0, 0).
        Together: screen = centre + shake + (map point - camera) * zoom, the same as
        Camera.map_to_screen (which leaves out the shake).
        """
        camera = self.camera
        if camera is None:
            gl.glTranslatef(*self._map_offset, 0)
            return
        shake_x, shake_y = camera.shake
        gl.glTranslatef(self.width / 2 + shake_x, self.height / 2 + shake_y, 0)   # 3.
        gl.glScalef(camera.zoom, camera.zoom, 1)                                  # 2.
        gl.glTranslatef(-camera.x, -camera.y, 0)                                  # 1.

    def draw_map(self):
        """Draw the whole loaded map, centered in the window.

        The map is drawn in two layers so things can be slipped in between
        (the guards' flashlight beams). Callers that want that call
        draw_ground(), then the beams, then draw_foreground(); this method
        simply does the two layers back to back.
        """
        self.draw_ground()
        self.draw_foreground()

    def draw_ground(self):
        """Draw everything lying flat on the floor: floors, doors, the exit mat, rugs."""
        if self._tilemap is None:
            return
        with self._map_space():
            gl.glCallList(self._map_list)  # replay the pre-recorded ground

    def draw_foreground(self):
        """Draw what stands up from the floor: walls and solid furniture, then room names.

        Drawn after the flashlight beams, so a beam never appears to shine
        across a wall or over a piece of furniture.
        """
        if self._tilemap is None:
            return
        with self._map_space():
            gl.glCallList(self._foreground_list)
            self._draw_labels()

    def draw_player(self, player):
        """Draw the thief on top of the map. Call this AFTER draw_map().

        The player moves every frame, so unlike the map it is not recorded in
        the display list: it is just a handful of circles redrawn each frame.
        """
        if self._tilemap is None:
            return
        gl.glPushMatrix()
        # Same transform as draw_map, so the player's map-pixel position
        # lines up with the tiles underneath.
        self._apply_map_transform()

        x, y = player.x, player.y
        face_x, face_y = player.facing  # which way the thief is looking
        radius = player.width / 2

        _circle(x + 2, y + 3, radius, settings.COLOR_SHADOW)               # shadow
        _circle(x, y, radius + 1.5, shade(settings.COLOR_PLAYER_BODY, -25))  # outline
        _circle(x, y, radius, settings.COLOR_PLAYER_BODY)                  # shoulders
        _circle(x - face_x * 1.5, y - face_y * 1.5, radius * 0.7,
                settings.COLOR_PLAYER_ACCENT)                              # scarf, behind
        _circle(x + face_x * 1.5, y + face_y * 1.5, radius * 0.62,
                settings.COLOR_PLAYER_HEAD)                                # beanie
        _circle(x + face_x * radius * 0.5, y + face_y * radius * 0.5, radius * 0.3,
                settings.COLOR_PLAYER_FACE)                                # face, on the facing side

        gl.glPopMatrix()

    def draw_vision_cones(self, guards):
        """Draw every guard's flashlight beam. Call after draw_ground() and before
        draw_foreground(), so walls and furniture end up on top of the beams."""
        if self._tilemap is None:
            return
        with self._map_space():
            for guard in guards:
                _draw_beam(guard.vision_polygon, guard.vision_range, guard.is_spotting)

    def draw_guards(self, guards):
        """Draw the guards themselves."""
        if self._tilemap is None:
            return
        with self._map_space():
            for guard in guards:
                _draw_guard_figure(guard)

    def draw_alerts(self, guards, player):
        """Draw the "!" warnings. Call last, so nothing covers them.

        A bubble floats above every guard that has spotted the thief, and the
        thief gets a pulsing red ring and a bubble of their own, so the player
        knows immediately that they have been seen.
        """
        spotting = [guard for guard in guards if guard.is_spotting]
        if not spotting or self._tilemap is None:
            return
        pulse = 0.5 + 0.5 * math.sin(pygame.time.get_ticks() / 1000.0 * 10)  # 0..1, ~1.6 Hz
        with self._map_space():
            for guard in spotting:
                _draw_alert_bubble(guard.x, guard.y - guard.height / 2 - 16)
            radius = player.width / 2
            _ring(player.x, player.y, radius + 3 + 2 * pulse, radius + 6 + 3 * pulse,
                  (*settings.COLOR_ALERT, 150 + 90 * pulse))
            _draw_alert_bubble(player.x, player.y - radius - 18, scale=1.0 + 0.15 * pulse)

    # --- Darkness mode: a light mask in the alpha channel -----------------------
    #
    # How it works (all legacy OpenGL, no shaders):
    #   a) Write a "darkness amount" into the ALPHA channel of every pixel on screen.
    #      The colours of the world already drawn are left alone.
    #   b) Draw every light into that alpha channel too, as a fan: alpha 0 (= no
    #      darkness) at its centre, growing to the darkness amount at its edge.
    #   c) Draw one black quad over the screen whose strength at each pixel is read
    #      FROM the alpha channel: dark where no light reached, clear where it did.
    #   d) Put every OpenGL setting back exactly as _init_opengl left it.
    # The HUD, chat and menus are drawn afterwards, so they are never dark.

    def _check_darkness_support(self):
        """Darkness needs alpha bits in the framebuffer (the mask is stored there) and
        glBlendEquation (for GL_MIN). Checked once at startup; never raises."""
        try:
            bits = gl.glGetIntegerv(gl.GL_ALPHA_BITS)
            bits = int(bits[0]) if hasattr(bits, "__len__") else int(bits)
            has_blend_equation = bool(gl.glBlendEquation)
        except Exception:
            bits, has_blend_equation = 0, False
        if bits <= 0 or not has_blend_equation:
            logger.warning("Darkness mode is not supported here (alpha bits: %s, glBlendEquation: %s)",
                           bits, has_blend_equation)
            return False
        return True

    def set_darkness(self, on):
        """Turn darkness mode on or off (Settings). Ignored if it is not supported."""
        self.darkness_on = bool(on) and self.darkness_supported

    def draw_darkness(self, guards, player, mission):
        """Darken the world except where light falls. Call after the world and the
        alerts, BEFORE the HUD and the chat. Does nothing when darkness is off."""
        if not self.darkness_on or self._tilemap is None:
            return
        # Flashlights: the very polygons draw_vision_cones drew this frame (no new rays).
        lights = [light_fan(guard.vision_polygon, guard.vision_range) for guard in guards]
        for guard in guards:                    # a small glow, so a guard is always visible
            polygon = self._glow(("guard", guard.id), guard.x, guard.y,
                                 settings.GUARD_GLOW_RADIUS, settings.GUARD_GLOW_RAY_COUNT)
            lights.append(light_fan(polygon, settings.GUARD_GLOW_RADIUS))
        polygon = self._glow("thief", player.x, player.y,
                             settings.THIEF_LIGHT_RADIUS, settings.LIGHT_RAY_COUNT)
        lights.append(light_fan(polygon, settings.THIEF_LIGHT_RADIUS))
        lights += [light_fan(polygon, settings.LAMP_LIGHT_RADIUS) for polygon in self._lamps]

        try:
            self._fill_darkness()                       # a) screen pixels
            with self._map_space():                     # b) lights are in map pixels
                self._draw_lights(lights)
            self._apply_darkness()                      # c) screen pixels
        finally:
            self._restore_blending()                    # d) always, even after an error
        with self._map_space():
            self._draw_lamp_tints()
            self._draw_dark_glints(mission)

    def _glow(self, owner, x, y, radius, ray_count):
        """A glow polygon, cast again only when its owner has moved (casting is the slow part)."""
        position = (round(x, 1), round(y, 1))
        cached = self._glow_cache.get(owner)
        if cached is None or cached[0] != position:
            cached = (position, glow_polygon(self._tilemap, x, y, radius, ray_count))
            self._glow_cache[owner] = cached
        return cached[1]

    def _screen_quad(self, alpha):
        """One quad over the whole window, black with the given alpha."""
        gl.glColor4f(0.0, 0.0, 0.0, alpha)
        gl.glBegin(gl.GL_QUADS)
        _quad(0, 0, self.width, self.height)
        gl.glEnd()

    def _fill_darkness(self):
        """a) Fill the alpha channel of every pixel with the darkness amount."""
        # glColorMask(red, green, blue, alpha) chooses which channels may be written.
        # Only alpha: the world's colours stay exactly as they were drawn.
        gl.glColorMask(gl.GL_FALSE, gl.GL_FALSE, gl.GL_FALSE, gl.GL_TRUE)
        # Blending off, so the fill REPLACES whatever alpha the world drawing left behind.
        gl.glDisable(gl.GL_BLEND)
        self._screen_quad(settings.DARKNESS_ALPHA)

    def _draw_lights(self, lights):
        """b) Cut every light out of the mask (still writing alpha only)."""
        gl.glEnable(gl.GL_BLEND)
        # GL_MIN keeps the SMALLER alpha of the light and what is already there, so the
        # brightest light wins where two overlap: lights never darken each other, and a
        # second light cannot "over-brighten" either. (With GL_MIN the blend factors
        # from glBlendFunc are not used at all.)
        gl.glBlendEquation(gl.GL_MIN)
        for fan in lights:
            gl.glBegin(gl.GL_TRIANGLE_FAN)               # centre first, then round the edge
            for x, y, alpha in fan:
                # A different alpha per vertex: OpenGL blends it smoothly across each
                # triangle (smooth shading is the default), so the light fades out.
                gl.glColor4f(0.0, 0.0, 0.0, alpha)
                gl.glVertex2f(x, y)
            gl.glEnd()
        gl.glBlendEquation(gl.GL_FUNC_ADD)              # back to normal blending

    def _apply_darkness(self):
        """c) Darken the colours by the mask, then make alpha opaque again."""
        gl.glColorMask(gl.GL_TRUE, gl.GL_TRUE, gl.GL_TRUE, gl.GL_TRUE)
        # The factors read the alpha ALREADY IN THE FRAMEBUFFER (DST_ALPHA = the mask):
        #   new colour = black * mask + old colour * (1 - mask)
        # so a pixel with mask 0.88 keeps 12% of its colour and a lit pixel keeps it all.
        gl.glBlendFunc(gl.GL_DST_ALPHA, gl.GL_ONE_MINUS_DST_ALPHA)
        self._screen_quad(1.0)
        # Leave alpha at 1 (opaque) again, as after a normal frame: write alpha only,
        # with blending off so the value is simply replaced.
        gl.glColorMask(gl.GL_FALSE, gl.GL_FALSE, gl.GL_FALSE, gl.GL_TRUE)
        gl.glDisable(gl.GL_BLEND)
        self._screen_quad(1.0)

    def _restore_blending(self):
        """d) The OpenGL state exactly as _init_opengl sets it, so nothing drawn
        afterwards (HUD, chat, menus) is affected by the darkness pass."""
        gl.glColorMask(gl.GL_TRUE, gl.GL_TRUE, gl.GL_TRUE, gl.GL_TRUE)
        gl.glEnable(gl.GL_BLEND)
        gl.glBlendEquation(gl.GL_FUNC_ADD)
        gl.glBlendFunc(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA)

    def _draw_lamp_tints(self):
        """A faint warm colour on top of each lamp's (already lit) area."""
        # ADDITIVE blending (GL_ONE as the destination factor) only adds light, so the
        # tint warms the pixels without darkening anything.
        gl.glBlendFunc(gl.GL_SRC_ALPHA, gl.GL_ONE)
        red, green, blue = color_to_float(settings.COLOR_LAMP)
        strength = settings.LAMP_TINT_ALPHA / 255.0
        for polygon in self._lamps:
            gl.glBegin(gl.GL_TRIANGLE_FAN)
            for x, y, darkness in light_fan(polygon, settings.LAMP_LIGHT_RADIUS, 1.0):
                gl.glColor4f(red, green, blue, strength * (1.0 - darkness))   # 0 at the edge
                gl.glVertex2f(x, y)
            gl.glEnd()
        gl.glBlendFunc(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA)  # back to normal

    def _draw_dark_glints(self, mission):
        """Faint outlines on the exit and on loot left, so the level stays playable."""
        tile = self._tilemap.tile_size
        for marker in self._tilemap.markers:
            if marker.type == "exit":
                _outline(marker.x * tile, marker.y * tile, marker.width * tile,
                         marker.height * tile, (*settings.COLOR_EXIT, settings.DARK_GLINT_ALPHA), 2)
        for item in mission.remaining_loot:
            _ring((item.x + 0.5) * tile, (item.y + 0.5) * tile, 9, 11,
                  (*settings.COLOR_LOOT_GLOW, settings.DARK_GLINT_ALPHA))

    # --- The minimap (Follow camera only) ------------------------------------------
    #
    # A second, tiny picture of the whole map in its own corner of the window.
    # The trick: point OpenGL's drawing area (the viewport) at that corner and give
    # it its own projection that fits the WHOLE map into it. Then we can draw in
    # ordinary map pixels and OpenGL squeezes it all into the small box.

    def _draw_minimap_static(self, tilemap):
        """The parts that never move, as flat shapes in map pixels (recorded once)."""
        tile = tilemap.tile_size
        gl.glBegin(gl.GL_QUADS)
        for tile_y in range(tilemap.height):
            for tile_x in range(tilemap.width):
                kind = tilemap.tile_at(tile_x, tile_y)
                if kind == TILE_WALL:
                    color = settings.COLOR_WALL
                elif kind == TILE_DOOR:
                    color = settings.COLOR_DOOR_FLOOR
                else:
                    color = self._floor_colors[tilemap.room_id_at(tile_x, tile_y)]
                _set_color(color)
                _quad(tile_x * tile, tile_y * tile, tile, tile)
        for item in tilemap.furniture:
            if item.solid:
                _set_color(settings.FURNITURE_COLORS.get(item.type, settings.COLOR_WALL))
                _quad(item.x * tile, item.y * tile, item.width * tile, item.height * tile)
        for marker in tilemap.markers:
            if marker.type == "exit":
                _set_color(settings.COLOR_EXIT)
                _quad(marker.x * tile, marker.y * tile, marker.width * tile, marker.height * tile)
        gl.glEnd()

    def draw_minimap(self, guards, player, mission, camera):
        """Draw the minimap in the top-right corner. Screen space: never zoomed or shaken.
        Call after the darkness pass, so it is never dark."""
        if self._tilemap is None or self._minimap_list is None:
            return
        map_width, map_height = self._tilemap.pixel_width, self._tilemap.pixel_height
        x, y, width, height = minimap_rect(self.width, self.height, map_width, map_height)
        pad = settings.MINIMAP_PADDING
        self._draw_hud_panel(x - pad, y - pad, width + 2 * pad, height + 2 * pad)   # frame

        # 1) The viewport is the part of the window OpenGL draws into. Its y counts from
        #    the BOTTOM of the window, so the top-down screen y is converted first.
        bottom = viewport_y(y, height, self.height)
        gl.glViewport(x, bottom, width, height)
        # 2) The scissor test throws away every pixel outside the same box. The viewport
        #    alone already maps the map into the box, but anything drawn past the map's
        #    edge (a dot near a corner, a thick outline) could still leak out.
        gl.glEnable(gl.GL_SCISSOR_TEST)
        gl.glScissor(x, bottom, width, height)
        # 3) A projection that shows the whole map: map pixel (0, 0) at the box's top-left,
        #    (map_width, map_height) at its bottom-right (top=0, bottom=height: y downward,
        #    as in _init_opengl). Push both matrices so the main view comes back untouched.
        gl.glMatrixMode(gl.GL_PROJECTION)
        gl.glPushMatrix()
        gl.glLoadIdentity()
        gl.glOrtho(0, map_width, map_height, 0, -1, 1)
        gl.glMatrixMode(gl.GL_MODELVIEW)
        gl.glPushMatrix()
        gl.glLoadIdentity()                     # no camera, no shake: the minimap stays still
        try:
            gl.glCallList(self._minimap_list)   # floors, walls, furniture, exit
            # Sizes below are given in screen pixels; one screen pixel of the minimap is
            # `scale` map pixels.
            scale = map_width / width
            tile = self._tilemap.tile_size
            for item in mission.remaining_loot:
                _circle((item.x + 0.5) * tile, (item.y + 0.5) * tile,
                        settings.MINIMAP_DOT_RADIUS * scale, settings.COLOR_LOOT_GLOW, 10)
            for guard in guards:
                spotting = guard.is_spotting
                radius = settings.MINIMAP_ACTOR_RADIUS * scale * (1.4 if spotting else 1.0)
                _circle(guard.x, guard.y, radius,
                        settings.COLOR_ALERT if spotting else settings.COLOR_MINIMAP_GUARD, 12)
            radius = settings.MINIMAP_ACTOR_RADIUS * scale
            _circle(player.x, player.y, radius + 1.5 * scale, settings.COLOR_MINIMAP_OUTLINE, 14)
            _circle(player.x, player.y, radius, settings.COLOR_MINIMAP_THIEF, 14)
            view_x, view_y, view_width, view_height = camera.visible_rect()
            _outline(view_x, view_y, view_width, view_height, settings.COLOR_MINIMAP_VIEW,
                     1.5 * scale)               # what the main camera shows right now
        finally:
            # 4) Put everything back exactly as before: both matrices, no scissor, and the
            #    viewport covering the whole window again (as _init_opengl set it).
            gl.glMatrixMode(gl.GL_PROJECTION)
            gl.glPopMatrix()
            gl.glMatrixMode(gl.GL_MODELVIEW)
            gl.glPopMatrix()
            gl.glDisable(gl.GL_SCISSOR_TEST)
            gl.glViewport(0, 0, self.width, self.height)

    # --- Loading a map ------------------------------------------------------

    def load_map(self, tilemap, floor_colors=None):
        """Read a TileMap and prepare everything needed to draw it.

        floor_colors: room id -> (r, g, b) for this map's floors (Phase 11: each level
        brings its own); None uses settings.ROOM_FLOOR_COLORS (the level 1 house).

        The floors, walls, doors and furniture never change, so we record
        their drawing commands ONCE into OpenGL "display lists" (one for the
        ground, one for walls and solid furniture). Each frame we replay a
        list with one call instead of re-sending thousands of vertices from
        Python.
        """
        self._free_map()
        self._tilemap = tilemap
        self._floor_colors = settings.ROOM_FLOOR_COLORS if floor_colors is None else floor_colors

        # Center the map. Whole pixels only, so tiles stay crisp and aligned.
        self._map_offset = (
            (self.width - tilemap.pixel_width) // 2,
            (self.height - tilemap.pixel_height) // 2,
        )

        self._map_list = gl.glGenLists(1)
        gl.glNewList(self._map_list, gl.GL_COMPILE)
        self._draw_tiles(tilemap)
        self._draw_markers(tilemap)
        self._draw_furniture(tilemap, solid=False)  # rugs lie flat on the floor
        gl.glEndList()

        # Walls and solid furniture go in their own list, so they can be drawn
        # AFTER the guards' beams. Walls are also in the ground list above
        # (their color is needed there); drawing them again on top is harmless.
        self._foreground_list = gl.glGenLists(1)
        gl.glNewList(self._foreground_list, gl.GL_COMPILE)
        self._draw_walls(tilemap)
        self._draw_furniture(tilemap, solid=True)
        gl.glEndList()

        self._prepare_labels(tilemap)

        # The minimap's still parts never change during a level either: record them once.
        self._minimap_list = gl.glGenLists(1)
        gl.glNewList(self._minimap_list, gl.GL_COMPILE)
        self._draw_minimap_static(tilemap)
        gl.glEndList()

        # Darkness mode: lamps never move, so their light shapes are worked out once here.
        self._glow_cache = {}
        self._lamps = [lamp_polygon(tilemap, item, x, y, settings.LAMP_LIGHT_RADIUS,
                                    settings.LIGHT_RAY_COUNT)
                       for item, x, y in lamp_furniture(tilemap)]

    def _free_map(self):
        """Release the display list and label textures (if any)."""
        if self._map_list is not None:
            gl.glDeleteLists(self._map_list, 1)
            self._map_list = None
        if self._foreground_list is not None:
            gl.glDeleteLists(self._foreground_list, 1)
            self._foreground_list = None
        if self._minimap_list is not None:
            gl.glDeleteLists(self._minimap_list, 1)
            self._minimap_list = None
        if self._textures:
            gl.glDeleteTextures([texture for texture, _, _ in self._textures.values()])
            self._textures = {}
        self._labels = []
        self._tilemap = None

    # --- Drawing the static map (runs once, inside the display list) --------

    def _draw_tiles(self, tilemap):
        tile = tilemap.tile_size

        # Pass 1: fill every tile. All ~900 squares share ONE glBegin/glEnd,
        # which is much cheaper than starting a new batch for each square.
        gl.glBegin(gl.GL_QUADS)
        for tile_y in range(tilemap.height):
            for tile_x in range(tilemap.width):
                kind = tilemap.tile_at(tile_x, tile_y)
                if kind == TILE_WALL:
                    color = settings.COLOR_WALL
                elif kind == TILE_DOOR:
                    color = settings.COLOR_DOOR_FLOOR
                else:
                    color = self._floor_colors[tilemap.room_id_at(tile_x, tile_y)]
                    if (tile_x + tile_y) % 2 == 0:  # subtle checkered floor
                        color = shade(color, settings.FLOOR_PATTERN_STEP)
                _set_color(color)
                _quad(tile_x * tile, tile_y * tile, tile, tile)
        gl.glEnd()

        # Pass 2: wall rims and floor shadows, drawn on top of the fills.
        gl.glBegin(gl.GL_QUADS)
        for tile_y in range(tilemap.height):
            for tile_x in range(tilemap.width):
                kind = tilemap.tile_at(tile_x, tile_y)
                x, y = tile_x * tile, tile_y * tile
                if kind == TILE_WALL:
                    self._draw_wall_edges(tilemap, tile_x, tile_y, x, y, tile)
                elif kind == TILE_FLOOR:
                    # Light comes from the top-left, so walls cast a shadow
                    # onto the floor tiles just below and to the right of them.
                    if tilemap.tile_at(tile_x, tile_y - 1) == TILE_WALL:
                        _set_color(settings.COLOR_SHADOW)
                        _quad(x, y, tile, FLOOR_SHADOW_THICKNESS)
                    if tilemap.tile_at(tile_x - 1, tile_y) == TILE_WALL:
                        _set_color(settings.COLOR_SHADOW)
                        _quad(x, y, FLOOR_SHADOW_THICKNESS - 2, tile)
        gl.glEnd()

    def _draw_wall_edges(self, tilemap, tile_x, tile_y, x, y, tile):
        """Rim the sides of a wall tile that face a floor or a door gap.

        Called while a glBegin(GL_QUADS) is already open (see _draw_tiles).
        """
        edge = WALL_EDGE_THICKNESS
        sides = (
            (0, -1, (x, y, tile, edge)),                # north side
            (0, 1, (x, y + tile - edge, tile, edge)),   # south side
            (-1, 0, (x, y, edge, tile)),                # west side
            (1, 0, (x + tile - edge, y, edge, tile)),   # east side
        )
        for step_x, step_y, rect in sides:
            neighbour = tilemap.tile_at(tile_x + step_x, tile_y + step_y)
            if neighbour == TILE_FLOOR:
                _set_color(settings.COLOR_WALL_EDGE)
                _quad(*rect)
            elif neighbour == TILE_DOOR:
                _set_color(settings.COLOR_DOOR_FRAME)  # the door posts
                _quad(*rect)

    def _draw_walls(self, tilemap):
        """Draw every wall tile with its light rims (and door posts) on top."""
        tile = tilemap.tile_size
        gl.glBegin(gl.GL_QUADS)
        for tile_y in range(tilemap.height):
            for tile_x in range(tilemap.width):
                if tilemap.tile_at(tile_x, tile_y) != TILE_WALL:
                    continue
                x, y = tile_x * tile, tile_y * tile
                _set_color(settings.COLOR_WALL)
                _quad(x, y, tile, tile)
                self._draw_wall_edges(tilemap, tile_x, tile_y, x, y, tile)
        gl.glEnd()

    def _draw_markers(self, tilemap):
        """Only the exit is visible in Phase 2; other markers are just data."""
        tile = tilemap.tile_size
        for marker in tilemap.markers:
            if marker.type != "exit":
                continue
            x, y = marker.x * tile, marker.y * tile
            width, height = marker.width * tile, marker.height * tile
            for column in range(marker.width):  # striped doormat look
                stripe = shade(settings.COLOR_EXIT, 0 if column % 2 == 0 else -22)
                _rect(x + column * tile, y, tile, height, stripe)
            _outline(x, y, width, height, shade(settings.COLOR_EXIT, -70), 3)

    def _draw_furniture(self, tilemap, solid):
        """Draw the solid furniture (solid=True) or the flat rugs (solid=False)."""
        tile = tilemap.tile_size
        for item in tilemap.furniture:
            if item.solid != solid:
                continue
            color = settings.FURNITURE_COLORS[item.type]
            draw = _FURNITURE_DRAWERS.get(item.type, _draw_box_furniture)
            draw(item.x * tile, item.y * tile, item.width * tile, item.height * tile,
                 color, tile)

    # --- Room names (textures) ----------------------------------------------

    def _prepare_labels(self, tilemap):
        """Work out each label's position and make its text texture."""
        tile = tilemap.tile_size
        for room in tilemap.rooms:
            label_x, label_y = room.label_tile
            self._add_label(room.name, (label_x + 0.5) * tile, (label_y + 0.5) * tile)
        for marker in tilemap.markers:
            if marker.type == "exit":
                self._add_label("EXIT",
                                (marker.x + marker.width / 2) * tile,
                                (marker.y + marker.height / 2) * tile)

    def _add_label(self, text, center_x, center_y):
        if text not in self._textures:
            self._textures[text] = self._make_text_texture(text)
        self._labels.append((text, center_x, center_y))

    def _make_text_texture(self, text):
        """Turn a string into an OpenGL texture. Returns (id, width, height)."""
        # Pygame draws the text into an image; OpenGL then shows that image.
        surface = self._font.render(text, True, (255, 255, 255))
        width, height = surface.get_size()
        pixels = pygame.image.tostring(surface, "RGBA")  # top row first

        texture = gl.glGenTextures(1)
        gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        # Without these, OpenGL expects mipmaps we did not make and shows white.
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_LINEAR)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_LINEAR)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_S, gl.GL_CLAMP_TO_EDGE)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_T, gl.GL_CLAMP_TO_EDGE)
        gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGBA, width, height, 0,
                        gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
        return texture, width, height

    def _draw_labels(self):
        """Draw every label: a dark pill, then the text on top of it."""
        pad_x, pad_y = LABEL_PADDING
        for text, center_x, center_y in self._labels:
            texture, width, height = self._textures[text]
            x = round(center_x - width / 2)   # whole pixels keep text sharp
            y = round(center_y - height / 2)

            _rect(x - pad_x, y - pad_y, width + 2 * pad_x, height + 2 * pad_y,
                  settings.COLOR_LABEL_BACKGROUND)

            gl.glEnable(gl.GL_TEXTURE_2D)
            gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
            gl.glColor4f(1.0, 1.0, 1.0, 1.0)  # texture shown in its own colors
            gl.glBegin(gl.GL_QUADS)
            gl.glTexCoord2f(0, 0); gl.glVertex2f(x, y)
            gl.glTexCoord2f(1, 0); gl.glVertex2f(x + width, y)
            gl.glTexCoord2f(1, 1); gl.glVertex2f(x + width, y + height)
            gl.glTexCoord2f(0, 1); gl.glVertex2f(x, y + height)
            gl.glEnd()
            gl.glDisable(gl.GL_TEXTURE_2D)

    # --- Phase 5: loot, hiding indicators, effects and HUD ------------------

    def draw_mission_world(self, mission, feedback):
        """Draw collectibles, hiding spots and temporary effects in map space."""
        if self._tilemap is None:
            return
        tile = self._tilemap.tile_size
        with self._map_space():
            # Draw remaining loot on top of furniture so it is easy to spot.
            for item in mission.remaining_loot:
                x, y = (item.x + 0.5) * tile, (item.y + 0.5) * tile
                pulse = 1.0 + 0.10 * math.sin(pygame.time.get_ticks() / 220.0)
                color_by_type = {
                    "cash": settings.COLOR_CASH,
                    "gem": settings.COLOR_GEM,
                    "gold_bar": settings.COLOR_GOLD,
                    "watch": settings.COLOR_WATCH,
                }
                color = color_by_type.get(item.type, settings.COLOR_LOOT_GLOW)
                _circle(x, y, 11 * pulse, (*settings.COLOR_LOOT_GLOW, 75))
                if item.type == "cash":
                    _rect(x - 8, y - 5, 16, 10, color)
                    _outline(x - 8, y - 5, 16, 10, (48, 92, 58), 2)
                    _rect(x - 5, y - 2, 10, 4, settings.COLOR_CASH_BAND)
                elif item.type == "gem":
                    _set_color(color)
                    gl.glBegin(gl.GL_TRIANGLES)
                    gl.glVertex2f(x, y - 10)
                    gl.glVertex2f(x + 8, y)
                    gl.glVertex2f(x, y + 10)
                    gl.glVertex2f(x, y - 10)
                    gl.glVertex2f(x, y + 10)
                    gl.glVertex2f(x - 8, y)
                    gl.glEnd()
                    _outline(x - 7, y - 7, 14, 14, (55, 100, 125), 1)
                elif item.type == "gold_bar":
                    _oriented_rect(x, y, 1, 0, 19, 10, color)
                    _outline(x - 9, y - 5, 18, 10, (130, 96, 28), 2)
                else:  # watch
                    _rect(x - 4, y - 11, 8, 5, (150, 130, 90))
                    _circle(x, y, 8, color)
                    _circle(x, y, 5, (75, 82, 98))
                    _rect(x - 1, y - 4, 2, 5, (255, 255, 255))
                    _rect(x, y, 4, 2, (255, 255, 255))

            # Hiding spots have a blue dashed-looking ring and a small marker.
            for spot in mission.hiding_spots:
                x, y = (spot.x + 0.5) * tile, (spot.y + 0.5) * tile
                _ring(x, y, 9, 13, (*settings.COLOR_HINT, 210))
                _circle(x, y, 3, settings.COLOR_HIDDEN)

            # Effects are short-lived and positioned where the action happened.
            for effect in feedback.effects:
                fade = max(0.0, 1.0 - effect.progress)
                if effect.kind in ("collect", "hide", "unhide"):
                    _ring(effect.x, effect.y, 8, 15 + 8 * effect.progress,
                          (*settings.COLOR_LOOT_GLOW, int(220 * fade)))
                elif effect.kind == "denied":
                    _ring(effect.x, effect.y, 10, 18,
                          (*settings.COLOR_HUD_BAD, int(220 * fade)))

    def draw_route(self, walker, player):
        """Draw the click-to-walk route, destination marker and the red X for a refused click.
        route_drawing applies the map offset itself, so in Full map it is not inside
        _map_space(). In Follow mode it runs inside the camera transform with no offset."""
        if self.camera is not None:
            with self._map_space():
                route_drawing.draw_route_overlay((0, 0), walker.route_points(player),
                                                 walker.destination, walker.invalid_click,
                                                 walker.invalid_progress)
            return
        route_drawing.draw_route_overlay(
            self._map_offset,
            walker.route_points(player),
            walker.destination,
            walker.invalid_click,
            walker.invalid_progress,
        )

    def _draw_text(self, text, x, y, color=None, size=22):
        """Draw cached text in screen coordinates (not map coordinates)."""
        if not text:
            return
        color = color or settings.COLOR_HUD_TEXT
        key = (str(text), tuple(color), int(size))
        if key not in self._dynamic_textures:
            font = pygame.font.Font(None, int(size))
            surface = font.render(str(text), True, color[:3])
            width, height = surface.get_size()
            pixels = pygame.image.tostring(surface, "RGBA")
            texture = gl.glGenTextures(1)
            gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_LINEAR)
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_LINEAR)
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_S, gl.GL_CLAMP_TO_EDGE)
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_T, gl.GL_CLAMP_TO_EDGE)
            gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGBA, width, height, 0,
                            gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
            self._dynamic_textures[key] = (texture, width, height)
        texture, width, height = self._dynamic_textures[key]
        gl.glEnable(gl.GL_TEXTURE_2D)
        gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        gl.glColor4f(1, 1, 1, 1)
        gl.glBegin(gl.GL_QUADS)
        gl.glTexCoord2f(0, 0); gl.glVertex2f(x, y)
        gl.glTexCoord2f(1, 0); gl.glVertex2f(x + width, y)
        gl.glTexCoord2f(1, 1); gl.glVertex2f(x + width, y + height)
        gl.glTexCoord2f(0, 1); gl.glVertex2f(x, y + height)
        gl.glEnd()
        gl.glDisable(gl.GL_TEXTURE_2D)
        return width, height

    def _draw_hud_panel(self, x, y, width, height):
        _rect(x, y, width, height, settings.COLOR_HUD_PANEL)
        _outline(x, y, width, height, (105, 94, 125, 220), 2)

    def draw_hud(self, hud):
        """Draw the score, objective, progress bar and interaction prompt."""
        if hud is None:
            return
        margin = 16
        self._draw_hud_panel(margin, margin, 290, 92)
        self._draw_text(f"LOOT  ${hud.loot_value:,}", margin + 14, margin + 10,
                        settings.COLOR_HUD_GOLD, 30)
        self._draw_text(f"Items: {hud.items_collected}/{hud.items_total}",
                        margin + 14, margin + 43, settings.COLOR_HUD_TEXT, 22)
        self._draw_text(f"Objective: ${hud.required_value:,}",
                        margin + 145, margin + 43, settings.COLOR_HUD_TEXT, 22)

        bar_x, bar_y, bar_w, bar_h = margin + 14, margin + 73, 260, 9
        _rect(bar_x, bar_y, bar_w, bar_h, settings.COLOR_HUD_BAR_BACK)
        _rect(bar_x, bar_y, bar_w * max(0.0, min(1.0, hud.progress)), bar_h,
              settings.COLOR_HUD_GOOD if hud.requirement_met else settings.COLOR_HUD_GOLD)

        if hud.level_count > 1:                   # Phase 11: "Level 2/3 - The Townhouse"
            label_width = pygame.font.Font(None, 22).size(hud.level_label)[0]
            self._draw_hud_panel(margin, margin + 98, max(290, label_width + 28), 32)
            self._draw_text(hud.level_label, margin + 14, margin + 106, settings.COLOR_HUD_TEXT, 22)

        if hud.hidden:
            status = "HIDING - STILL VISIBLE!" if hud.hidden_seen else "HIDING - press E to leave"
            self._draw_hud_panel(self.width - 300, margin, 284, 42)
            self._draw_text(status, self.width - 286, margin + 10,
                            settings.COLOR_HUD_BAD if hud.hidden_seen else settings.COLOR_HUD_TEXT, 21)

        if hud.prompt:
            prompt_width = min(self.width - 40, max(280, len(hud.prompt) * 11 + 32))
            prompt_x = (self.width - prompt_width) / 2
            prompt_y = self.height - 76
            self._draw_hud_panel(prompt_x, prompt_y, prompt_width, 46)
            self._draw_text(hud.prompt, prompt_x + 16, prompt_y + 12,
                            settings.COLOR_HUD_TEXT, 24)

        if hud.message:
            color = settings.COLOR_HUD_TEXT
            if hud.message_kind == "good":
                color = settings.COLOR_HUD_GOOD
            elif hud.message_kind == "bad":
                color = settings.COLOR_HUD_BAD
            width = min(self.width - 40, max(300, len(hud.message) * 10 + 36))
            x = (self.width - width) / 2
            self._draw_hud_panel(x, 20, width, 42)
            self._draw_text(hud.message, x + 16, 30, color, 22)

        if hud.complete and hud.level_count > 1:  # Phase 11: level complete / you win
            self._draw_end_panel(*self._level_end_lines(hud))
        elif hud.complete:
            _rect(0, 0, self.width, self.height, settings.COLOR_OVERLAY_DIM)
            panel_w, panel_h = 440, 190
            x, y = (self.width - panel_w) / 2, (self.height - panel_h) / 2
            self._draw_hud_panel(x, y, panel_w, panel_h)
            self._draw_text("MISSION COMPLETE!", x + 88, y + 38,
                            settings.COLOR_HUD_GOOD, 38)
            self._draw_text(f"You escaped with ${hud.loot_value:,}.", x + 100, y + 100,
                            settings.COLOR_HUD_TEXT, 26)
            self._draw_text("Press R to play again or ESC for menu", x + 75, y + 145,
                            settings.COLOR_HUD_TEXT, 20)

        if hud.caught:                            # Phase 7: a guard caught the thief
            _rect(0, 0, self.width, self.height, settings.COLOR_OVERLAY_DIM)
            panel_w, panel_h = 440, 190
            x, y = (self.width - panel_w) / 2, (self.height - panel_h) / 2
            self._draw_hud_panel(x, y, panel_w, panel_h)
            self._draw_text("CAUGHT!", x + 150, y + 38, settings.COLOR_HUD_BAD, 44)
            self._draw_text(f"A guard grabbed you with ${hud.loot_value:,}.", x + 70, y + 100,
                            settings.COLOR_HUD_TEXT, 26)
            if hud.generated:
                again = GENERATED_END_HINT
            elif hud.level_count > 1:
                again = "Press R to retry this level or ESC for menu"
            else:
                again = "Press R to play again or ESC for menu"
            self._draw_centered_text(again, y + 145, settings.COLOR_HUD_TEXT, 20)

    @staticmethod
    def _level_end_lines(hud):
        """Title, colour and lines for the end of a level (Phase 11)."""
        if hud.generated:                         # a level designed by Gemini: no next level
            return ("LEVEL COMPLETE!", settings.COLOR_HUD_GOOD,
                    [f"You escaped {hud.level_name} with ${hud.loot_value:,}.", GENERATED_END_HINT])
        if hud.final_level:
            return ("YOU WIN!", settings.COLOR_HUD_GOOD,
                    [f"All {hud.level_count} levels done - last haul ${hud.loot_value:,}.",
                     "Press R to play again from level 1 or ESC for menu"])
        return ("LEVEL COMPLETE!", settings.COLOR_HUD_GOOD,
                [f"You escaped {hud.level_name} with ${hud.loot_value:,}.",
                 "Press Enter for the next level",
                 "R replays this level, ESC menu"])

    def _draw_end_panel(self, title, title_color, lines):
        _rect(0, 0, self.width, self.height, settings.COLOR_OVERLAY_DIM)
        panel_w, panel_h = 480, 120 + 36 * len(lines)
        y = (self.height - panel_h) / 2
        self._draw_hud_panel((self.width - panel_w) / 2, y, panel_w, panel_h)
        self._draw_centered_text(title, y + 34, title_color, 40)
        for index, line in enumerate(lines):
            self._draw_centered_text(line, y + 96 + 36 * index, settings.COLOR_HUD_TEXT,
                                     24 if index == 0 else 21)

    def _draw_centered_text(self, text, y, color, size):
        width = pygame.font.Font(None, int(size)).size(str(text))[0]
        self._draw_text(text, (self.width - width) / 2, y, color, size)

    # --- Phase 12: the start menu and settings screen -------------------------

    def draw_menu(self, menu, labels, title, subtitle, hint, message=None):
        """Dim the map, then draw a title and one button per menu item.

        The buttons sit at exactly menu.button_rects(), the same rectangles the
        mouse is checked against, so hovering and clicking match the picture.
        """
        _rect(0, 0, self.width, self.height, settings.COLOR_OVERLAY_DIM)
        self._draw_centered_text(title, 140, settings.COLOR_HUD_GOLD, 84)
        self._draw_centered_text(subtitle, 222, settings.COLOR_HUD_TEXT, 30)
        for index, (rect, text) in enumerate(zip(menu.button_rects(self.width), labels)):
            x, y, width, height = rect
            selected = index == menu.selected
            _rect(x + 4, y + 5, width, height, (0, 0, 0, 90))            # cartoon drop shadow
            _rect(x, y, width, height,
                  settings.COLOR_MENU_SELECTED if selected else settings.COLOR_MENU_BUTTON)
            _outline(x, y, width, height, (255, 255, 255, 200) if selected else (150, 136, 180, 220), 3)
            color = settings.COLOR_MENU_SELECTED_TEXT if selected else settings.COLOR_HUD_TEXT
            text_height = pygame.font.Font(None, 34).size(str(text))[1]
            self._draw_centered_text(text, y + (height - text_height) / 2, color, 34)
        if message:                               # e.g. "Couldn't generate a level: no API key"
            self._draw_centered_text(message, 262, settings.COLOR_HUD_GOLD, 24)
        self._draw_centered_text(hint, self.height - 70, settings.COLOR_HUD_TEXT, 22)

    def draw_status_screen(self, title, lines, hint):
        """The dimmed map with a title, a few centred lines and a hint at the bottom
        (the "Generating level..." screen). Same look as the menu, without buttons."""
        _rect(0, 0, self.width, self.height, settings.COLOR_OVERLAY_DIM)
        self._draw_centered_text(title, 200, settings.COLOR_HUD_GOLD, 72)
        for index, line in enumerate(lines):
            self._draw_centered_text(line, 300 + 40 * index, settings.COLOR_HUD_TEXT, 30)
        self._draw_centered_text(hint, self.height - 70, settings.COLOR_HUD_TEXT, 22)

    @staticmethod
    def thinking_dots():
        """'.', '..' or '...', changing every 0.4 s (like Chico's "thinking" dots)."""
        return "." * (1 + (pygame.time.get_ticks() // 400) % 3)

    # --- Phase 7: Chico's chat panel ------------------------------------------

    def draw_chat(self, box, thinking=False, online=True, status=None, voice=None):
        """Draw Chico's chat (a game.chat_ui.ChatBox) in screen coordinates. Call after draw_hud.

        `status` is Chico's current objective (e.g. "collect $800 and escape (evading)").
        `voice` is the voice status line (Phase 8), shown just above the bottom-left hint.
        """
        margin = 16
        if voice:                                 # e.g. 'Voice: say "Chico, ..."'
            self._draw_hud_panel(margin, self.height - 88, max(220, len(voice) * 9 + 24), 30)
            self._draw_text(voice, margin + 12, self.height - 81, settings.COLOR_CHAT_SYSTEM, 18)
        if not box.is_open:                       # a small reminder of the keys, or Chico's job
            if status:
                label = f"Chico: {status}"
            else:
                label = "Chico is thinking..." if thinking else "ENTER: talk to Chico    H: advice"
            width = max(300, min(self.width // 2, len(label) * 9 + 24))
            self._draw_hud_panel(margin, self.height - 50, width, 34)
            self._draw_text(label, margin + 12, self.height - 41, settings.COLOR_CHICO, 20)
            return

        if box.paused:                            # advice mode: the game stands still
            _rect(0, 0, self.width, self.height, settings.COLOR_PAUSE_DIM)
            self._draw_hud_panel(margin, self.height - 50, 330, 34)
            self._draw_text("PAUSED - press H or ESC to resume", margin + 12, self.height - 41,
                            settings.COLOR_HUD_GOLD, 20)

        line_height = 21
        status_height = 22 if status else 0
        width = settings.CHAT_PANEL_WIDTH
        height = 42 + status_height + settings.CHAT_VISIBLE_LINES * line_height + 48
        x = self.width - width - margin
        y = self.height - 90 - height             # stays above the "Press E" prompt row
        self._draw_hud_panel(x, y, width, height)

        title = "CHICO" if online else "CHICO (offline)"
        self._draw_text(title, x + 14, y + 10, settings.COLOR_CHICO, 26)
        if thinking:
            self._draw_text("thinking" + self.thinking_dots(), x + 150, y + 14, settings.COLOR_CHAT_SYSTEM, 20)
        else:
            self._draw_text("Enter: send   Esc: close", x + width - 190, y + 14,
                            settings.COLOR_CHAT_SYSTEM, 18)

        colors = {
            SPEAKER_CHICO: settings.COLOR_CHICO,
            SPEAKER_PLAYER: settings.COLOR_CHAT_PLAYER,
            SPEAKER_SYSTEM: settings.COLOR_CHAT_SYSTEM,
        }
        if status:                                # what Chico is working on right now
            self._draw_text(f"Objective: {status}"[:settings.CHAT_WRAP_CHARS + 6], x + 14, y + 40,
                            settings.COLOR_HUD_GOLD, settings.CHAT_FONT_SIZE)
        for row, (speaker, text) in enumerate(box.log.last_lines()):
            self._draw_text(text, x + 14, y + 42 + status_height + row * line_height,
                            colors.get(speaker, settings.COLOR_HUD_TEXT), settings.CHAT_FONT_SIZE)

        box_y = y + height - 40
        _rect(x + 10, box_y, width - 20, 30, settings.COLOR_CHAT_INPUT)
        cursor = "|" if (pygame.time.get_ticks() // 500) % 2 == 0 else ""
        shown = box.text[-(settings.CHAT_WRAP_CHARS - 4):]      # only the end of a long line fits
        if shown or cursor:
            self._draw_text("> " + shown + cursor, x + 18, box_y + 7,
                            settings.COLOR_HUD_TEXT, settings.CHAT_FONT_SIZE)

    # --- Cleanup ------------------------------------------------------------

    def shutdown(self):
        """Free the OpenGL resources we created. Safe to call twice.

        Must run while the OpenGL context still exists, i.e. before
        pygame.quit().
        """
        self._free_map()
        if self._dynamic_textures:
            gl.glDeleteTextures([entry[0] for entry in self._dynamic_textures.values()])
            self._dynamic_textures.clear()
