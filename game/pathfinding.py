"""A* pathfinding on the tile grid. Pure logic: no pygame, no OpenGL.

The TileMap is the only source of truth about where one can walk: a tile is
usable when TileMap.is_walkable(x, y) is True (floors, doors and rugs; never
walls, solid furniture or anything off the map). Nothing about specific walls
or furniture is hardcoded here, and the collision system is not touched.

How A* works, in short
----------------------
A* explores outward from the start, always expanding the tile with the lowest
    f = g + h
where g is the real cost walked so far and h is a cheap guess of the cost
still to go. Because the guess never overestimates, the first time the goal
is taken from the queue the path found is the cheapest one.

Movement rules
--------------
* 8 directions: a straight step costs 1, a diagonal step costs sqrt(2).
* No corner-cutting: a diagonal step is only allowed if BOTH tiles it passes
  between are walkable too. Otherwise a character would squeeze through the
  gap between two diagonally touching obstacles, which its body cannot do.
* Heuristic: the "octile distance", which is the exact cost on an empty grid
  with these step costs, so it never overestimates (and is consistent).
"""

import heapq
import math
from dataclasses import dataclass

PATH_FOUND = "found"
PATH_ALREADY_THERE = "already_there"   # start and goal are the same tile
PATH_INVALID_START = "invalid_start"   # the start tile cannot be stood on
PATH_INVALID_GOAL = "invalid_goal"     # the goal is a wall, solid furniture or off the map
PATH_UNREACHABLE = "unreachable"       # the goal is fine but no route leads to it

DIAGONAL_COST = math.sqrt(2)

# (step_x, step_y, cost of that step)
_STEPS = (
    (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
    (1, 1, DIAGONAL_COST), (1, -1, DIAGONAL_COST),
    (-1, 1, DIAGONAL_COST), (-1, -1, DIAGONAL_COST),
)


@dataclass(frozen=True)
class PathResult:
    """The answer to a path request.

    status: one of the PATH_* constants.
    tiles:  the route as ((x, y), ...) from the start tile to the goal tile,
            both included. Empty unless a route exists.
    cost:   the walking cost of the route (a diagonal counts as sqrt(2)).
    """

    status: str
    tiles: tuple = ()
    cost: float = 0.0

    @property
    def found(self):
        """True only when there is a route to walk (not for 'already there')."""
        return self.status == PATH_FOUND


def octile_distance(tile_a, tile_b):
    """The cheapest cost between two tiles on an EMPTY grid (the A* heuristic)."""
    dx = abs(tile_a[0] - tile_b[0])
    dy = abs(tile_a[1] - tile_b[1])
    return max(dx, dy) + (DIAGONAL_COST - 1) * min(dx, dy)


def _can_step(tilemap, tile, step_x, step_y):
    """True if one step from `tile` is allowed by the movement rules."""
    target_x, target_y = tile[0] + step_x, tile[1] + step_y
    if not tilemap.is_walkable(target_x, target_y):
        return False
    if step_x and step_y:  # a diagonal: both tiles it passes between must be free too
        return (tilemap.is_walkable(tile[0] + step_x, tile[1])
                and tilemap.is_walkable(tile[0], tile[1] + step_y))
    return True


def find_path(tilemap, start, goal):
    """Find the cheapest route from the start tile to the goal tile.

    Both are (tile_x, tile_y). Never raises for bad input: the PathResult
    status says what happened.
    """
    start, goal = tuple(start), tuple(goal)
    if not tilemap.is_walkable(*start):
        return PathResult(PATH_INVALID_START)
    if not tilemap.is_walkable(*goal):
        return PathResult(PATH_INVALID_GOAL)
    if start == goal:
        return PathResult(PATH_ALREADY_THERE, (start,), 0.0)

    cost_so_far = {start: 0.0}   # g: cheapest known cost to reach each tile
    came_from = {}               # for rebuilding the route at the end
    closed = set()               # tiles whose best route is final
    counter = 0                  # makes equal entries come out in a fixed order
    guess = octile_distance(start, goal)
    queue = [(guess, guess, counter, start)]   # (f, h, order, tile)

    while queue:
        _, _, _, current = heapq.heappop(queue)
        if current in closed:
            continue                              # an outdated queue entry
        if current == goal:
            return PathResult(PATH_FOUND, _rebuild(came_from, goal), cost_so_far[goal])
        closed.add(current)

        for step_x, step_y, step_cost in _STEPS:
            neighbour = (current[0] + step_x, current[1] + step_y)
            if neighbour in closed or not _can_step(tilemap, current, step_x, step_y):
                continue
            new_cost = cost_so_far[current] + step_cost
            if new_cost < cost_so_far.get(neighbour, math.inf):
                cost_so_far[neighbour] = new_cost
                came_from[neighbour] = current
                guess = octile_distance(neighbour, goal)
                counter += 1
                heapq.heappush(queue, (new_cost + guess, guess, counter, neighbour))

    return PathResult(PATH_UNREACHABLE)   # explored everything reachable: the goal is not in it


def _rebuild(came_from, goal):
    """Walk the 'came from' links backwards from the goal, then reverse them."""
    tiles = [goal]
    while tiles[-1] in came_from:
        tiles.append(came_from[tiles[-1]])
    tiles.reverse()
    return tuple(tiles)
