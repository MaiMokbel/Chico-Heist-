"""The three levels of Sneaky Heist (Phase 11).

A Level is DATA: one map (rooms, doors, furniture, markers), its guards, its
loot and hiding spots, and how much loot is needed. It also knows how to turn
that data into the game objects, using the same builders as always:

    level = get_level(2)
    tilemap = level.build_tilemap()          # a TileMap, 40 x 22 tiles like level 1
    guards = level.build_guards(tilemap)     # guard_layout.build_guards
    mission = level.build_mission(tilemap)   # loot_layout.build_mission

Level 1 is the original house and simply points at house_layout.py,
guard_layout.py and loot_layout.py, so it stays exactly as it was. Every map
must have an "exit" marker and a "player_start" marker (the start position).

Start on another level for testing:   set SNEAKY_LEVEL=2   (1-3, default 1)
A valid SNEAKY_LEVEL also skips the start menu (Phase 12).
"""

import os
from dataclasses import dataclass

from game import settings
from game.world import guard_layout, house_layout, level2_layout, level3_layout, loot_layout
from game.world.tilemap import TileMap


@dataclass(frozen=True)
class Level:
    number: int
    name: str
    rooms: tuple
    doors: tuple
    furniture: tuple
    markers: tuple           # includes "exit" and "player_start"
    guards: tuple            # GuardConfig
    loot: tuple              # LootItem
    hiding_spots: tuple      # HidingSpot
    required_value: int
    floor_colors: dict       # room id -> (r, g, b)

    def build_tilemap(self):
        return TileMap(width=house_layout.MAP_WIDTH, height=house_layout.MAP_HEIGHT,
                       tile_size=settings.TILE_SIZE, rooms=self.rooms, doors=self.doors,
                       furniture=self.furniture, markers=self.markers)

    def build_guards(self, tilemap):
        return guard_layout.build_guards(tilemap, list(self.guards))

    def build_mission(self, tilemap):
        return loot_layout.build_mission(tilemap, self.loot, self.hiding_spots, self.required_value)


def _level(number, name, layout, guards, loot, hiding_spots, required_value, floor_colors):
    return Level(number=number, name=name, rooms=tuple(layout.ROOMS), doors=tuple(layout.DOORS),
                 furniture=tuple(layout.FURNITURE), markers=tuple(layout.MARKERS),
                 guards=tuple(guards), loot=tuple(loot), hiding_spots=tuple(hiding_spots),
                 required_value=required_value, floor_colors=floor_colors)


LEVELS = (
    _level(1, "The House", house_layout, guard_layout.GUARDS, loot_layout.LOOT,
           loot_layout.HIDING_SPOTS, loot_layout.REQUIRED_LOOT_VALUE, settings.ROOM_FLOOR_COLORS),
    _level(2, level2_layout.NAME, level2_layout, level2_layout.GUARDS, level2_layout.LOOT,
           level2_layout.HIDING_SPOTS, level2_layout.REQUIRED_LOOT_VALUE, level2_layout.FLOOR_COLORS),
    _level(3, level3_layout.NAME, level3_layout, level3_layout.GUARDS, level3_layout.LOOT,
           level3_layout.HIDING_SPOTS, level3_layout.REQUIRED_LOOT_VALUE, level3_layout.FLOOR_COLORS),
)
LEVEL_COUNT = len(LEVELS)


def get_level(number):
    """Level `number` (1 = the house)."""
    return LEVELS[number - 1]


def level_number_from_environment(environ=None):
    """The starting level from SNEAKY_LEVEL (1-3). Missing or invalid values give 1."""
    environ = os.environ if environ is None else environ
    try:
        number = int(environ.get("SNEAKY_LEVEL", "1").strip())
    except ValueError:
        return 1
    return number if 1 <= number <= LEVEL_COUNT else 1


def level_requested_by_environment(environ=None):
    """True if SNEAKY_LEVEL holds a valid level (1-3): then the game skips the start
    menu and goes straight to that level (Phase 12, for testing)."""
    environ = os.environ if environ is None else environ
    return environ.get("SNEAKY_LEVEL", "").strip() in [str(n) for n in range(1, LEVEL_COUNT + 1)]


def all_room_words(levels=LEVELS):
    """Every room name of every level as spoken words: 'living room', 'hallway',
    'entrance', 'wine cellar', ... (a name like 'Hallway / Entrance' gives both parts)."""
    words = []
    for level in levels:
        for room in level.rooms:
            for part in room.name.split("/"):
                word = " ".join(part.lower().split())
                if word and word not in words:
                    words.append(word)
    return tuple(words)
