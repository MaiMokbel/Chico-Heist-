"""Level 3: the Apartment. Nine rooms, five guards, a higher loot target. (Phase 11)

DATA only, like level2_layout.py. The map is 40 x 22 tiles (the same as level 1).
Three rows of three rooms. Two walls have no door on purpose (Master Suite /
Guest Room and Lounge / Bathroom), so the routes are longer.

    x: 0           13          26            39
  y=0  +-----------+-----------+-------------+
       |KITCHENETTE D GALLERY  D MASTER SUITE|
  y=7  +---D--------+---D------+-------------+
       |  STUDY     D  LOUNGE  D  GUEST ROOM |
  y=14 +---D--------+----------+------D------+
       |WINE CELLAR D BATHROOM D    LOBBY    |   (exit + start in the Lobby)
  y=21 +------------+----------+-------------+

Guards: g3_kitchen across the Kitchenette; g3_gallery Gallery -> Master Suite;
g3_lounge loops the Lounge; g3_study Study -> Wine Cellar; g3_lobby Guest Room
-> Lobby, walking past the start (but never within 6 tiles of it).
"""

from game.guard import GuardConfig
from game.mission import HidingSpot, LootItem
from game.world.tilemap import Door, Furniture, Marker, Room

NAME = "The Apartment"
REQUIRED_LOOT_VALUE = 1800          # of 2600 in total

ROOMS = [
    Room(id="kitchenette", name="Kitchenette", x=1, y=1, width=12, height=6, label_tile=(9, 5)),
    Room(id="gallery", name="Gallery", x=14, y=1, width=12, height=6, label_tile=(16, 3)),
    Room(id="master_suite", name="Master Suite", x=27, y=1, width=12, height=6, label_tile=(30, 2)),
    Room(id="study", name="Study", x=1, y=8, width=12, height=6, label_tile=(3, 12)),
    Room(id="lounge", name="Lounge", x=14, y=8, width=12, height=6, label_tile=(19, 11)),
    Room(id="guest_room", name="Guest Room", x=27, y=8, width=12, height=6, label_tile=(30, 10)),
    Room(id="wine_cellar", name="Wine Cellar", x=1, y=15, width=12, height=6, label_tile=(9, 19)),
    Room(id="bathroom", name="Bathroom", x=14, y=15, width=12, height=6, label_tile=(20, 18)),
    Room(id="lobby", name="Lobby", x=27, y=15, width=12, height=6, label_tile=(30, 16)),
]

DOORS = [
    Door(id="d3_kitchenette_gallery", rooms=("kitchenette", "gallery"), tiles=((13, 3), (13, 4))),
    Door(id="d3_gallery_master", rooms=("gallery", "master_suite"), tiles=((26, 3), (26, 4))),
    Door(id="d3_study_lounge", rooms=("study", "lounge"), tiles=((13, 10), (13, 11))),
    Door(id="d3_lounge_guest", rooms=("lounge", "guest_room"), tiles=((26, 10), (26, 11))),
    Door(id="d3_wine_bathroom", rooms=("wine_cellar", "bathroom"), tiles=((13, 17), (13, 18))),
    Door(id="d3_bathroom_lobby", rooms=("bathroom", "lobby"), tiles=((26, 17), (26, 18))),
    Door(id="d3_kitchenette_study", rooms=("kitchenette", "study"), tiles=((6, 7), (7, 7))),
    Door(id="d3_gallery_lounge", rooms=("gallery", "lounge"), tiles=((19, 7), (20, 7))),
    Door(id="d3_guest_lobby", rooms=("guest_room", "lobby"), tiles=((32, 14), (33, 14))),
    Door(id="d3_study_wine", rooms=("study", "wine_cellar"), tiles=((6, 14), (7, 14))),
]

