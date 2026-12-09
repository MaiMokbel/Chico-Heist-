"""Checks a generated level design ("Generated Level", Stage 1). Pure data, no drawing.

    errors = validate_design(design)     # [] = the design is valid

Every error is one short English sentence that names the id or tile at fault,
because Stage 2 sends these messages back to Gemini so it can fix its design.

Two passes:
  a) STRUCTURE, on the raw dict: fields, types, allowed values and limits, unique
     ids, room placement, doors, furniture/loot/waypoints inside rooms, ...
     If this pass finds errors, they are returned without running pass b.
  b) PLAYABILITY, on the built TileMap, reusing the game's own checks:
     mission.reachable_tiles / find_loot_problems / find_hiding_spot_problems and
     guard.find_route_problems.
"""

from game import settings
from game.guard import find_route_problems
from game.mission import find_hiding_spot_problems, find_loot_problems, reachable_tiles
from game.world import generated_level as gen

REQUIRED_FIELDS = (            # field -> (type, how to say it)
    ("name", str, "text"),
    ("required_value", int, "a whole number"),
    ("rooms", list, "a list"),
    ("connections", list, "a list"),
    ("furniture", list, "a list"),
    ("loot", list, "a list"),
    ("guards", list, "a list"),
    ("hiding_spots", list, "a list"),
    ("start_room", str, "text"),
    ("exit_room", str, "text"),
)


def validate_design(design):
    """All problems with a design, as a list of sentences. [] = valid."""
    if not isinstance(design, dict):
        return ["the design must be a JSON object"]
    errors = _check_structure(design)
    if errors:
        return errors
    return _check_playability(design)


# --- Small helpers -------------------------------------------------------------------------

def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_type(value, wanted):
    return _is_int(value) if wanted is int else isinstance(value, wanted)


def _inside(rect, x, y):
    rx, ry, width, height = rect
    return rx <= x < rx + width and ry <= y < ry + height


def _room_at(rects, x, y):
    return next((room_id for room_id, rect in rects.items() if _inside(rect, x, y)), None)


def _check_ids(kind, entries, errors):
    """Every entry needs a non-empty text 'id', used only once. Returns the good entries."""
    good, seen = [], set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append(f"{kind} number {index + 1} must be an object")
        elif not isinstance(entry.get("id"), str) or not entry["id"]:
            errors.append(f"{kind} number {index + 1} needs a text 'id'")
        elif entry["id"] in seen:
            errors.append(f"{kind} id '{entry['id']}' is used more than once")
        else:
            seen.add(entry["id"])
            good.append(entry)
    return good


def _check_ints(what, entry, fields, errors):
    """True if every field is a whole number (with a default of 1 for width/height)."""
    ok = True
    for field in fields:
        value = entry.get(field, 1) if field in ("width", "height") else entry.get(field)
        if not _is_int(value):
            errors.append(f"{what}: '{field}' must be a whole number")
            ok = False
    return ok


def _count(kind, entries, low, high, errors):
    if not low <= len(entries) <= high:
        errors.append(f"there must be {low} to {high} {kind}, not {len(entries)}")


# --- Pass a: structure ---------------------------------------------------------------------

def _check_structure(design):
    errors = []
    for field, wanted, words in REQUIRED_FIELDS:
        if field not in design:
            errors.append(f"missing field '{field}'")
        elif not _is_type(design[field], wanted):
            errors.append(f"field '{field}' must be {words}")
    if "theme" in design and not isinstance(design["theme"], str):
        errors.append("field 'theme' must be text")
    if errors:
        return errors                       # the checks below rely on these types
    if not design["name"].strip():
        errors.append("field 'name' must not be empty")

    rects = _check_rooms(design["rooms"], errors)
    _check_connections(design["connections"], rects, errors)
    furniture = _check_furniture(design["furniture"], rects, errors)
    total_value = _check_loot(design["loot"], rects, errors)
    _check_guards(design["guards"], rects, errors)
    _check_hiding_spots(design["hiding_spots"], furniture, errors)

    for field in ("start_room", "exit_room"):
        if design[field] not in rects:
            errors.append(f"{field} '{design[field]}' is not one of the rooms")
    required = design["required_value"]
    if required <= 0:
        errors.append("required_value must be above zero")
    elif required > total_value:
        errors.append(f"required_value {required} is more than all the loot together ({total_value})")
    return errors


