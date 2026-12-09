"""A level designed by Gemini ("Generated Level", Stage 1: offline only).

Gemini only makes the creative choices and sends them as a DESIGN, a dict like:

    {"name": "The Night Museum", "theme": "a museum at night", "required_value": 1200,
     "rooms": [{"id": "gallery", "kind": "gallery", "x": 1, "y": 1, "width": 12, "height": 8}, ...],
     "connections": [["gallery", "vault"], ...],          # these rooms get a door
     "furniture": [{"id": "gal_bench", "type": "bench", "room": "gallery",
                    "x": 4, "y": 4, "width": 4, "height": 1}, ...],   # width/height default 1
     "loot": [{"id": "gem_1", "type": "gem", "x": 5, "y": 5, "value": 400}, ...],
     "guards": [{"id": "g1", "waypoints": [[2, 2], [10, 2]], "ping_pong": true,
                 "speed": 80, "wait_time": 1.0}, ...],
     "hiding_spots": [{"furniture": "gal_bench"}, ...],
     "start_room": "lobby", "exit_room": "lobby"}

This file works out the exact geometry (doors, room names and colours, label
tiles, the exit and start markers, hiding-spot tiles) and builds the same
objects as level2_layout.py, then a game.levels.Level:

    level, errors = build_level(design)      # errors = [] when the level is good

level_validator.validate_design() does all the checking; build_level() runs it first.
Designs can be saved to and loaded from generated_levels/ (see save_design).
"""

import json
import logging
import math
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from game import settings
from game.guard import GuardConfig
from game.levels import LEVEL_COUNT, Level
from game.mission import HidingSpot, LootItem, find_hiding_spot_problems, reachable_tiles
from game.world import house_layout, level2_layout, level3_layout
from game.world.tilemap import Door, Furniture, Marker, Room, TileMap

logger = logging.getLogger(__name__)

# --- Limits (Stage 2 reuses these in Gemini's prompt and schema) ---------------------------

MAP_WIDTH = house_layout.MAP_WIDTH           # 40
MAP_HEIGHT = house_layout.MAP_HEIGHT         # 22
ROOM_MIN_X, ROOM_MAX_X = 1, MAP_WIDTH - 2    # room floors stay inside x 1..38
ROOM_MIN_Y, ROOM_MAX_Y = 1, MAP_HEIGHT - 2   # and y 1..20 (the outer wall is the map edge)
MIN_ROOM_SIZE = 3                            # tiles, both width and height
DOOR_WIDTH = 2                               # every door is 2 tiles wide, like level2_layout.py

# kind -> (display name, floor colour). The names all come from the built-in levels,
# so game.levels.all_room_words() already knows them (Chico's voice commands keep working).
ROOM_KINDS = {
    "kitchen": ("Kitchen", settings.ROOM_FLOOR_COLORS["kitchen"]),
    "living_room": ("Living Room", settings.ROOM_FLOOR_COLORS["living_room"]),
    "bedroom": ("Bedroom", settings.ROOM_FLOOR_COLORS["bedroom"]),
    "office": ("Office", settings.ROOM_FLOOR_COLORS["office"]),
    "hallway": ("Hallway", settings.ROOM_FLOOR_COLORS["hallway"]),
    "library": ("Library", level2_layout.FLOOR_COLORS["library"]),
    "studio": ("Studio", level2_layout.FLOOR_COLORS["studio"]),
    "garage": ("Garage", level2_layout.FLOOR_COLORS["garage"]),
    "dining_room": ("Dining Room", level2_layout.FLOOR_COLORS["dining_room"]),
    "laundry": ("Laundry", level2_layout.FLOOR_COLORS["laundry"]),
    "foyer": ("Foyer", level2_layout.FLOOR_COLORS["foyer"]),
    "gallery": ("Gallery", level3_layout.FLOOR_COLORS["gallery"]),
    "study": ("Study", level3_layout.FLOOR_COLORS["study"]),
    "lounge": ("Lounge", level3_layout.FLOOR_COLORS["lounge"]),
    "guest_room": ("Guest Room", level3_layout.FLOOR_COLORS["guest_room"]),
    "wine_cellar": ("Wine Cellar", level3_layout.FLOOR_COLORS["wine_cellar"]),
    "bathroom": ("Bathroom", level3_layout.FLOOR_COLORS["bathroom"]),
    "lobby": ("Lobby", level3_layout.FLOOR_COLORS["lobby"]),
}
FURNITURE_TYPES = tuple(settings.FURNITURE_COLORS)
NON_SOLID_FURNITURE = ("rug",)               # the only furniture you can walk over
LOOT_TYPES = ("cash", "gem", "watch", "gold_bar")

