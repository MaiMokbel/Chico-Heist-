"""Drawing the click-to-walk route, its destination marker, and the red X.

This is part of the rendering layer (it talks to OpenGL), but it is written to
stand on its own: it has its own tiny drawing helpers instead of borrowing the
Renderer's, and it positions itself with the map offset it is given. The
Renderer just calls draw_route_overlay() from its draw_route() method.

Everything is drawn in MAP pixels, so a tile (x, y) is at x*32, y*32.
"""

import math

import OpenGL.GL as gl
import pygame

from game import settings


def points_along(points, spacing, offset=0.0):
    """Points `spacing` pixels apart along a polyline, the first `offset` px from its start.

    Pure geometry (no OpenGL), used to place the dots of the dotted route.
    Changing `offset` over time makes the dots appear to march along the line.
    """
    result = []
    next_at = offset      # distance along the whole line where the next dot goes
    travelled = 0.0       # distance along the line where the current segment starts
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        length = math.hypot(x2 - x1, y2 - y1)
        if length == 0:
            continue
        while next_at < travelled + length:
            t = (next_at - travelled) / length
            result.append((x1 + (x2 - x1) * t, y1 + (y2 - y1) * t))
            next_at += spacing
        travelled += length
    return result


# --- Tiny OpenGL helpers (colors are 0-255 RGB, alpha 0-255) ---------------------------

def _color(rgb, alpha):
    gl.glColor4f(rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0, alpha / 255.0)


def _disc(cx, cy, radius, rgb, alpha, segments=20):
    _color(rgb, alpha)
    gl.glBegin(gl.GL_TRIANGLE_FAN)
    gl.glVertex2f(cx, cy)
    for step in range(segments + 1):
        angle = 2 * math.pi * step / segments
        gl.glVertex2f(cx + math.cos(angle) * radius, cy + math.sin(angle) * radius)
    gl.glEnd()


def _ring(cx, cy, inner, outer, rgb, alpha, segments=32):
    _color(rgb, alpha)
    gl.glBegin(gl.GL_TRIANGLE_STRIP)
    for step in range(segments + 1):
        angle = 2 * math.pi * step / segments
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        gl.glVertex2f(cx + cos_a * inner, cy + sin_a * inner)
        gl.glVertex2f(cx + cos_a * outer, cy + sin_a * outer)
    gl.glEnd()


def _line(x1, y1, x2, y2, width, rgb, alpha):
    """A straight line of the given thickness, drawn as a thin quad."""
    length = math.hypot(x2 - x1, y2 - y1) or 1.0
    side_x, side_y = -(y2 - y1) / length * width / 2, (x2 - x1) / length * width / 2
    _color(rgb, alpha)
    gl.glBegin(gl.GL_QUADS)
    gl.glVertex2f(x1 + side_x, y1 + side_y)
    gl.glVertex2f(x2 + side_x, y2 + side_y)
    gl.glVertex2f(x2 - side_x, y2 - side_y)
    gl.glVertex2f(x1 - side_x, y1 - side_y)
    gl.glEnd()


# --- The three things we draw ------------------------------------------------------------

def _draw_dots(points, seconds):
    """The dotted route: white-rimmed blue dots that march toward the destination."""
    spacing = settings.ROUTE_DOT_SPACING
    marching = (seconds * 40.0) % spacing
    for x, y in points_along(points, spacing, marching):
        _disc(x, y, 4.2, (255, 255, 255), 140)
        _disc(x, y, 2.8, settings.COLOR_ROUTE, 240)


def _draw_destination(center, seconds):
    """A pulsing ring with a little flag, standing on the destination tile."""
    cx, cy = center
    pulse = 0.5 + 0.5 * math.sin(seconds * 6.0)
    _ring(cx, cy, 10 + 2 * pulse, 13 + 2 * pulse, (255, 255, 255), 150)
    _ring(cx, cy, 10.5 + 2 * pulse, 12.5 + 2 * pulse, settings.COLOR_ROUTE_DEST, 240)
    _disc(cx, cy, 4, settings.COLOR_ROUTE_DEST, 255)
    _line(cx, cy, cx, cy - 20, 2.4, (255, 255, 255), 230)                 # the flag pole
    _color(settings.COLOR_ROUTE_DEST, 255)
    gl.glBegin(gl.GL_TRIANGLES)                                           # the flag
    gl.glVertex2f(cx, cy - 20)
    gl.glVertex2f(cx + 11, cy - 15)
    gl.glVertex2f(cx, cy - 10)
    gl.glEnd()


def _draw_invalid(click, progress):
    """A red X where a refused click landed. It fades out as `progress` goes 0 -> 1."""
    cx, cy = click
    fade = 1.0 - progress
    size = 9
    _ring(cx, cy, 6 + 16 * progress, 8.5 + 16 * progress, settings.COLOR_ROUTE_INVALID, 170 * fade)
    for sign in (1, -1):
        _line(cx - size, cy - size * sign, cx + size, cy + size * sign, 6, (255, 255, 255), 200 * fade)
    for sign in (1, -1):
        _line(cx - size, cy - size * sign, cx + size, cy + size * sign, 3.6,
              settings.COLOR_ROUTE_INVALID, 255 * fade)


def draw_route_overlay(map_offset, route_points, destination, invalid_click, invalid_progress):
    """Draw the route (dots), the destination marker and the red X, as needed.

    route_points: [(x, y), ...] in map pixels (empty when not walking).
    destination: (x, y) or None.  invalid_click: (x, y) or None.
    """
    seconds = pygame.time.get_ticks() / 1000.0
    gl.glPushMatrix()
    gl.glTranslatef(map_offset[0], map_offset[1], 0)   # from here on, (0, 0) is the map's corner
    try:
        if len(route_points) >= 2:
            _draw_dots(route_points, seconds)
        if destination is not None:
            _draw_destination(destination, seconds)
        if invalid_click is not None:
            _draw_invalid(invalid_click, invalid_progress or 0.0)
    finally:
        gl.glPopMatrix()
