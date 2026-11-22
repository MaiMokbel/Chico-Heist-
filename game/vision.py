"""Field of view: ray casting, line of sight and flashlight cones.

Everything here is plain geometry on the TileMap. There is no OpenGL and no
Pygame, so it can be unit-tested, and the renderer only has to draw the
polygon this file produces.

Coordinates are map pixels. Angles are in RADIANS with 0 pointing right (+x)
and positive angles turning clockwise on screen, because y grows downward:

    angle 0         -> right        angle pi/2   -> down
    angle pi (or -pi) -> left       angle -pi/2  -> up

What blocks sight? The same things that block walking: walls, solid
furniture and anything outside the map (TileMap.is_walkable() is False).
Doors and rugs do not block sight.

How rays travel
---------------
A ray is followed from tile to tile with the "DDA" grid-walking algorithm
(Amanatides & Woo): at each step it crosses whichever tile edge it reaches
first. That visits exactly the tiles the ray passes through, so the distance
it returns is the true distance to the face of the first obstacle.
"""

import itertools
import math

# Used to absorb floating-point rounding in comparisons.
SIGHT_EPSILON = 1e-6


def blocks_vision(tilemap, col, row):
    """True if the tile (col, row) stops light: wall, solid furniture, or off-map."""
    return not tilemap.is_walkable(col, row)


# --- Angles -------------------------------------------------------------------

def normalize_angle(angle):
    """Wrap any angle into the range (-pi, pi]."""
    angle = math.fmod(angle, 2 * math.pi)
    if angle > math.pi:
        angle -= 2 * math.pi
    elif angle <= -math.pi:
        angle += 2 * math.pi
    return angle


def angle_difference(target, source):
    """How far to turn from `source` to reach `target`, in (-pi, pi].

    Positive means turning clockwise on screen. The shortest way round is
    always chosen, so the difference between 179 and -179 degrees is 2 degrees.
    """
    return normalize_angle(target - source)


# --- Rays and lines of sight ----------------------------------------------------

def _trace(tilemap, origin_x, origin_y, dir_x, dir_y, max_distance):
    """Walk a ray tile by tile. Returns the distance to the first blocking tile,
    or max_distance if nothing blocks it. (dir_x, dir_y) must be a unit vector."""
    tile = tilemap.tile_size
    col = math.floor(origin_x / tile)
    row = math.floor(origin_y / tile)
    if blocks_vision(tilemap, col, row):
        return 0.0
    if dir_x == 0 and dir_y == 0:
        return max_distance

    step_col = 1 if dir_x > 0 else -1
    step_row = 1 if dir_y > 0 else -1

    # t_x / t_y: distance along the ray to the next vertical / horizontal tile
    # edge. delta_x / delta_y: extra distance to cross each following tile.
    if dir_x != 0:
        next_edge = (col + (1 if dir_x > 0 else 0)) * tile
        t_x = (next_edge - origin_x) / dir_x
        delta_x = tile / abs(dir_x)
    else:
        t_x = delta_x = math.inf
    if dir_y != 0:
        next_edge = (row + (1 if dir_y > 0 else 0)) * tile
        t_y = (next_edge - origin_y) / dir_y
        delta_y = tile / abs(dir_y)
    else:
        t_y = delta_y = math.inf

    while True:
        if t_x < t_y:  # the vertical edge comes first: step to the next column
            distance = t_x
            col += step_col
            t_x += delta_x
        else:          # the horizontal edge comes first: step to the next row
            distance = t_y
            row += step_row
            t_y += delta_y
        if distance >= max_distance:
            return max_distance
        if blocks_vision(tilemap, col, row):
            return distance


def cast_ray(tilemap, origin_x, origin_y, angle, max_distance):
    """Distance from the origin to the first obstacle along `angle`.

    Returns max_distance if the way is clear that far.
    """
    return _trace(tilemap, origin_x, origin_y,
                  math.cos(angle), math.sin(angle), max_distance)


def line_of_sight(tilemap, x1, y1, x2, y2):
    """True if no wall or solid furniture lies on the straight line between
    the two points."""
    dx, dy = x2 - x1, y2 - y1
    distance = math.hypot(dx, dy)
    if distance < SIGHT_EPSILON:
        return True
    hit = _trace(tilemap, x1, y1, dx / distance, dy / distance, distance)
    return hit >= distance


# --- The cone ---------------------------------------------------------------------

def point_in_cone(origin_x, origin_y, facing, fov, vision_range, point_x, point_y):
    """True if the point is within range AND inside the viewing angle.

    `facing` is the direction the cone points; `fov` is the full width of the
    cone in radians (so the cone reaches fov/2 to each side of `facing`).
    Walls are NOT considered here, only distance and angle.
    """
    dx, dy = point_x - origin_x, point_y - origin_y
    distance = math.hypot(dx, dy)
    if distance > vision_range:
        return False
    if distance < SIGHT_EPSILON:
        return True
    off_axis = abs(angle_difference(math.atan2(dy, dx), facing))
    return off_axis <= fov / 2 + SIGHT_EPSILON


def can_see_point(tilemap, origin_x, origin_y, facing, fov, vision_range, point_x, point_y):
    """True if the point is in the cone and nothing blocks the line to it."""
    return (point_in_cone(origin_x, origin_y, facing, fov, vision_range, point_x, point_y)
            and line_of_sight(tilemap, origin_x, origin_y, point_x, point_y))


def box_sample_points(center_x, center_y, width, height, inset=1.0):
    """Nine points covering a box: its center, corners and edge midpoints.

    The points sit `inset` pixels inside the box, so a box resting flush
    against a wall does not have points exactly on the wall's edge.
    """
    half_w = max(width / 2 - inset, 0)
    half_h = max(height / 2 - inset, 0)
    return [(center_x + sx * half_w, center_y + sy * half_h)
            for sx, sy in itertools.product((-1, 0, 1), repeat=2)]


def can_see_box(tilemap, origin_x, origin_y, facing, fov, vision_range,
                center_x, center_y, width, height):
    """True if ANY part of the box (a character's collision area) is visible.

    A character peeking out from behind a corner is seen as soon as one of the
    nine sample points is in the cone with a clear line of sight, rather than
    only when its exact center is visible.
    """
    return any(
        can_see_point(tilemap, origin_x, origin_y, facing, fov, vision_range, x, y)
        for x, y in box_sample_points(center_x, center_y, width, height)
    )


def visibility_polygon(tilemap, origin_x, origin_y, facing, fov, vision_range, ray_count):
    """The lit area of a flashlight, as polygon points for drawing.

    Casts `ray_count + 1` rays evenly across the cone. Each ray stops at the
    first wall or solid furniture it meets, so the shape is clipped by
    obstacles and never extends through them.

    Returns [(origin), (hit of first ray), ..., (hit of last ray)]. That order
    is exactly what a triangle fan needs. Near a corner the edge of the light
    is accurate to within the spacing between neighbouring rays.
    """
    points = [(origin_x, origin_y)]
    first_angle = facing - fov / 2
    for i in range(ray_count + 1):
        angle = first_angle + fov * i / ray_count
        distance = cast_ray(tilemap, origin_x, origin_y, angle, vision_range)
        points.append((origin_x + math.cos(angle) * distance,
                       origin_y + math.sin(angle) * distance))
    return points
