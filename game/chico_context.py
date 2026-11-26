"""What Chico knows about the game. Phase 7.

Two jobs, both run on the MAIN thread when the player asks Chico something:

    build_targets()   the ONLY places Chico may send the thief, each with a
                      name ("exit", "room:kitchen", "loot:office_cash", ...)
                      and the real walkable tiles behind that name.
    build_snapshot()  a small, plain summary of the current situation (rooms,
                      loot, guards, hiding spots, exit), made of strings,
                      numbers and booleans so it can be sent as JSON.

Gemini never sees pixel coordinates or internal objects, and it can never
name a tile: it may only pick one of the target names listed here. The game
turns that name back into tiles (see chico_actions.py).
"""

import math
from dataclasses import dataclass

from game import settings

# Aliases Chico may also use. The game picks the closest one by walking distance.
NEAREST_HIDING_SPOT = "nearest_hiding_spot"
NEAREST_LOOT = "nearest_loot"
ALIASES = (NEAREST_HIDING_SPOT, NEAREST_LOOT)

COMPASS = ("east", "south-east", "south", "south-west",
           "west", "north-west", "north", "north-east")


@dataclass(frozen=True)
class Target:
    """A place Chico may send the thief.

    name:  what Chico answers with, e.g. "room:kitchen".
    label: how to say it in a sentence, e.g. "the Kitchen".
    kind:  "exit", "room", "hiding_spot" or "loot".
    tiles: walkable tiles that count as "there". The game walks to the one
           with the shortest route.
    """

    name: str
    label: str
    kind: str
    tiles: tuple


# --- Small helpers ------------------------------------------------------------------

