"""Collision between a moving box and the tile map.

A character is treated as a rectangle (a "box") centered on (x, y), measured
in map pixels. The TileMap is the only source of truth about what is solid:
we ask it `is_walkable(tile_x, tile_y)` for every tile the box overlaps.
Nothing about specific walls or furniture is hardcoded here.

Movement is resolved ONE AXIS AT A TIME. We move left/right first and, if that
hits something, snap the box flush against the obstacle. Then we do the same
for up/down. Because the axes are independent, pushing diagonally into a wall
cancels only the part of the movement that hits the wall, so the character
SLIDES along it instead of sticking.

This file knows nothing about Pygame or OpenGL, so it is easy to test.
"""

import math

# The box is shrunk by this many pixels when we ask "which tiles does it
# touch?". Without it, a box resting exactly against a wall (its edge on the
# tile boundary) could be reported as overlapping the wall because of tiny
# floating-point rounding errors, and the character would get stuck.
EPSILON = 1e-6


def blocked_tiles(tilemap, x, y, width, height):
    """List the (tile_x, tile_y) tiles that a box overlaps and cannot stand on.

    Uses TileMap.is_walkable(), so walls, solid furniture and anything outside
    the map all count as blocked, while floors, doors and rugs do not.
    """
    tile = tilemap.tile_size
    first_col = math.floor((x - width / 2 + EPSILON) / tile)
    last_col = math.floor((x + width / 2 - EPSILON) / tile)
    first_row = math.floor((y - height / 2 + EPSILON) / tile)
    last_row = math.floor((y + height / 2 - EPSILON) / tile)

    return [
        (col, row)
        for row in range(first_row, last_row + 1)
        for col in range(first_col, last_col + 1)
        if not tilemap.is_walkable(col, row)
    ]


def box_is_blocked(tilemap, x, y, width, height):
    """True if the box overlaps any tile it cannot stand on."""
    return bool(blocked_tiles(tilemap, x, y, width, height))


def _move_x(tilemap, x, y, width, height, dx):
    """Move horizontally by dx. If that hits something, stop flush against it."""
    if dx == 0:
        return x
    new_x = x + dx
    blocked = blocked_tiles(tilemap, new_x, y, width, height)
    if not blocked:
        return new_x

    tile = tilemap.tile_size
    columns = [col for col, _ in blocked]
    if dx > 0:
        # Moving right: our right edge stops at the left edge of the obstacle.
        return min(columns) * tile - width / 2
    # Moving left: our left edge stops at the right edge of the obstacle.
    return (max(columns) + 1) * tile + width / 2


def _move_y(tilemap, x, y, width, height, dy):
    """Move vertically by dy. If that hits something, stop flush against it."""
    if dy == 0:
        return y
    new_y = y + dy
    blocked = blocked_tiles(tilemap, x, new_y, width, height)
    if not blocked:
        return new_y

    tile = tilemap.tile_size
    rows = [row for _, row in blocked]
    if dy > 0:
        # Moving down: our bottom edge stops at the top edge of the obstacle.
        return min(rows) * tile - height / 2
    # Moving up: our top edge stops at the bottom edge of the obstacle.
    return (max(rows) + 1) * tile + height / 2


def move_box(tilemap, x, y, width, height, dx, dy):
    """Move a box by (dx, dy) pixels, stopping at obstacles. Returns (x, y).

    The movement is cut into small steps (at most half a tile each). That way
    even a very long frame, or a very fast character, cannot jump over a thin
    wall ("tunneling"): every step is checked against the map.
    """
    longest = max(abs(dx), abs(dy))
    steps = max(1, math.ceil(longest / (tilemap.tile_size / 2)))
    step_dx = dx / steps
    step_dy = dy / steps

    for _ in range(steps):
        x = _move_x(tilemap, x, y, width, height, step_dx)
        y = _move_y(tilemap, x, y, width, height, step_dy)
    return x, y
