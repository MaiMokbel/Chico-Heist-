"""The optional Follow camera: zooms in on the thief and follows them. Pure math, no OpenGL.

Settings has "Camera: Full map / Follow". Full map does not use this file at all:
the renderer then draws the whole map exactly as it always has.

Coordinates:
  * map pixels: (0, 0) is the map's top-left corner (tile (x, y) starts at x*32, y*32)
  * screen pixels: (0, 0) is the window's top-left corner, y grows downward

The camera position (x, y) is the MAP point shown in the middle of the screen.
With zoom z, a map point p appears at  screen = screen centre + (p - camera) * z,
and the renderer builds exactly that with three OpenGL matrix calls.

    camera = Camera(1280, 720, map_width, map_height)
    camera.snap_to(thief.x, thief.y)          # level start: no swoop across the map
    camera.set_target(thief.x, thief.y)       # every frame ...
    camera.update(delta_time)                 # ... glide toward the thief
"""

import math
import random

from game import settings


def _clamp(value, low, high):
    return max(low, min(high, value))


class Camera:
    def __init__(self, view_width, view_height, map_width, map_height, rng=None):
        self.view_width = view_width
        self.view_height = view_height
        self.map_width = map_width
        self.map_height = map_height
        self.zoom = settings.CAMERA_DEFAULT_ZOOM
        self.x, self.y = map_width / 2, map_height / 2      # map point at the screen centre
        self.target = None                                  # map point to glide toward
        self.trauma = 0.0                                   # 0..1: how hard it shakes
        self.shake = (0.0, 0.0)                             # this frame's offset, screen pixels
        self._rng = rng or random.Random()
        self.x, self.y = self._clamped(self.x, self.y)

    # --- Where to look ---------------------------------------------------------------

    def set_map_size(self, map_width, map_height):
        """A new level may have another size: keep the view inside it."""
        self.map_width, self.map_height = map_width, map_height
        self.x, self.y = self._clamped(self.x, self.y)

    def set_target(self, x, y):
        self.target = (x, y)

    def snap_to(self, x, y):
        """Jump straight to (x, y), e.g. at the start of a level. No gliding, no shake."""
        self.x, self.y = self._clamped(x, y)
        self.target = (x, y)
        self.trauma = 0.0
        self.shake = (0.0, 0.0)

    def update(self, delta_time):
        """Glide toward the target and fade the shake. Call once per frame."""
        if self.target is not None:
            target_x, target_y = self._clamped(*self.target)
            # Move a part of the remaining way. Using exp() makes it frame-rate independent:
            # one 0.1 s step lands where ten 0.01 s steps do (1 - e^-kt is that share).
            share = 1.0 - math.exp(-settings.CAMERA_FOLLOW_SPEED * delta_time)
            self.x += (target_x - self.x) * share
            self.y += (target_y - self.y) * share
            self.x, self.y = self._clamped(self.x, self.y)
        self.trauma = max(0.0, self.trauma - settings.CAMERA_SHAKE_DECAY * delta_time)
        if self.trauma > 0.0:
            # trauma^2: a small trauma barely shakes, a big one shakes hard.
            size = self.trauma ** 2 * settings.CAMERA_SHAKE_MAX_PIXELS
            angle = self._rng.uniform(0.0, 2 * math.pi)
            self.shake = (math.cos(angle) * size, math.sin(angle) * size)
        else:
            self.shake = (0.0, 0.0)

    # --- Zoom and shake ---------------------------------------------------------------

    def change_zoom(self, step):
        """Zoom in (step > 0) or out (step < 0) by CAMERA_ZOOM_STEP per step."""
        self.zoom = _clamp(self.zoom + step * settings.CAMERA_ZOOM_STEP,
                           settings.CAMERA_MIN_ZOOM, settings.CAMERA_MAX_ZOOM)
        self.x, self.y = self._clamped(self.x, self.y)     # zooming out may show past an edge

    def add_trauma(self, amount):
        """Start (or strengthen) a shake: 0..1, it fades by itself."""
        self.trauma = _clamp(self.trauma + amount, 0.0, 1.0)

    # --- Converting between map and screen ---------------------------------------------

    def map_to_screen(self, x, y):
        """Map pixel -> screen pixel (without the shake)."""
        return (self.view_width / 2 + (x - self.x) * self.zoom,
                self.view_height / 2 + (y - self.y) * self.zoom)

    def screen_to_map(self, x, y):
        """Screen pixel -> map pixel. The exact inverse of map_to_screen; the shake is
        ignored on purpose, so a click lands where the player aimed."""
        return (self.x + (x - self.view_width / 2) / self.zoom,
                self.y + (y - self.view_height / 2) / self.zoom)

    def visible_rect(self):
        """(left, top, width, height) of the map area on screen, in map pixels (without
        the shake). Cut to the map, so it is never bigger than the map itself."""
        half_width = self.view_width / (2 * self.zoom)
        half_height = self.view_height / (2 * self.zoom)
        left, top = max(0.0, self.x - half_width), max(0.0, self.y - half_height)
        right = min(self.map_width, self.x + half_width)
        bottom = min(self.map_height, self.y + half_height)
        return left, top, right - left, bottom - top

    def _clamped(self, x, y):
        """Keep the visible area inside the map. On an axis where the map is smaller
        than the view, centre it instead (like the Full map view does)."""
        half_width = self.view_width / (2 * self.zoom)      # half the view, in map pixels
        half_height = self.view_height / (2 * self.zoom)
        if self.map_width <= 2 * half_width:
            x = self.map_width / 2
        else:
            x = _clamp(x, half_width, self.map_width - half_width)
        if self.map_height <= 2 * half_height:
            y = self.map_height / 2
        else:
            y = _clamp(y, half_height, self.map_height - half_height)
        return x, y