def _check_rooms(rooms, errors):
    """Returns {room id: (x, y, width, height)} of the rooms that are well formed."""
    _count("rooms", rooms, gen.MIN_ROOMS, gen.MAX_ROOMS, errors)
    rects = {}
    for room in _check_ids("room", rooms, errors):
        what = f"room '{room['id']}'"
        if room.get("kind") not in gen.ROOM_KINDS:
            errors.append(f"{what}: unknown kind '{room.get('kind')}' "
                          f"(use one of: {', '.join(gen.ROOM_KINDS)})")
        if "width" not in room or "height" not in room:
            errors.append(f"{what}: 'width' and 'height' are required")
            continue
        if not _check_ints(what, room, ("x", "y", "width", "height"), errors):
            continue
        x, y, width, height = gen.room_rect(room)
        if width < gen.MIN_ROOM_SIZE or height < gen.MIN_ROOM_SIZE:
            errors.append(f"{what} is too small: rooms must be at least "
                          f"{gen.MIN_ROOM_SIZE}x{gen.MIN_ROOM_SIZE} tiles")
        if x < gen.ROOM_MIN_X or y < gen.ROOM_MIN_Y or x + width - 1 > gen.ROOM_MAX_X \
                or y + height - 1 > gen.ROOM_MAX_Y:
            errors.append(f"{what} goes outside the map (rooms must stay inside "
                          f"x {gen.ROOM_MIN_X}..{gen.ROOM_MAX_X} and y {gen.ROOM_MIN_Y}..{gen.ROOM_MAX_Y})")
        rects[room["id"]] = (x, y, width, height)

    ids = list(rects)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            ax, ay, aw, ah = rects[a]
            bx, by, bw, bh = rects[b]
            if ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah:
                errors.append(f"rooms '{a}' and '{b}' overlap")
            elif ax <= bx + bw and bx <= ax + aw and ay <= by + bh and by <= ay + ah:
                errors.append(f"rooms '{a}' and '{b}' touch: leave a 1-tile wall between them")
    return rects


def _check_connections(connections, rects, errors):
    links, seen = {room_id: set() for room_id in rects}, set()
    for pair in connections:
        if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(r, str) for r in pair)):
            errors.append(f"connection {pair!r} must be a list of 2 room ids")
            continue
        a, b = pair
        what = f"connection ['{a}','{b}']"
        unknown = [room_id for room_id in pair if room_id not in rects]
        if unknown:
            errors.append(f"{what}: unknown room '{unknown[0]}'")
        elif a == b:
            errors.append(f"{what}: a room cannot connect to itself")
        elif frozenset(pair) in seen:
            errors.append(f"{what} is listed more than once")
        elif gen.door_tiles(rects[a], rects[b]) is None:
            errors.append(f"{what}: these rooms do not share a wall (they need exactly 1 wall tile "
                          f"between them and at least {gen.DOOR_WIDTH} tiles of overlap along it)")
        else:
            seen.add(frozenset(pair))
            links[a].add(b)
            links[b].add(a)

    if rects:                               # every room must be reachable through the doors
        first = next(iter(rects))
        found, todo = {first}, [first]
        while todo:
            for other in links[todo.pop()] - found:
                found.add(other)
                todo.append(other)
        missing = [room_id for room_id in rects if room_id not in found]
        if missing:
            names = ", ".join(f"'{room_id}'" for room_id in missing)
            errors.append(f"rooms not connected to '{first}' through doors: {names}")


def _check_furniture(furniture, rects, errors):
    """Returns {furniture id: entry} of the pieces with a known type."""
    good = {}
    for item in _check_ids("furniture", furniture, errors):
        what = f"furniture '{item['id']}'"
        if item.get("type") not in gen.FURNITURE_TYPES:
            errors.append(f"{what}: unknown type '{item.get('type')}' "
                          f"(use one of: {', '.join(gen.FURNITURE_TYPES)})")
            continue
        good[item["id"]] = item
        if item.get("room") not in rects:
            errors.append(f"{what}: unknown room '{item.get('room')}'")
            continue
        if not _check_ints(what, item, ("x", "y", "width", "height"), errors):
            continue
        x, y, width, height = item["x"], item["y"], item.get("width", 1), item.get("height", 1)
        if width < 1 or height < 1:
            errors.append(f"{what}: width and height must be at least 1")
        elif not (_inside(rects[item["room"]], x, y)
                  and _inside(rects[item["room"]], x + width - 1, y + height - 1)):
            errors.append(f"{what} is not fully inside room '{item['room']}'")
    return good


