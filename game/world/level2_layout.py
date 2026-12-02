"""Level 2: the Townhouse. Seven rooms, three guards. (Phase 11)

This is DATA, like house_layout.py, guard_layout.py and loot_layout.py: the
map, the guards, the loot and the hiding spots of one level. game/levels.py
turns it into a playable level. Coordinates are tiles (x, y); (0, 0) is the
top-left tile. The map is 40 x 22 tiles, the same size as level 1.

    x: 0           13          26            39
  y=0  +-----------+-----------+-------------+
       |  LIBRARY  D  STUDIO   D MASTER BED  |
  y=9  +--D--------+---D-------+------D------+
       | GARAGE D DINING  D LAUNDRY D FOYER  |   (exit + start in the Foyer)
  y=21 +--------+---------+---------+--------+

Guards: g2_library loops round the reading table; g2_dining walks Dining Room
<-> Garage; g2_foyer walks Master Bedroom -> Foyer and back.
"""

from game.guard import GuardConfig
from game.mission import HidingSpot, LootItem
from game.world.tilemap import Door, Furniture, Marker, Room

NAME = "The Townhouse"
REQUIRED_LOOT_VALUE = 1100          # of 2000 in total

ROOMS = [
    Room(id="library", name="Library", x=1, y=1, width=12, height=8, label_tile=(3, 7)),
    Room(id="studio", name="Studio", x=14, y=1, width=12, height=8, label_tile=(16, 2)),
    Room(id="master_bedroom", name="Master Bedroom", x=27, y=1, width=12, height=8, label_tile=(30, 7)),
    Room(id="garage", name="Garage", x=1, y=10, width=8, height=11, label_tile=(4, 13)),
    Room(id="dining_room", name="Dining Room", x=10, y=10, width=9, height=11, label_tile=(14, 18)),
    Room(id="laundry", name="Laundry", x=20, y=10, width=8, height=11, label_tile=(23, 13)),
    Room(id="foyer", name="Foyer", x=29, y=10, width=10, height=11, label_tile=(34, 12)),
]

DOORS = [
    Door(id="d2_library_studio", rooms=("library", "studio"), tiles=((13, 4), (13, 5))),
    Door(id="d2_studio_master", rooms=("studio", "master_bedroom"), tiles=((26, 4), (26, 5))),
    Door(id="d2_library_garage", rooms=("library", "garage"), tiles=((4, 9), (5, 9))),
    Door(id="d2_studio_dining", rooms=("studio", "dining_room"), tiles=((15, 9), (16, 9))),
    Door(id="d2_master_foyer", rooms=("master_bedroom", "foyer"), tiles=((33, 9), (34, 9))),
    Door(id="d2_garage_dining", rooms=("garage", "dining_room"), tiles=((9, 15), (9, 16))),
    Door(id="d2_dining_laundry", rooms=("dining_room", "laundry"), tiles=((19, 15), (19, 16))),
    Door(id="d2_laundry_foyer", rooms=("laundry", "foyer"), tiles=((28, 15), (28, 16))),
]

