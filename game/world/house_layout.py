"""The actual house: five rooms, their doors, furniture and key locations.

All coordinates are integer tiles (x, y), (0, 0) being the top-left tile.
The map is 40 x 22 tiles = 1280 x 704 pixels at 32 px per tile, so it fits the
1280 x 720 window with a small 8 px margin above and below.

Floor plan (each character is roughly one tile; # = wall, gaps are doors):

    x: 0            13            26            39
  y=0  +-------------+-------------+-------------+
       |   KITCHEN   | LIVING ROOM |   BEDROOM   |
       |             D             D             |
  y=12 +-----D-------+-------------+------D------+
       |       OFFICE        D      HALLWAY      |
       |                     |      / ENTRANCE   |
  y=21 +---------------------+-------------------+
                             x=19

Door network (a ring of five rooms):

    Living Room - Kitchen - Office - Hallway - Bedroom - Living Room

Walls are NOT listed anywhere. Every tile that is not room floor or a door is
a wall, which is why each wall is exactly one tile thick. Room rectangles
below are the FLOOR areas, leaving a one-tile wall around each room.
"""

from game import settings
from game.world.tilemap import Door, Furniture, Marker, Room, TileMap

MAP_WIDTH = 40
MAP_HEIGHT = 22

ROOMS = [
    Room(id="kitchen", name="Kitchen",
         x=1, y=1, width=12, height=11, label_tile=(7, 4)),
    Room(id="living_room", name="Living Room",
         x=14, y=1, width=12, height=11, label_tile=(20, 3)),
    Room(id="bedroom", name="Bedroom",
         x=27, y=1, width=12, height=11, label_tile=(31, 3)),
    Room(id="office", name="Office",
         x=1, y=13, width=18, height=8, label_tile=(5, 15)),
    Room(id="hallway", name="Hallway / Entrance",
         x=20, y=13, width=19, height=8, label_tile=(28, 15)),
]

# Each door is two tiles wide and replaces two wall tiles. The tiles on both
# sides of the opening are floor tiles of the two rooms the door connects.
DOORS = [
    Door(id="door_living_kitchen", rooms=("living_room", "kitchen"),
         tiles=((13, 5), (13, 6))),
    Door(id="door_living_bedroom", rooms=("living_room", "bedroom"),
         tiles=((26, 5), (26, 6))),
    Door(id="door_kitchen_office", rooms=("kitchen", "office"),
         tiles=((6, 12), (7, 12))),
    Door(id="door_bedroom_hallway", rooms=("bedroom", "hallway"),
         tiles=((32, 12), (33, 12))),
    Door(id="door_office_hallway", rooms=("office", "hallway"),
         tiles=((19, 16), (19, 17))),
]