def player_tile(tilemap, player):
    tile = tilemap.tile_size
    return int(player.x // tile), int(player.y // tile)


def compass(dx, dy):
    """One of eight compass words for a direction. y grows DOWN (south)."""
    if dx == 0 and dy == 0:
        return "here"
    angle = math.degrees(math.atan2(dy, dx)) % 360
    return COMPASS[int((angle + 22.5) // 45) % 8]


def place_name(tilemap, tile_x, tile_y):
    """The room name for a tile, or 'a doorway' between rooms."""
    room_id = tilemap.room_id_at(tile_x, tile_y)
    if room_id is not None:
        return tilemap.get_room(room_id).name
    if tilemap.door_at(tile_x, tile_y) is not None:
        return "a doorway"
    return "unknown"


def _tiles_apart(tile_a, tile_b):
    """Straight-line distance in tiles (ignores walls), rounded for reading."""
    return round(math.hypot(tile_a[0] - tile_b[0], tile_a[1] - tile_b[1]), 1)


def _room_tiles(tilemap, room):
    """The room's walkable tiles, closest to the room's middle first."""
    middle_x = room.x + (room.width - 1) / 2
    middle_y = room.y + (room.height - 1) / 2
    tiles = [tile for tile in room.covered_tiles() if tilemap.is_walkable(*tile)]
    tiles.sort(key=lambda tile: (math.hypot(tile[0] - middle_x, tile[1] - middle_y), tile))
    return tuple(tiles[:6])        # a few candidates are enough if the middle is crowded


def _loot_tiles(tilemap, item):
    """Walkable tiles, in the item's own room, close enough to collect it.

    Loot often sits on furniture, so the thief stands beside it. A tile next to
    the item is at most 45 px away (diagonal), inside INTERACT_RANGE (48 px).
    """
    room_id = tilemap.room_id_at(item.x, item.y)
    tiles = []
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            tile = (item.x + dx, item.y + dy)
            if tilemap.is_walkable(*tile) and tilemap.room_id_at(*tile) == room_id:
                distance = math.hypot(dx, dy) * tilemap.tile_size
                if distance <= settings.INTERACT_RANGE:
                    tiles.append(tile)
    return tuple(tiles)


# --- Targets ------------------------------------------------------------------------

def build_targets(tilemap, mission):
    """Every place Chico may send the thief right now, keyed by name (in a fixed order)."""
    targets = {}

    exit_marker = tilemap.get_marker("exit")
    exit_tiles = tuple(tile for tile in exit_marker.covered_tiles() if tilemap.is_walkable(*tile))
    targets["exit"] = Target("exit", "the exit", "exit", exit_tiles)

    for room in tilemap.rooms:
        name = f"room:{room.id}"
        targets[name] = Target(name, f"the {room.name}", "room", _room_tiles(tilemap, room))

    for spot in mission.hiding_spots:
        name = f"hiding_spot:{spot.id}"
        furniture = tilemap.get_furniture(spot.furniture_id)
        label = f"the hiding spot by the {furniture.type.replace('_', ' ')}"
        tiles = ((spot.x, spot.y),) if tilemap.is_walkable(spot.x, spot.y) else ()
        targets[name] = Target(name, label, "hiding_spot", tiles)

    for item in mission.remaining_loot:
        name = f"loot:{item.id}"
        targets[name] = Target(name, f"the {item.name}", "loot", _loot_tiles(tilemap, item))

    return targets


def allowed_target_names(targets):
    """The names Chico may answer with: every target plus the two aliases."""
    return list(targets) + list(ALIASES)


# --- Snapshot -----------------------------------------------------------------------

def build_snapshot(tilemap, player, guards, mission, targets):
    """A small, plain description of the situation for Chico (JSON-ready)."""
    here = player_tile(tilemap, player)
    tile = tilemap.tile_size
    room_id = tilemap.room_id_at(*here)

    if room_id is not None:
        next_rooms = tilemap.connected_rooms(room_id)
    else:                                   # standing in a doorway: both sides are "next"
        door = tilemap.door_at(*here)
        next_rooms = sorted(door.rooms) if door is not None else []

    guard_reports = []
    for guard in guards:
        guard_tile = (int(guard.x // tile), int(guard.y // tile))
        facing_x, facing_y = guard.facing
        guard_reports.append({
            "room": place_name(tilemap, *guard_tile),
            "same_room_as_thief": room_id is not None and tilemap.room_id_at(*guard_tile) == room_id,
            "distance_tiles": _tiles_apart(here, guard_tile),
            "direction_from_thief": compass(guard_tile[0] - here[0], guard_tile[1] - here[1]),
            "facing": compass(round(facing_x, 3), round(facing_y, 3)),
            "spotting_thief": guard.is_spotting,
        })
    guard_reports.sort(key=lambda report: report["distance_tiles"])

    loot_reports = [{
        "target": f"loot:{item.id}",
        "item": item.name,
        "value": item.value,
        "room": place_name(tilemap, item.x, item.y),
        "distance_tiles": _tiles_apart(here, (item.x, item.y)),
    } for item in mission.remaining_loot]
    loot_reports.sort(key=lambda report: report["distance_tiles"])

    spot_reports = []
    for spot in mission.hiding_spots:
        target = targets.get(f"hiding_spot:{spot.id}")
        spot_reports.append({
            "target": f"hiding_spot:{spot.id}",
            "behind": tilemap.get_furniture(spot.furniture_id).type.replace("_", " "),
            "room": place_name(tilemap, spot.x, spot.y),
            "distance_tiles": _tiles_apart(here, (spot.x, spot.y)),
            "usable": bool(target and target.tiles),
        })
    spot_reports.sort(key=lambda report: report["distance_tiles"])

    exit_marker = tilemap.get_marker("exit")
    return {
        "thief": {
            "room": place_name(tilemap, *here),
            "hidden": player.hidden,
            "spotted_by_a_guard": any(guard.is_spotting for guard in guards),
            "auto_walking": False,           # filled in by the caller if it knows
        },
        "mission": {
            "status": "complete" if mission.is_complete else "active",
            "loot_value": mission.collected_value,
            "required_value": mission.required_value,
            "still_needed": mission.shortfall,
            "can_escape_now": mission.requirement_met,
            "items_collected": mission.collected_count,
            "items_total": mission.total_count,
        },
        "remaining_loot": loot_reports,
        "guards": guard_reports,
        "nearest_hiding_spots": spot_reports[:settings.CHICO_NEAREST_HIDING],
        "exit": {
            "target": "exit",
            "room": tilemap.get_room(exit_marker.room_id).name,
            "distance_tiles": _tiles_apart(here, (exit_marker.x, exit_marker.y)),
        },
        "next_rooms": [{"target": f"room:{rid}", "name": tilemap.get_room(rid).name}
                       for rid in next_rooms],
        "all_rooms": [{"target": f"room:{room.id}", "name": room.name} for room in tilemap.rooms],
        "allowed_targets": allowed_target_names(targets),
    }
