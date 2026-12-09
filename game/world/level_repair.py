"""Repairs small mistakes in a generated level design, in code instead of asking Gemini again.

    design, notes = repair_design(design)     # notes: one short sentence per repair

Runs after the layout merge and before level_validator.validate_design(). It
never raises and never changes the design format; anything it cannot repair is
left for the validator to report (and that goes back to Gemini). The input dict
is not changed.

What it repairs (and the game check it reuses):
  * furniture partly outside its room, or overlapping an earlier piece -> dropped
    (a rug may lie under other furniture, as in the built-in levels); a hiding
    spot naming a dropped piece is dropped too
  * more guards / hiding spots than allowed -> the extras are dropped
  * a guard waypoint in a wall, furniture or a doorway (guard.find_route_problems) -> moved to
    the nearest good tile within WAYPOINT_SEARCH_RADIUS in the same room, else dropped;
    a waypoint the guard cannot walk to in a straight line -> an L-shaped detour through
    one corner waypoint if that works, else dropped; a guard left with fewer than 2
    waypoints -> a simple back-and-forth patrol in its room, else dropped
  * fewer guards than allowed -> guards with a simple patrol are added in rooms that
    have no guard and are not the start or exit room
  * loot the thief cannot collect (mission.find_loot_problems) -> moved to the nearest
    good tile in the same room, else dropped
  * required_value above the total loot value -> about 55% of the total
"""

import copy
import logging
import math

from game import settings
from game.guard import find_route_problems
from game.mission import LootItem, find_loot_problems, reachable_tiles
from game.world import generated_level as gen
from game.world.tilemap import Door, Furniture, Room, TileMap

logger = logging.getLogger(__name__)

WAYPOINT_SEARCH_RADIUS = 3     # tiles
REQUIRED_SHARE = 0.55          # required_value = about this share of all the loot


def repair_design(design):
    """(repaired copy of the design, notes). Never raises."""
    design = copy.deepcopy(design)
    notes = []
    try:
        _repair(design, notes)
    except Exception:                          # repairs are a bonus: never crash generation
        logger.exception("Level repair failed; the validator will report the problems")
    return design, notes


# --- Small helpers -------------------------------------------------------------------------

def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_tile(point):
    return isinstance(point, list) and len(point) == 2 and all(_is_int(v) for v in point)


def _list(design, field):
    value = design.get(field)
    return value if isinstance(value, list) else None


def _rect(item):
    """(x, y, width, height) of a furniture dict, or None if it is malformed."""
    values = (item.get("x"), item.get("y"), item.get("width", 1), item.get("height", 1))
    if not all(_is_int(v) for v in values) or values[2] < 1 or values[3] < 1:
        return None
    return values


def _inside(rect, x, y):
    rx, ry, width, height = rect
    return rx <= x < rx + width and ry <= y < ry + height