def _check_loot(loot, rects, errors):
    """Returns the total value of the well-formed loot."""
    if not loot:
        errors.append("there must be at least 1 loot item")
    total = 0
    for item in _check_ids("loot", loot, errors):
        what = f"loot '{item['id']}'"
        if item.get("type") not in gen.LOOT_TYPES:
            errors.append(f"{what}: unknown type '{item.get('type')}' "
                          f"(use one of: {', '.join(gen.LOOT_TYPES)})")
        if not _check_ints(what, item, ("x", "y", "value"), errors):
            continue
        if not gen.MIN_LOOT_VALUE <= item["value"] <= gen.MAX_LOOT_VALUE:
            errors.append(f"{what}: value {item['value']} is outside "
                          f"{gen.MIN_LOOT_VALUE}..{gen.MAX_LOOT_VALUE}")
        else:
            total += item["value"]
        if _room_at(rects, item["x"], item["y"]) is None:
            errors.append(f"{what} at ({item['x']},{item['y']}) is not inside a room")
    return total


def _check_guards(guards, rects, errors):
    _count("guards", guards, gen.MIN_GUARDS, gen.MAX_GUARDS, errors)
    for guard in _check_ids("guard", guards, errors):
        what = f"guard '{guard['id']}'"
        points = guard.get("waypoints")
        if not isinstance(points, list) or len(points) < 2:
            errors.append(f"{what}: 'waypoints' must be a list of at least 2 [x, y] tiles")
        else:
            for index, point in enumerate(points):
                if not (isinstance(point, list) and len(point) == 2 and all(_is_int(v) for v in point)):
                    errors.append(f"{what} waypoint {index} must be [x, y] with whole numbers")
                elif _room_at(rects, *point) is None:
                    errors.append(f"{what} waypoint {index} at ({point[0]},{point[1]}) "
                                  f"is not inside a room")
        if "ping_pong" in guard and not isinstance(guard["ping_pong"], bool):
            errors.append(f"{what}: 'ping_pong' must be true or false")
        for field in ("speed", "wait_time"):
            if field in guard and not _is_number(guard[field]):
                errors.append(f"{what}: '{field}' must be a number")


def _check_hiding_spots(spots, furniture, errors):
    _count("hiding spots", spots, gen.MIN_HIDING_SPOTS, gen.MAX_HIDING_SPOTS, errors)
    for number, spot in enumerate(spots, start=1):
        name = spot.get("furniture") if isinstance(spot, dict) else None
        if not isinstance(name, str):
            errors.append(f"hiding spot {number} needs a text 'furniture'")
        elif name not in furniture:
            errors.append(f"hiding spot {number}: there is no furniture called '{name}'")
        elif furniture[name]["type"] in gen.NON_SOLID_FURNITURE:
            errors.append(f"hiding spot {number}: '{name}' is a {furniture[name]['type']}, "
                          f"which is not solid and gives no cover")


# --- Pass b: playability on the built map ----------------------------------------------------

def _guard_route(config, tile):
    """The route in pixels, (x, y, wait) per waypoint, built the same way Guard.__init__ does."""
    route = []
    for waypoint in config.waypoints:
        wait = waypoint[2] if len(waypoint) > 2 else config.wait_time
        route.append(((waypoint[0] + 0.5) * tile, (waypoint[1] + 0.5) * tile, wait))
    return route


def _check_playability(design):
    level, errors = gen.assemble_level(design)
    if errors:
        return errors
    tilemap = level.build_tilemap()
    start = tilemap.get_marker("player_start")
    reachable = reachable_tiles(tilemap, (start.x, start.y))

    exit_marker = tilemap.get_marker("exit")
    if not any(tile in reachable for tile in exit_marker.covered_tiles()):
        errors.append(f"the exit at ({exit_marker.x},{exit_marker.y}) in room '{exit_marker.room_id}' "
                      f"cannot be reached from the player start at ({start.x},{start.y})")
    for item in level.furniture:
        for tile in item.covered_tiles():
            door = tilemap.door_at(*tile)
            if door is not None:
                errors.append(f"furniture '{item.id}' covers door tile ({tile[0]},{tile[1]}) "
                              f"of door '{door.id}'")
    for item in level.loot:
        for problem in find_loot_problems(tilemap, item, reachable):
            errors.append(f"loot '{item.id}' at ({item.x},{item.y}): {problem}")
    for spot in level.hiding_spots:
        for problem in find_hiding_spot_problems(tilemap, spot, reachable):
            errors.append(f"hiding spot '{spot.id}' at ({spot.x},{spot.y}) "
                          f"next to '{spot.furniture_id}': {problem}")
    for config in level.guards:
        route = _guard_route(config, tilemap.tile_size)
        for problem in find_route_problems(tilemap, route, settings.GUARD_SIZE, settings.GUARD_SIZE,
                                           config.ping_pong):
            errors.append(f"guard '{config.id}' route: {problem}")
    return errors