FURNITURE = [
    # Kitchenette
    Furniture(id="k_counter", type="counter", room_id="kitchenette", x=1, y=1, width=5, height=1),
    Furniture(id="k_stove", type="stove", room_id="kitchenette", x=8, y=1, width=2, height=1),
    Furniture(id="k_fridge", type="fridge", room_id="kitchenette", x=11, y=1, width=2, height=2),
    Furniture(id="k_table", type="table", room_id="kitchenette", x=4, y=4, width=3, height=2),
    # Gallery
    Furniture(id="g_console", type="console_table", room_id="gallery", x=20, y=1, width=4, height=1),
    Furniture(id="g_bench", type="bench", room_id="gallery", x=16, y=5, width=4, height=1),
    Furniture(id="g_plant", type="plant", room_id="gallery", x=14, y=1),
    # Master suite
    Furniture(id="m_bed", type="bed", room_id="master_suite", x=33, y=1, width=4, height=3),
    Furniture(id="m_nightstand", type="nightstand", room_id="master_suite", x=32, y=1),
    Furniture(id="m_wardrobe", type="wardrobe", room_id="master_suite", x=38, y=4, width=1, height=3),
    Furniture(id="m_dresser", type="dresser", room_id="master_suite", x=27, y=5, width=3, height=1),
    # Study
    Furniture(id="s_bookshelf", type="bookshelf", room_id="study", x=1, y=8, width=1, height=4),
    Furniture(id="s_desk", type="desk", room_id="study", x=4, y=9, width=4, height=2),
    Furniture(id="s_safe", type="safe", room_id="study", x=11, y=12, width=2, height=2),
    # Lounge
    Furniture(id="l_rug", type="rug", room_id="lounge", x=16, y=9, width=8, height=3, solid=False),
    Furniture(id="l_coffee", type="coffee_table", room_id="lounge", x=18, y=10, width=3, height=1),
    Furniture(id="l_sofa", type="sofa", room_id="lounge", x=16, y=12, width=6, height=2),
    Furniture(id="l_armchair", type="armchair", room_id="lounge", x=23, y=8, width=2, height=2),
    # Guest room
    Furniture(id="gr_bed", type="bed", room_id="guest_room", x=34, y=8, width=4, height=3),
    Furniture(id="gr_nightstand", type="nightstand", room_id="guest_room", x=38, y=8),
    Furniture(id="gr_dresser", type="dresser", room_id="guest_room", x=28, y=13, width=2, height=1),
    Furniture(id="gr_plant", type="plant", room_id="guest_room", x=38, y=13),
    # Wine cellar (the racks are drawn as bookshelves)
    Furniture(id="w_rack_01", type="bookshelf", room_id="wine_cellar", x=1, y=15, width=5, height=1),
    Furniture(id="w_rack_02", type="bookshelf", room_id="wine_cellar", x=8, y=15, width=5, height=1),
    Furniture(id="w_table", type="table", room_id="wine_cellar", x=4, y=18, width=3, height=2),
    Furniture(id="w_bin", type="bin", room_id="wine_cellar", x=12, y=20),
    # Bathroom
    Furniture(id="b_sink", type="sink", room_id="bathroom", x=14, y=15, width=2, height=1),
    Furniture(id="b_counter", type="counter", room_id="bathroom", x=17, y=15, width=3, height=1),
    Furniture(id="b_cabinet", type="shoe_cabinet", room_id="bathroom", x=14, y=20, width=3, height=1),
    Furniture(id="b_bin", type="bin", room_id="bathroom", x=25, y=20),
    # Lobby
    Furniture(id="lb_coat_rack", type="coat_rack", room_id="lobby", x=27, y=15),
    Furniture(id="lb_console", type="console_table", room_id="lobby", x=35, y=15, width=3, height=1),
    Furniture(id="lb_bench", type="bench", room_id="lobby", x=29, y=20, width=4, height=1),
    Furniture(id="lb_plant", type="plant", room_id="lobby", x=38, y=15),
]

MARKERS = [
    Marker(id="exit", type="exit", room_id="lobby", x=35, y=18, width=3, height=2),
    Marker(id="player_start", type="player_start", room_id="lobby", x=27, y=19),
]

GUARDS = [
    GuardConfig(id="g3_kitchen", waypoints=((2, 3), (11, 3)), ping_pong=True, wait_time=1.0, chases=True),
    GuardConfig(id="g3_gallery", waypoints=((15, 3), (31, 3)), ping_pong=True, wait_time=1.2,
                speed=85, chases=True),
    GuardConfig(id="g3_lounge", waypoints=((15, 9), (22, 9), (22, 11), (15, 11)), wait_time=0.6,
                chases=True),
    # (8, 12) -> (7, 12) -> (7, 19): one tile west, then straight down through the Study/Wine door.
    GuardConfig(id="g3_study", waypoints=((8, 12), (7, 12, 0), (7, 19)), ping_pong=True, wait_time=1.2,
                speed=75, chases=True),
    GuardConfig(id="g3_lobby", waypoints=((36, 12), (33, 12, 0), (33, 19)), ping_pong=True,
                wait_time=1.5, speed=90, chases=True),
]

LOOT = [
    LootItem(id="l3_kitchen_cash", type="cash", x=3, y=1, value=150),        # counter
    LootItem(id="l3_gallery_gem", type="gem", x=21, y=1, value=350),         # console table
    LootItem(id="l3_master_gold", type="gold_bar", x=32, y=1, value=400),    # nightstand
    LootItem(id="l3_master_watch", type="watch", x=28, y=5, value=200),      # dresser
    LootItem(id="l3_study_gold", type="gold_bar", x=11, y=12, value=400),    # safe
    LootItem(id="l3_study_cash", type="cash", x=5, y=9, value=150),          # desk
    LootItem(id="l3_lounge_watch", type="watch", x=19, y=10, value=200),     # coffee table
    LootItem(id="l3_guest_gem", type="gem", x=38, y=8, value=300),           # nightstand
    LootItem(id="l3_wine_gem", type="gem", x=5, y=18, value=250),            # tasting table
    LootItem(id="l3_bathroom_cash", type="cash", x=18, y=15, value=200),     # counter
]

HIDING_SPOTS = [
    HidingSpot(id="h3_study_bookshelf", furniture_id="s_bookshelf", x=2, y=11),
    HidingSpot(id="h3_master_bed", furniture_id="m_bed", x=37, y=1),
    HidingSpot(id="h3_lounge_armchair", furniture_id="l_armchair", x=25, y=8),
    HidingSpot(id="h3_wine_rack", furniture_id="w_rack_02", x=12, y=16),
    HidingSpot(id="h3_lobby_coat_rack", furniture_id="lb_coat_rack", x=28, y=15),
]

FLOOR_COLORS = {
    "kitchenette": (196, 232, 210),
    "gallery": (232, 232, 222),      # gallery white
    "master_suite": (214, 204, 240),
    "study": (186, 210, 232),
    "lounge": (244, 210, 176),
    "guest_room": (226, 214, 240),
    "wine_cellar": (204, 180, 176),  # dusky rose
    "bathroom": (198, 230, 244),
    "lobby": (240, 226, 168),
}