def _overlap(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _by_distance(tiles, x, y):
    return sorted(tiles, key=lambda tile: (math.hypot(tile[0] - x, tile[1] - y), tile[1], tile[0]))


# --- The repairs ---------------------------------------------------------------------------

def _repair(design, notes):
    rooms = _list(design, "rooms")
    if not rooms or not all(isinstance(room, dict) for room in rooms):
        return                                  # nothing to repair against
    rects = {room["id"]: gen.room_rect(room) for room in rooms
             if isinstance(room.get("id"), str)
             and all(_is_int(room.get(field)) for field in ("x", "y", "width", "height"))}

    _repair_furniture(design, rects, notes)
    _clamp_count(design, "guards", "guard", gen.MAX_GUARDS, notes)
    _clamp_count(design, "hiding_spots", "hiding spot", gen.MAX_HIDING_SPOTS, notes)

    tilemap = _tilemap(design, rects)
    _repair_guards(design, tilemap, notes)
    _repair_loot(design, tilemap, notes)
    _repair_required_value(design, notes)


def _repair_furniture(design, rects, notes):
    furniture = _list(design, "furniture")
    if furniture is None:
        return
    kept, kept_solid, dropped = [], [], set()
    for item in furniture:
        rect = _rect(item) if isinstance(item, dict) else None
        if rect is None or item.get("room") not in rects:
            kept.append(item)                   # malformed: the validator reports it
            continue
        room = rects[item["room"]]
        if not (_inside(room, rect[0], rect[1])
                and _inside(room, rect[0] + rect[2] - 1, rect[1] + rect[3] - 1)):
            notes.append(f"dropped furniture '{item.get('id')}': partly outside room '{item['room']}'")
            dropped.add(item.get("id"))
            continue
        if item.get("type") not in gen.NON_SOLID_FURNITURE:
            other = next((name for name, solid in kept_solid if _overlap(rect, solid)), None)
            if other is not None:
                notes.append(f"dropped furniture '{item.get('id')}': it overlaps '{other}'")
                dropped.add(item.get("id"))
                continue
            kept_solid.append((item.get("id"), rect))
        kept.append(item)
    design["furniture"] = kept

    spots = _list(design, "hiding_spots")
    if spots is not None and dropped:
        design["hiding_spots"] = []
        for number, spot in enumerate(spots, start=1):
            name = spot.get("furniture") if isinstance(spot, dict) else None
            if name in dropped:
                notes.append(f"dropped hiding spot {number}: its furniture '{name}' was dropped")
            else:
                design["hiding_spots"].append(spot)


def _clamp_count(design, field, what, limit, notes):
    entries = _list(design, field)
    if entries is not None and len(entries) > limit:
        design[field] = entries[:limit]
        notes.append(f"dropped {len(entries) - limit} {what}(s): at most {limit} are allowed")


def _tilemap(design, rects):
    """The map of the design so far (rooms, doors, well-formed furniture), for the game checks."""
    rooms = [Room(id=room_id, name=room_id, x=x, y=y, width=width, height=height, label_tile=(x, y))
             for room_id, (x, y, width, height) in rects.items()]
    doors = []
    for pair in _list(design, "connections") or []:
        if isinstance(pair, list) and len(pair) == 2 and all(r in rects for r in pair):
            tiles = gen.door_tiles(rects[pair[0]], rects[pair[1]])
            if tiles:
                doors.append(Door(id=f"door_{pair[0]}_{pair[1]}", rooms=tuple(pair), tiles=tiles))
    furniture = []
    for item in _list(design, "furniture") or []:
        rect = _rect(item) if isinstance(item, dict) else None
        if rect is not None and item.get("room") in rects:
            furniture.append(Furniture(id=str(item.get("id")), type=str(item.get("type")),
                                       room_id=item["room"], x=rect[0], y=rect[1], width=rect[2],
                                       height=rect[3],
                                       solid=item.get("type") not in gen.NON_SOLID_FURNITURE))
    return TileMap(width=gen.MAP_WIDTH, height=gen.MAP_HEIGHT, tile_size=settings.TILE_SIZE,
                   rooms=rooms, doors=doors, furniture=furniture)


# Guards ----------------------------------------------------------------------------------

def _pixels(tile, size):
    return (tile[0] + 0.5) * size, (tile[1] + 0.5) * size, 0.0


def _waypoint_ok(tilemap, tile):
    route = [_pixels(tile, tilemap.tile_size)]
    return not find_route_problems(tilemap, route, settings.GUARD_SIZE, settings.GUARD_SIZE, True)


def _segment_ok(tilemap, start, end):
    route = [_pixels(start, tilemap.tile_size), _pixels(end, tilemap.tile_size)]
    return not find_route_problems(tilemap, route, settings.GUARD_SIZE, settings.GUARD_SIZE, True)


def _home_room(tilemap, points):
    """The room most of the guard's waypoints are in (None if none is in a room)."""
    rooms = [tilemap.room_id_at(*point) for point in points]
    rooms = [room for room in rooms if room is not None]
    return max(rooms, key=rooms.count) if rooms else None


def _good_waypoint(tilemap, point):
    """Inside a room (a door tile is walkable, but the validator wants a room) and clear."""
    return tilemap.room_id_at(*point) is not None and _waypoint_ok(tilemap, point)


def _move_waypoint(tilemap, point, home, previous=None, following=None):
    """The nearest good tile within the search radius in the waypoint's room (or the
    guard's home room for a waypoint in a wall), or None. Tiles with a clear straight
    path to both neighbours come first, then to the `previous` one, then any."""
    room = tilemap.room_id_at(*point) or home
    radius = WAYPOINT_SEARCH_RADIUS
    tiles = [(point[0] + dx, point[1] + dy) for dy in range(-radius, radius + 1)
             for dx in range(-radius, radius + 1)]
    good = [tile for tile in _by_distance(tiles, *point)
            if tilemap.room_id_at(*tile) is not None and room in (None, tilemap.room_id_at(*tile))
            and _waypoint_ok(tilemap, tile)]
    neighbours = [n for n in (previous, following) if n is not None]
    both = [tile for tile in good if all(_segment_ok(tilemap, n, tile) for n in neighbours)]
    back = [tile for tile in good if previous is None or _segment_ok(tilemap, previous, tile)]
    good = both or back or good
    return list(good[0]) if good else None


def _corner(tilemap, start, end):
    """One corner tile that turns the blocked straight path start -> end into an L:
    (end.x, start.y) or (start.x, end.y). It must be a good waypoint in start's room
    and both new straight paths must be clear. None if neither works."""
    room = tilemap.room_id_at(*start)
    for corner in ([end[0], start[1]], [start[0], end[1]]):
        if corner in (start, end) or tilemap.room_id_at(*corner) != room:
            continue
        if (_good_waypoint(tilemap, corner) and _segment_ok(tilemap, start, corner)
                and _segment_ok(tilemap, corner, end)):
            return corner
    return None


def _simple_patrol(tilemap, start):
    """[one end, other end] of the longest clear horizontal or vertical line through
    `start` inside its room, for a back-and-forth (ping-pong) patrol. None if there is none."""
    room = tilemap.room_id_at(*start)
    if room is None or not _waypoint_ok(tilemap, start):
        return None
    lines = []
    for dx, dy in ((1, 0), (0, 1)):
        ends = []
        for sign in (-1, 1):
            x, y = start
            while (tilemap.room_id_at(x + sign * dx, y + sign * dy) == room
                   and _waypoint_ok(tilemap, (x + sign * dx, y + sign * dy))):
                x, y = x + sign * dx, y + sign * dy
            ends.append([x, y])
        if ends[0] != ends[1]:
            lines.append(ends)
    lines.sort(key=lambda ends: -math.hypot(ends[1][0] - ends[0][0], ends[1][1] - ends[0][1]))
    return next((ends for ends in lines if _segment_ok(tilemap, *ends)), None)


def _add_missing_guards(design, tilemap, guards, notes):
    """Too few guards: add guards with a simple patrol, each in a room that has no guard
    and is not the start or exit room (biggest room first)."""
    used = {design.get("start_room"), design.get("exit_room")}
    for guard in guards:
        points = guard.get("waypoints") if isinstance(guard, dict) else None
        if isinstance(points, list) and all(_is_tile(p) for p in points):
            used.add(_home_room(tilemap, points))
    ids = {guard.get("id") for guard in guards if isinstance(guard, dict)}
    rooms = sorted((room for room in tilemap.rooms if room.id not in used),
                   key=lambda room: -room.width * room.height)
    for room in rooms:
        if len(guards) >= gen.MIN_GUARDS:
            return
        center = (room.x + (room.width - 1) / 2, room.y + (room.height - 1) / 2)
        line = None
        for tile in _by_distance(room.covered_tiles(), *center):    # from the middle outwards
            line = _simple_patrol(tilemap, list(tile))
            if line is not None:
                break
        if line is None:
            continue
        number = 1
        while f"g_added_{number}" in ids:
            number += 1
        guard_id = f"g_added_{number}"
        ids.add(guard_id)
        guards.append({"id": guard_id, "waypoints": line, "ping_pong": True})
        notes.append(f"added guard '{guard_id}' in room '{room.id}' with a simple patrol from "
                     f"({line[0][0]},{line[0][1]}) to ({line[1][0]},{line[1][1]}): there were too few guards")


def _repair_guards(design, tilemap, notes):
    guards = _list(design, "guards")
    if guards is None:
        return
    kept_guards = []
    for guard in guards:
        points = guard.get("waypoints") if isinstance(guard, dict) else None
        if not isinstance(points, list) or not points or not all(_is_tile(p) for p in points):
            kept_guards.append(guard)           # malformed: the validator reports it
            continue
        name = guard.get("id")
        home = _home_room(tilemap, points)
        fixed = []
        loop = not guard.get("ping_pong", False) and len(points) > 2
        for index, point in enumerate(points):
            if _good_waypoint(tilemap, point):
                fixed.append(point)
                continue
            following = points[index + 1] if index + 1 < len(points) else (fixed[0] if loop and fixed else None)
            if following is not None and not _good_waypoint(tilemap, following):
                following = None                # it will move too: no use aiming at it
            moved = _move_waypoint(tilemap, point, home, fixed[-1] if fixed else None, following)
            if moved is None:
                notes.append(f"dropped guard '{name}' waypoint {index} at ({point[0]},{point[1]}): "
                             f"no free tile nearby")
            else:
                notes.append(f"moved guard '{name}' waypoint {index} from ({point[0]},{point[1]}) "
                             f"to ({moved[0]},{moved[1]})")
                fixed.append(moved)

        walkable = []
        for point in fixed:
            if walkable and point == walkable[-1]:
                continue                        # the same tile twice in a row
            if walkable and not _segment_ok(tilemap, walkable[-1], point):
                corner = _corner(tilemap, walkable[-1], point)
                if corner is None:
                    notes.append(f"dropped guard '{name}' waypoint at ({point[0]},{point[1]}): "
                                 f"the straight path to it is blocked")
                    continue
                notes.append(f"added a corner waypoint at ({corner[0]},{corner[1]}) to guard "
                             f"'{name}' on the way to ({point[0]},{point[1]})")
                walkable.append(corner)
            walkable.append(point)
        if not guard.get("ping_pong", False):   # a loop also walks last -> first
            while len(walkable) > 2 and not _segment_ok(tilemap, walkable[-1], walkable[0]):
                corner = _corner(tilemap, walkable[-1], walkable[0])
                if corner is not None:
                    notes.append(f"added a corner waypoint at ({corner[0]},{corner[1]}) to guard "
                                 f"'{name}' on the way back to the first waypoint")
                    walkable.append(corner)
                    break
                point = walkable.pop()
                notes.append(f"dropped guard '{name}' waypoint at ({point[0]},{point[1]}): "
                             f"the path back to the first waypoint is blocked")

        if len(walkable) < 2:
            line = _simple_patrol(tilemap, walkable[0]) if walkable else None
            if line is None:
                notes.append(f"dropped guard '{name}': fewer than 2 usable waypoints")
                continue
            walkable = line
            guard["ping_pong"] = True
            notes.append(f"gave guard '{name}' a simple patrol from ({line[0][0]},{line[0][1]}) "
                         f"to ({line[1][0]},{line[1][1]})")
        guard["waypoints"] = walkable
        kept_guards.append(guard)
    _add_missing_guards(design, tilemap, kept_guards, notes)
    design["guards"] = kept_guards


# Loot ------------------------------------------------------------------------------------

def _repair_loot(design, tilemap, notes):
    loot = _list(design, "loot")
    if loot is None:
        return
    reachable = set()                           # everything walkable from any door
    for door in tilemap.doors:
        for tile in door.tiles:
            if tile not in reachable:
                reachable |= reachable_tiles(tilemap, tile)

    def collectable(x, y):
        spot = LootItem(id="check", type="cash", x=x, y=y, value=1)   # only where it lies matters
        return not find_loot_problems(tilemap, spot, reachable)

    kept, used = [], set()
    for item in loot:
        if not isinstance(item, dict) or not (_is_int(item.get("x")) and _is_int(item.get("y"))):
            kept.append(item)                   # malformed: the validator reports it
            continue
        x, y = item["x"], item["y"]
        if collectable(x, y) and (x, y) not in used:
            kept.append(item)
            used.add((x, y))
            continue
        room_id = tilemap.room_id_at(x, y)
        rooms = [tilemap.get_room(room_id)] if room_id else tilemap.rooms
        tiles = [tile for room in rooms for tile in room.covered_tiles()]
        new = next((tile for tile in _by_distance(tiles, x, y)
                    if tile not in used and collectable(*tile)), None)
        if new is None:
            notes.append(f"dropped loot '{item.get('id')}' at ({x},{y}): "
                         f"the thief cannot reach it and there is no better tile")
            continue
        notes.append(f"moved loot '{item.get('id')}' from ({x},{y}) to ({new[0]},{new[1]})")
        item["x"], item["y"] = new
        kept.append(item)
        used.add(new)
    design["loot"] = kept


def _repair_required_value(design, notes):
    required = design.get("required_value")
    total = sum(item["value"] for item in _list(design, "loot") or []
                if isinstance(item, dict) and _is_int(item.get("value")) and item["value"] > 0)
    if _is_int(required) and total > 0 and required > total:
        design["required_value"] = max(1, round(total * REQUIRED_SHARE / 10) * 10)
        notes.append(f"lowered required_value from {required} to {design['required_value']} "
                     f"(the loot is worth {total})")
