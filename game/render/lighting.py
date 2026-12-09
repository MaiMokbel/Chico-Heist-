"""Darkness mode: the shapes of the lights. Pure math, NO OpenGL, so it can be unit-tested.

The renderer turns these shapes into a "light mask" (see Renderer.draw_darkness).
Every light is a polygon that starts at the light's centre and then goes round
its edge, already clipped by walls and solid furniture, exactly like a guard's
vision polygon:  [(centre), (edge point 1), (edge point 2), ...]
That order is what a GL_TRIANGLE_FAN needs.

Darkness is visual only: none of this changes what guards can see.
"""

import math

from game import settings
from game.vision import cast_ray, visibility_polygon

FULL_CIRCLE = 2 * math.pi
EDGE_STEP = 0.5       # px: a lamp ray starts this far outside its furniture


def light_fan(polygon, radius, darkness=settings.DARKNESS_ALPHA):
    """The vertices of one light for a triangle fan: [(x, y, alpha), ...].

    alpha is how DARK the mask is there: 0.0 (fully lit) at the centre, growing
    with the distance from the centre to `darkness` at `radius`. A point the
    walls cut off early is part-lit, so the light fades smoothly to its edge
    (OpenGL blends the alpha between the vertices of each triangle).
    """
    if len(polygon) < 3 or radius <= 0:
        return []
    center_x, center_y = polygon[0]
    fan = [(center_x, center_y, 0.0)]
    for x, y in polygon[1:]:
        distance = math.hypot(x - center_x, y - center_y)
        fan.append((x, y, darkness * min(1.0, distance / radius)))
    return fan


def glow_polygon(tilemap, x, y, radius, ray_count):
    """A round glow around (x, y) that walls and solid furniture cut off:
    a vision polygon that looks all the way round (360 degrees)."""
    return visibility_polygon(tilemap, x, y, 0.0, FULL_CIRCLE, radius, ray_count)


def lamp_furniture(tilemap, lamp_types=settings.LAMP_FURNITURE_TYPES):
    """The furniture that holds a lamp (desks, TV stands, stoves): [(furniture, x, y)],
    with (x, y) the centre of the piece in map pixels."""
    tile = tilemap.tile_size
    return [(item, (item.x + item.width / 2) * tile, (item.y + item.height / 2) * tile)
            for item in tilemap.furniture if item.type in lamp_types]


def _distance_out_of(item, tile, x, y, dir_x, dir_y):
    """How far a ray from (x, y) inside the furniture travels before it leaves it."""
    left, top = item.x * tile, item.y * tile
    right, bottom = left + item.width * tile, top + item.height * tile
    exits = []
    if dir_x > 0:
        exits.append((right - x) / dir_x)
    elif dir_x < 0:
        exits.append((left - x) / dir_x)
    if dir_y > 0:
        exits.append((bottom - y) / dir_y)
    elif dir_y < 0:
        exits.append((top - y) / dir_y)
    return min(exits) if exits else 0.0


def lamp_polygon(tilemap, item, x, y, radius, ray_count):
    """The light of a lamp standing on `item`, centred at (x, y).

    A ray cast from inside solid furniture stops at once (vision.cast_ray treats
    the start tile as blocked), so each ray starts just OUTSIDE the furniture and
    the lamp lights its own piece plus the room around it, cut off by walls.
    """
    tile = tilemap.tile_size
    points = [(x, y)]
    for index in range(ray_count + 1):
        angle = FULL_CIRCLE * index / ray_count
        dir_x, dir_y = math.cos(angle), math.sin(angle)
        start = _distance_out_of(item, tile, x, y, dir_x, dir_y) + EDGE_STEP
        if start >= radius:
            distance = radius
        else:
            distance = start + cast_ray(tilemap, x + dir_x * start, y + dir_y * start,
                                        angle, radius - start)
        points.append((x + dir_x * distance, y + dir_y * distance))
    return points
