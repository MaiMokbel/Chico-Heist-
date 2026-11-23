"""Shared constants for Sneaky Heist.

Change values here instead of hunting for "magic numbers" in the code.
Colors are (red, green, blue) or (red, green, blue, alpha) tuples with values
from 0 to 255. Alpha 255 is solid; smaller values are see-through.
"""

# --- Window -----------------------------------------------------------------
WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 720
WINDOW_TITLE = "Sneaky Heist"

# --- Timing -----------------------------------------------------------------
FPS = 60  # target frames per second

# Longest time step (in seconds) we ever hand to update(). If the window is
# dragged or the computer stalls, one frame could be very long; capping it
# stops future movement code from "teleporting" after such a stall.
MAX_DELTA_TIME = 0.1

# --- Tiles ------------------------------------------------------------------
TILE_SIZE = 32  # width and height of one grid tile, in pixels

# --- Colors: general --------------------------------------------------------
COLOR_BACKGROUND = (28, 30, 38)  # outside the house (the thin margin around it)
COLOR_SHADOW = (20, 16, 30, 70)  # soft shadow under furniture and along walls

# --- Colors: walls and doors ------------------------------------------------
COLOR_WALL = (72, 60, 84)
COLOR_WALL_EDGE = (134, 118, 148)    # light rim where a wall meets a floor
COLOR_DOOR_FLOOR = (200, 150, 98)    # the wooden threshold inside a door gap
COLOR_DOOR_FRAME = (146, 94, 52)     # the door posts at both ends of a gap

# --- Colors: floors ---------------------------------------------------------
# One color per room, keyed by the room's ID from house_layout.py.
ROOM_FLOOR_COLORS = {
    "kitchen": (190, 228, 214),      # mint
    "living_room": (246, 214, 170),  # warm sand
    "bedroom": (210, 200, 240),      # lavender
    "office": (176, 208, 240),       # sky blue
    "hallway": (240, 228, 160),      # butter yellow
}
FLOOR_PATTERN_STEP = 8  # every other floor tile is this much lighter

# --- Colors: furniture ------------------------------------------------------
# One color per furniture `type` from house_layout.py.
FURNITURE_COLORS = {
    "counter": (236, 232, 224),
    "sink": (236, 232, 224),
    "stove": (96, 100, 112),
    "fridge": (222, 238, 246),
    "table": (196, 146, 96),
    "coffee_table": (178, 124, 82),
    "chair": (170, 112, 74),
    "bin": (130, 140, 150),
    "rug": (224, 118, 108),
    "bookshelf": (150, 104, 70),
    "tv_stand": (70, 72, 84),
    "plant": (92, 176, 98),
    "sofa": (96, 148, 204),
    "armchair": (232, 150, 90),
    "wardrobe": (162, 112, 78),
    "bed": (244, 240, 232),
    "nightstand": (178, 124, 82),
    "dresser": (178, 124, 82),
    "filing_cabinet": (150, 158, 170),
    "desk": (186, 134, 90),
    "safe": (120, 126, 138),
    "coat_rack": (140, 98, 66),
    "shoe_cabinet": (168, 118, 80),
    "console_table": (186, 134, 90),
    "bench": (170, 112, 74),
}
COLOR_WOOD_DARK = (122, 84, 58)
COLOR_BLANKET = (104, 146, 214)
COLOR_BOOKS = [
    (214, 96, 96), (96, 150, 214), (236, 190, 84), (110, 184, 126),
    (170, 116, 200), (240, 150, 90),
]

# --- Colors: markers and labels ---------------------------------------------
COLOR_EXIT = (104, 196, 124)             # the mission exit mat
COLOR_LABEL_BACKGROUND = (26, 22, 36, 190)
LABEL_FONT_SIZE = 24                     # pixel height of room-name text

# --- Player -----------------------------------------------------------------
PLAYER_SIZE = 20    # width and height of the collision box, in pixels (< TILE_SIZE)
PLAYER_SPEED = 128  # pixels per second (4 tiles per second)