MIN_ROOMS, MAX_ROOMS = 4, 9
MIN_GUARDS, MAX_GUARDS = 2, 4
MIN_HIDING_SPOTS, MAX_HIDING_SPOTS = 3, 5
MIN_LOOT_VALUE, MAX_LOOT_VALUE = 100, 500
MIN_GUARD_SPEED, MAX_GUARD_SPEED = 60, 95    # clamped, not an error
MIN_WAIT_TIME, MAX_WAIT_TIME = 0.5, 2.0      # clamped, not an error

EXIT_SIZES = ((3, 2), (2, 2), (1, 1))        # the biggest free area that fits is used
GENERATED_LEVEL_NUMBER = LEVEL_COUNT + 1     # after the built-in levels
SAVE_FOLDER = Path(__file__).resolve().parents[2] / "generated_levels"


# --- Geometry ----------------------------------------------------------------------------

def room_rect(room):
    """(x, y, width, height) of a design room dict."""
    return room["x"], room["y"], room["width"], room["height"]


def door_tiles(rect_a, rect_b):
    """The 2 door tiles between two rooms, or None if they do not share a wall.

    Sharing a wall means exactly 1 wall tile between them and at least 2 tiles of
    overlap along that wall. The door sits in the middle of the overlap.
    """
    for (ax, ay, aw, ah), (bx, by, bw, bh) in ((rect_a, rect_b), (rect_b, rect_a)):
        if ax + aw + 1 == bx:                                    # b is right of a
            low, high = max(ay, by), min(ay + ah, by + bh)
            if high - low >= DOOR_WIDTH:
                first = low + (high - low - DOOR_WIDTH) // 2
                return tuple((ax + aw, first + i) for i in range(DOOR_WIDTH))
        if ay + ah + 1 == by:                                    # b is below a
            low, high = max(ax, bx), min(ax + aw, bx + bw)
            if high - low >= DOOR_WIDTH:
                first = low + (high - low - DOOR_WIDTH) // 2
                return tuple((first + i, ay + ah) for i in range(DOOR_WIDTH))
    return None


def _clamp(value, low, high):
    return max(low, min(high, value))


def _guard_config(data):
    """A GuardConfig from a design guard. Speed and wait time are clamped into the limits;
    every other setting keeps the GuardConfig default. Guards chase, like levels 2 and 3."""
    extra = {}
    if "speed" in data:
        extra["speed"] = _clamp(data["speed"], MIN_GUARD_SPEED, MAX_GUARD_SPEED)
    if "wait_time" in data:
        extra["wait_time"] = _clamp(data["wait_time"], MIN_WAIT_TIME, MAX_WAIT_TIME)
    return GuardConfig(id=data["id"], waypoints=tuple(tuple(point) for point in data["waypoints"]),
                       ping_pong=bool(data.get("ping_pong", False)), chases=True, **extra)


def _free_tiles(tilemap, room, taken):
    """Floor tiles of `room` with no furniture at all and not in `taken`, top to bottom."""
    return [tile for tile in room.covered_tiles()
            if not tilemap.furniture_at(*tile) and tile not in taken]


def _distance_to_guards(x, y, guard_tiles):
    return min((math.hypot(x - gx, y - gy) for gx, gy in guard_tiles), default=0.0)


def _place_exit(tilemap, room, free, guard_tiles):
    """The biggest free area (3x2, else 2x2, else 1x1) farthest from the guards' starts."""
    free = set(free)
    for width, height in EXIT_SIZES:
        best, best_distance = None, -1.0
        for x, y in room.covered_tiles():
            area = [(x + dx, y + dy) for dy in range(height) for dx in range(width)]
            if all(tile in free for tile in area):
                distance = _distance_to_guards(x + (width - 1) / 2, y + (height - 1) / 2, guard_tiles)
                if distance > best_distance:
                    best, best_distance = (x, y), distance
        if best is not None:
            return Marker(id="exit", type="exit", room_id=room.id, x=best[0], y=best[1],
                          width=width, height=height)
    return None