# Furniture: x, y is the top-left tile, width/height are measured in tiles.
# `solid=False` marks things you can walk over (rugs).
FURNITURE = [
    # --- Kitchen: counters along the top wall, a table in the middle ---
    Furniture(id="kitchen_counter", type="counter", room_id="kitchen",
              x=1, y=1, width=4, height=2),
    Furniture(id="kitchen_sink", type="sink", room_id="kitchen",
              x=5, y=1, width=2, height=2),
    Furniture(id="kitchen_counter_02", type="counter", room_id="kitchen",
              x=7, y=1, width=2, height=2),
    Furniture(id="kitchen_stove", type="stove", room_id="kitchen",
              x=9, y=1, width=2, height=2),
    Furniture(id="kitchen_fridge", type="fridge", room_id="kitchen",
              x=11, y=1, width=2, height=2),
    Furniture(id="kitchen_table", type="table", room_id="kitchen",
              x=4, y=6, width=5, height=3),
    Furniture(id="kitchen_chair_01", type="chair", room_id="kitchen",
              x=3, y=7),
    Furniture(id="kitchen_chair_02", type="chair", room_id="kitchen",
              x=9, y=7),
    Furniture(id="kitchen_bin", type="bin", room_id="kitchen",
              x=1, y=10),

    # --- Living room: TV wall on top, sofa at the bottom, rug in between ---
    Furniture(id="living_rug", type="rug", room_id="living_room",
              x=16, y=4, width=8, height=5, solid=False),
    Furniture(id="living_bookshelf", type="bookshelf", room_id="living_room",
              x=14, y=1, width=3, height=1),
    Furniture(id="living_tv_stand", type="tv_stand", room_id="living_room",
              x=18, y=1, width=5, height=1),
    Furniture(id="living_plant", type="plant", room_id="living_room",
              x=25, y=1),
    Furniture(id="living_coffee_table", type="coffee_table", room_id="living_room",
              x=18, y=5, width=4, height=2),
    Furniture(id="living_sofa", type="sofa", room_id="living_room",
              x=17, y=10, width=6, height=2),
    Furniture(id="living_armchair_01", type="armchair", room_id="living_room",
              x=14, y=8, width=2, height=2),
    Furniture(id="living_armchair_02", type="armchair", room_id="living_room",
              x=24, y=8, width=2, height=2),

    # --- Bedroom: bed against the top wall, wardrobe by the west wall ---
    Furniture(id="bedroom_rug", type="rug", room_id="bedroom",
              x=30, y=6, width=6, height=4, solid=False),
    Furniture(id="bedroom_wardrobe", type="wardrobe", room_id="bedroom",
              x=27, y=1, width=2, height=4),
    Furniture(id="bed_01", type="bed", room_id="bedroom",
              x=34, y=1, width=4, height=5),
    Furniture(id="bedroom_nightstand_01", type="nightstand", room_id="bedroom",
              x=33, y=1),
    Furniture(id="bedroom_nightstand_02", type="nightstand", room_id="bedroom",
              x=38, y=1),
    Furniture(id="bedroom_dresser", type="dresser", room_id="bedroom",
              x=38, y=7, width=1, height=3),
    Furniture(id="bedroom_plant", type="plant", room_id="bedroom",
              x=27, y=10),

    # --- Office: bookshelves on the top wall, desk, meeting table, safe ---
    Furniture(id="office_bookshelf_01", type="bookshelf", room_id="office",
              x=1, y=13, width=4, height=1),
    Furniture(id="office_bookshelf_02", type="bookshelf", room_id="office",
              x=9, y=13, width=4, height=1),
    Furniture(id="office_filing_cabinet", type="filing_cabinet", room_id="office",
              x=15, y=13, width=2, height=1),
    Furniture(id="office_desk", type="desk", room_id="office",
              x=10, y=15, width=5, height=2),
    Furniture(id="office_chair", type="chair", room_id="office",
              x=12, y=17),
    Furniture(id="office_table", type="table", room_id="office",
              x=3, y=17, width=4, height=3),
    Furniture(id="office_safe", type="safe", room_id="office",
              x=1, y=19, width=2, height=2),
    Furniture(id="office_plant", type="plant", room_id="office",
              x=17, y=19),

    # --- Hallway: long runner rug, storage along the top wall, a bench ---
    Furniture(id="hallway_rug", type="rug", room_id="hallway",
              x=22, y=16, width=14, height=2, solid=False),
    Furniture(id="hallway_coat_rack", type="coat_rack", room_id="hallway",
              x=21, y=13),
    Furniture(id="hallway_shoe_cabinet", type="shoe_cabinet", room_id="hallway",
              x=24, y=13, width=3, height=1),
    Furniture(id="hallway_console_table", type="console_table", room_id="hallway",
              x=28, y=13, width=3, height=1),
    Furniture(id="hallway_plant", type="plant", room_id="hallway",
              x=38, y=13),
    Furniture(id="hallway_bench", type="bench", room_id="hallway",
              x=22, y=20, width=4, height=1),
]

# Named locations for FUTURE phases. Only the exit is drawn in Phase 2;
# nothing uses the player start yet.
MARKERS = [
    Marker(id="exit", type="exit", room_id="hallway",
           x=35, y=19, width=3, height=2),
    Marker(id="player_start", type="player_start", room_id="hallway",
           x=33, y=18),
]


def build_house():
    """Create the TileMap for the five-room house."""
    return TileMap(
        width=MAP_WIDTH,
        height=MAP_HEIGHT,
        tile_size=settings.TILE_SIZE,
        rooms=ROOMS,
        doors=DOORS,
        furniture=FURNITURE,
        markers=MARKERS,
    )