COLOR_PLAYER_BODY = (44, 46, 66)        # dark outfit, stands out on pastel floors
COLOR_PLAYER_HEAD = (28, 28, 38)        # black beanie
COLOR_PLAYER_FACE = (246, 206, 170)     # the bit of face showing under the beanie
COLOR_PLAYER_ACCENT = (232, 96, 80)     # red scarf stripe

# --- Guards -----------------------------------------------------------------
# These are DEFAULTS. Each guard in game/world/guard_layout.py can override them.
GUARD_SIZE = 22                          # collision box, pixels (a bit bigger than the thief)
GUARD_SPEED = 80                         # pixels per second (2.5 tiles per second)
GUARD_TURN_SPEED = 4.0                   # radians per second (about 230 degrees)
GUARD_WAIT_TIME = 1.0                    # seconds to pause at a waypoint
GUARD_VISION_RANGE = 7 * TILE_SIZE       # how far the flashlight reaches, pixels
GUARD_VISION_ANGLE = 70                  # full width of the flashlight cone, DEGREES
VISION_RAY_COUNT = 48                    # rays used to draw/clip one cone
ALERT_HOLD_TIME = 1.0                    # seconds a guard stays "spotted" after losing sight

COLOR_GUARD_UNIFORM = (58, 84, 150)      # navy uniform
COLOR_GUARD_UNIFORM_DARK = (34, 52, 104)
COLOR_GUARD_CAP = (40, 60, 120)
COLOR_GUARD_CAP_ALERT = (214, 52, 52)    # the cap turns red when the thief is spotted
COLOR_GUARD_SKIN = (240, 200, 160)
COLOR_GUARD_GOLD = (240, 196, 64)        # badge and shoulder studs
COLOR_FLASHLIGHT = (96, 100, 112)
COLOR_FLASHLIGHT_LENS = (255, 244, 170)

COLOR_VISION = (255, 236, 140)           # flashlight beam while patrolling
COLOR_VISION_ALERT = (255, 70, 60)       # beam turns red when it has spotted the thief
VISION_ALPHA_NEAR = 120                  # beam opacity next to the guard (0-255) ...
VISION_ALPHA_FAR = 28                    # ... fading to this at full range

COLOR_ALERT = (226, 48, 48)              # the "!" bubble and the ring around the thief


# --- Loot, hiding, interaction and the HUD -----------------------------------
INTERACT_RANGE = 48     # how close (center to center, px) the thief must be to collect loot
HIDE_RANGE = 48         # how close the thief must be to a hiding spot to use it
EXIT_RANGE = 40         # how close the thief must be to the exit mat to use it
MESSAGE_TIME = 2.5      # seconds a HUD message stays on screen
EFFECT_DURATIONS = {    # seconds each visual effect lasts
    "collect": 1.0,
    "hide": 0.6,
    "unhide": 0.6,
    "denied": 0.7,
}

COLOR_CASH = (96, 176, 108)
COLOR_CASH_BAND = (222, 242, 204)
COLOR_GEM = (110, 206, 240)
COLOR_GOLD = (240, 198, 64)
COLOR_WATCH = (214, 218, 228)
COLOR_LOOT_GLOW = (255, 236, 140)

COLOR_HUD_PANEL = (20, 18, 30, 205)      # dark pills behind HUD text
COLOR_HUD_TEXT = (255, 255, 255)
COLOR_HUD_GOLD = (246, 204, 84)
COLOR_HUD_GOOD = (118, 214, 138)
COLOR_HUD_BAD = (244, 98, 88)
COLOR_HUD_BAR_BACK = (52, 46, 66)
COLOR_HIDDEN = (104, 158, 236)           # the "hidden" ring and status
COLOR_HINT = (255, 255, 255)             # pulsing ring on a usable hiding spot
COLOR_OVERLAY_DIM = (8, 6, 16, 170)      # darkens the screen behind the mission-complete panel