def patrol_tiles(guards, tile_size):
    """Every tile a guard's box touches while walking its patrol route (straight lines
    between the waypoints; a loop also walks last -> first, like guard.py)."""
    half = settings.GUARD_SIZE / 2
    tiles = set()
    for config in guards:
        points = [((x + 0.5) * tile_size, (y + 0.5) * tile_size) for x, y, *_ in config.waypoints]
        segments = list(zip(points, points[1:]))
        if not config.ping_pong and len(points) > 2:
            segments.append((points[-1], points[0]))
        for (x1, y1), (x2, y2) in segments or [(points[0], points[0])]:
            steps = max(1, math.ceil(math.hypot(x2 - x1, y2 - y1) / 8))   # every 8 px, like guard.py
            for i in range(steps + 1):
                x, y = x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps
                for tile_x in range(int((x - half) // tile_size), int((x + half) // tile_size) + 1):
                    for tile_y in range(int((y - half) // tile_size), int((y + half) // tile_size) + 1):
                        tiles.add((tile_x, tile_y))
    return tiles


def _place_hiding_spot(tilemap, spot_id, furniture, taken, reachable, avoid=()):
    """The first free floor tile touching `furniture`, in its room, that passes
    mission.find_hiding_spot_problems. Tiles in `avoid` (guard patrol lines) are only
    used when there is no other choice. None if there is no such tile."""
    room = tilemap.get_room(furniture.room_id)
    for allow_avoided in (False, True):
        for x, y in room.covered_tiles():
            if (x, y) in taken or ((x, y) in avoid) != allow_avoided:
                continue
            spot = HidingSpot(id=spot_id, furniture_id=furniture.id, x=x, y=y)
            if not find_hiding_spot_problems(tilemap, spot, reachable):
                return spot
    return None


def _label_tile(tilemap, room, taken):
    """A free floor tile for the room's name, as close to the room's centre as possible."""
    center_x, center_y = room.x + (room.width - 1) / 2, room.y + (room.height - 1) / 2
    free = _free_tiles(tilemap, room, taken) or room.covered_tiles()
    return min(free, key=lambda tile: math.hypot(tile[0] - center_x, tile[1] - center_y))


# --- Building ----------------------------------------------------------------------------

def assemble_level(design, number=GENERATED_LEVEL_NUMBER):
    """Turn a STRUCTURALLY valid design into a Level. Returns (level, errors).

    Assumes level_validator's structure checks passed. `errors` lists what could not
    be placed (the exit, the start, any hiding spot at all); then level is None.
    Use build_level() unless you already ran the structure checks.
    """
    rects = {room["id"]: room_rect(room) for room in design["rooms"]}
    rooms = [Room(id=room["id"], name=ROOM_KINDS[room["kind"]][0], x=room["x"], y=room["y"],
                  width=room["width"], height=room["height"], label_tile=(room["x"], room["y"]))
             for room in design["rooms"]]
    doors = [Door(id=f"door_{a}_{b}", rooms=(a, b), tiles=door_tiles(rects[a], rects[b]))
             for a, b in design["connections"]]
    furniture = [Furniture(id=item["id"], type=item["type"], room_id=item["room"],
                           x=item["x"], y=item["y"], width=item.get("width", 1),
                           height=item.get("height", 1), solid=item["type"] not in NON_SOLID_FURNITURE)
                 for item in design["furniture"]]
    loot = [LootItem(id=item["id"], type=item["type"], x=item["x"], y=item["y"], value=item["value"])
            for item in design["loot"]]
    guards = [_guard_config(guard) for guard in design["guards"]]

    # A map without markers is enough to find free tiles: markers never block walking.
    tilemap = TileMap(width=MAP_WIDTH, height=MAP_HEIGHT, tile_size=settings.TILE_SIZE,
                      rooms=rooms, doors=doors, furniture=furniture)
    guard_tiles = [tuple(guard.waypoints[0][:2]) for guard in guards]
    taken = {(item.x, item.y) for item in loot} | set(guard_tiles)
    errors = []

    exit_room = tilemap.get_room(design["exit_room"])
    exit_marker = _place_exit(tilemap, exit_room, _free_tiles(tilemap, exit_room, taken), guard_tiles)
    if exit_marker is None:
        errors.append(f"exit_room '{exit_room.id}' has no free floor tile for the exit")
        return None, errors
    taken |= set(exit_marker.covered_tiles())

    start_room = tilemap.get_room(design["start_room"])
    start_free = _free_tiles(tilemap, start_room, taken)
    if not start_free:
        errors.append(f"start_room '{start_room.id}' has no free floor tile for the player start")
        return None, errors
    start = max(start_free, key=lambda tile: _distance_to_guards(tile[0], tile[1], guard_tiles))
    start_marker = Marker(id="player_start", type="player_start", room_id=start_room.id,
                          x=start[0], y=start[1])
    taken.add(start)

    reachable = reachable_tiles(tilemap, start)
    on_patrol = patrol_tiles(guards, tilemap.tile_size)
    hiding_spots = []
    for number_of_spot, data in enumerate(design["hiding_spots"], start=1):
        furniture_item = tilemap.get_furniture(data["furniture"])
        spot = _place_hiding_spot(tilemap, f"h_{number_of_spot}", furniture_item, taken, reachable,
                                  on_patrol)
        if spot is None:
            logger.warning("Hiding spot %d skipped: no free reachable floor tile next to '%s'",
                           number_of_spot, furniture_item.id)
            continue
        hiding_spots.append(spot)
        taken.add((spot.x, spot.y))
    if not hiding_spots:
        errors.append("no hiding spot can be placed: each needs a free floor tile next to its "
                      "furniture, in the same room, that the thief can reach")
        return None, errors

    rooms = [replace(room, label_tile=_label_tile(tilemap, room, taken)) for room in rooms]
    level = Level(number=number, name=design["name"], rooms=tuple(rooms), doors=tuple(doors),
                  furniture=tuple(furniture), markers=(exit_marker, start_marker),
                  guards=tuple(guards), loot=tuple(loot), hiding_spots=tuple(hiding_spots),
                  required_value=design["required_value"],
                  floor_colors={room["id"]: ROOM_KINDS[room["kind"]][1] for room in design["rooms"]})
    return level, errors


def build_level(design, number=GENERATED_LEVEL_NUMBER):
    """Check a design and build its Level. Returns (level, []) or (None, errors).

    Every error is a short English sentence naming the id or tile at fault.
    """
    from game.world.level_validator import validate_design   # here: the validator imports this file
    errors = validate_design(design)
    if errors:
        return None, errors
    return assemble_level(design, number)


# --- Saving and loading designs ------------------------------------------------------------

def save_design(design, folder=None, now=None):
    """Write the design to <folder>/level_YYYYMMDD_HHMMSS.json and return its path.
    The folder (default generated_levels/ in the project) is created if missing.
    A file is never overwritten: a second save in the same second gets _2, then _3, ..."""
    folder = Path(folder) if folder is not None else SAVE_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    stem = (now or datetime.now()).strftime("level_%Y%m%d_%H%M%S")
    text = json.dumps(design, indent=2)
    number = 1
    while True:
        path = folder / (f"{stem}.json" if number == 1 else f"{stem}_{number}.json")
        try:
            with open(path, "x", encoding="utf-8") as file:     # "x" fails if the file exists
                file.write(text)
            return path
        except FileExistsError:
            number += 1


def _save_order(path):
    """Sort key for saved files, oldest first: (date, time, number). _10 comes after _9."""
    parts = path.stem.split("_")                    # ["level", date, time] or [..., number]
    number = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 1
    return parts[1:3], number


def load_design(path):
    """The design dict stored in a JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_newest_design(folder=None):
    """The newest saved design, or None if there is none. A file that cannot be read
    is skipped (with a log line) and the next newest one is tried."""
    folder = Path(folder) if folder is not None else SAVE_FOLDER
    if not folder.is_dir():
        return None
    for path in sorted(folder.glob("level_*.json"), key=_save_order, reverse=True):
        try:
            return load_design(path)
        except (OSError, ValueError) as error:
            logger.warning("Saved level %s skipped: %s", path.name, error)
    return None