FURNITURE = [
    # Library
    Furniture(id="lib_bookshelf_01", type="bookshelf", room_id="library", x=1, y=1, width=4, height=1),
    Furniture(id="lib_bookshelf_02", type="bookshelf", room_id="library", x=7, y=1, width=5, height=1),
    Furniture(id="lib_table", type="table", room_id="library", x=4, y=4, width=4, height=2),
    Furniture(id="lib_armchair", type="armchair", room_id="library", x=10, y=6, width=2, height=2),
    Furniture(id="lib_plant", type="plant", room_id="library", x=12, y=8),
    # Studio
    Furniture(id="studio_rug", type="rug", room_id="studio", x=16, y=3, width=8, height=4, solid=False),
    Furniture(id="studio_tv", type="tv_stand", room_id="studio", x=17, y=1, width=6, height=1),
    Furniture(id="studio_sofa", type="sofa", room_id="studio", x=17, y=7, width=6, height=2),
    Furniture(id="studio_armchair", type="armchair", room_id="studio", x=14, y=1, width=2, height=2),
    Furniture(id="studio_plant", type="plant", room_id="studio", x=25, y=1),
    # Master bedroom
    Furniture(id="master_bed", type="bed", room_id="master_bedroom", x=33, y=1, width=4, height=4),
    Furniture(id="master_nightstand", type="nightstand", room_id="master_bedroom", x=32, y=1),
    Furniture(id="master_wardrobe", type="wardrobe", room_id="master_bedroom", x=27, y=1, width=2, height=3),
    Furniture(id="master_dresser", type="dresser", room_id="master_bedroom", x=38, y=5, width=1, height=3),
    Furniture(id="master_rug", type="rug", room_id="master_bedroom", x=29, y=5, width=5, height=3,
              solid=False),
    # Garage
    Furniture(id="garage_bench", type="bench", room_id="garage", x=1, y=12, width=1, height=4),
    Furniture(id="garage_table", type="table", room_id="garage", x=3, y=17, width=3, height=2),
    Furniture(id="garage_cabinet", type="filing_cabinet", room_id="garage", x=6, y=11, width=2, height=1),
    Furniture(id="garage_bin", type="bin", room_id="garage", x=8, y=20),
    # Dining room
    Furniture(id="dining_table", type="table", room_id="dining_room", x=12, y=12, width=5, height=3),
    Furniture(id="dining_chair_01", type="chair", room_id="dining_room", x=11, y=13),
    Furniture(id="dining_chair_02", type="chair", room_id="dining_room", x=17, y=13),
    Furniture(id="dining_counter", type="counter", room_id="dining_room", x=10, y=19, width=3, height=2),
    Furniture(id="dining_plant", type="plant", room_id="dining_room", x=18, y=10),
    # Laundry
    Furniture(id="laundry_sink", type="sink", room_id="laundry", x=20, y=10, width=2, height=1),
    Furniture(id="laundry_counter", type="counter", room_id="laundry", x=24, y=10, width=3, height=1),
    Furniture(id="laundry_cabinet", type="shoe_cabinet", room_id="laundry", x=20, y=19, width=4, height=1),
    Furniture(id="laundry_bin", type="bin", room_id="laundry", x=27, y=20),
    # Foyer
    Furniture(id="foyer_coat_rack", type="coat_rack", room_id="foyer", x=29, y=11),
    Furniture(id="foyer_console", type="console_table", room_id="foyer", x=36, y=11, width=3, height=1),
    Furniture(id="foyer_rug", type="rug", room_id="foyer", x=31, y=14, width=6, height=2, solid=False),
    Furniture(id="foyer_bench", type="bench", room_id="foyer", x=30, y=20, width=4, height=1),
    Furniture(id="foyer_plant", type="plant", room_id="foyer", x=38, y=14),
]

MARKERS = [
    Marker(id="exit", type="exit", room_id="foyer", x=35, y=18, width=3, height=2),
    Marker(id="player_start", type="player_start", room_id="foyer", x=30, y=18),
]

GUARDS = [
    GuardConfig(id="g2_library", waypoints=((2, 3), (9, 3), (9, 7), (2, 7)), wait_time=0.8, chases=True),
    GuardConfig(id="g2_dining", waypoints=((17, 16), (3, 16)), ping_pong=True, wait_time=1.5,
                speed=75, chases=True),
    GuardConfig(id="g2_foyer", waypoints=((30, 6), (33, 6, 0), (33, 12, 0), (36, 12)), ping_pong=True,
                wait_time=1.5, speed=85, chases=True),
]

LOOT = [
    LootItem(id="l2_library_gem", type="gem", x=9, y=1, value=300),        # bookshelf
    LootItem(id="l2_library_cash", type="cash", x=5, y=4, value=150),      # reading table
    LootItem(id="l2_studio_watch", type="watch", x=19, y=1, value=200),    # TV stand
    LootItem(id="l2_master_gold", type="gold_bar", x=32, y=1, value=400),  # nightstand
    LootItem(id="l2_garage_cash", type="cash", x=4, y=17, value=150),      # workbench
    LootItem(id="l2_dining_gem", type="gem", x=14, y=12, value=300),       # dining table
    LootItem(id="l2_laundry_watch", type="watch", x=25, y=10, value=200),  # laundry counter
    LootItem(id="l2_foyer_cash", type="cash", x=37, y=11, value=300),      # console table
]

HIDING_SPOTS = [
    HidingSpot(id="h2_library_armchair", furniture_id="lib_armchair", x=12, y=7),
    HidingSpot(id="h2_master_bed", furniture_id="master_bed", x=37, y=2),
    HidingSpot(id="h2_garage_bench", furniture_id="garage_bench", x=2, y=13),
    HidingSpot(id="h2_foyer_coat_rack", furniture_id="foyer_coat_rack", x=29, y=12),
]

FLOOR_COLORS = {
    "library": (214, 196, 168),      # parchment
    "studio": (236, 206, 224),       # pink
    "master_bedroom": (204, 214, 240),
    "garage": (196, 200, 204),       # concrete grey
    "dining_room": (240, 220, 180),
    "laundry": (200, 234, 236),      # pale aqua
    "foyer": (236, 226, 170),
}
