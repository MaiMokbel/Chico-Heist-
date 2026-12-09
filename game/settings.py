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
GUARD_VISION_RANGE = 5 * TILE_SIZE       # was 7 * TILE_SIZE
GUARD_VISION_ANGLE = 60                  # was 70
VISION_RAY_COUNT = 48                    # rays used to draw/clip one cone
ALERT_HOLD_TIME = 1.0                    # seconds a guard stays "spotted" after losing sight
# Catching (Phase 7): a guard catches the thief when it SEES the thief right now and the two
# collision boxes (PLAYER_SIZE and GUARD_SIZE) touch. CATCH_REACH adds pixels to that gap;
# 0 means the boxes must really touch or overlap. Being spotted alone never ends the game.
CATCH_REACH = 0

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

# --- Click-to-walk (Phase 6) -------------------------------------------------
AUTOWALK_ARRIVAL_DISTANCE = 4   # px: close enough to a route point to move on to the next one
AUTOWALK_STUCK_TIME = 0.6       # seconds without progress before the walk gives up
AUTOWALK_INVALID_TIME = 0.8     # seconds the red "can't go there" marker stays visible
ROUTE_DOT_SPACING = 14          # px between the dots of the drawn route

COLOR_ROUTE = (70, 150, 255)             # route dots
COLOR_ROUTE_DEST = (60, 214, 140)        # destination ring
COLOR_ROUTE_INVALID = (236, 70, 70)      # marker for a click on a spot you can't reach


# --- Chico, the AI companion (Phase 7) ----------------------------------------
# The API KEY is never stored here: it comes from the GEMINI_API_KEY environment
# variable or a git-ignored .env file (see .env.example and game/gemini_client.py).
CHICO_DEFAULT_MODEL = "gemini-2.5-flash"  # used when GEMINI_MODEL is not set
CHICO_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
CHICO_TIMEOUT = 12.0          # seconds before a Gemini request is given up
CHICO_COOLDOWN = 2.0          # seconds between two requests (protects the free-tier limits)
CHICO_MAX_REPLY_AGE = 15.0    # seconds: an older reply is stale and its action is not carried out
CHICO_MAX_DRIFT_TILES = 3     # tiles the thief may move between asking and Chico acting
CHICO_NEAREST_HIDING = 3      # how many nearby hiding spots Chico is told about
CHICO_MAX_INPUT_CHARS = 120   # longest message the player can type
CHICO_MAX_SAY_CHARS = 300     # longer replies from Chico are cut short
CHICO_LOG_SIZE = 40           # chat messages kept in memory

# --- Generated Level (a level designed by Gemini) ----------------------------------
LEVEL_GEN_TIMEOUT = 45.0      # seconds per Gemini request (a whole level is a long answer)
LEVEL_GEN_ATTEMPTS = 3        # tries in total: the first design plus up to 2 fixes
LEVEL_GEN_TEMPERATURE = 1.0   # more variety than Chico's 0.7
MENU_MESSAGE_TIME = 6.0       # seconds a "Couldn't generate a level ..." note stays on the main menu

CHAT_PANEL_WIDTH = 470        # px, the chat panel in the bottom-right corner
CHAT_VISIBLE_LINES = 9        # wrapped text lines shown at once
CHAT_FONT_SIZE = 20
CHAT_WRAP_CHARS = 48          # roughly how many characters fit on one panel line

COLOR_CHICO = (255, 176, 72)             # Chico's name and his lines (warm orange)
COLOR_CHAT_PLAYER = (150, 200, 255)      # the thief's own lines
COLOR_CHAT_SYSTEM = (190, 186, 206)      # "Chico is offline" and similar notes
COLOR_CHAT_INPUT = (44, 38, 62, 235)     # the text box
COLOR_PAUSE_DIM = (8, 6, 16, 110)        # darkens the game while paused for advice

# --- Chico's autopilot: ongoing objectives (Phase 7) ---------------------------------
AUTOPILOT_DANGER_TILES = 3.5      # a guard this close, roughly facing the thief with a clear view, is a threat
AUTOPILOT_CLOSE_TILES = 2.0       # a guard this close with a clear view is a threat whichever way it faces
AUTOPILOT_DANGER_MARGIN = 25      # degrees added to each side of a guard's cone when judging "about to see"
AUTOPILOT_SAFE_TIME = 1.5         # seconds without any threat before Chico leaves cover and resumes
AUTOPILOT_MAX_HIDE_TIME = 20.0    # never wait in hiding longer than this; then carry on
AUTOPILOT_LIE_LOW_TIME = 2.5      # seconds out of sight (not hidden) before trying another escape
AUTOPILOT_REFUGE_MAX_COST = 16    # walking cost (tiles) a hiding spot may be away to count as a refuge
AUTOPILOT_REFUGE_FAR_COST = 32    # Phase 10: a spot out of the guards' view may be this far if no near one is
AUTOPILOT_FLEE_RADIUS = 6         # tiles around the thief searched for an unseen spot to slip into
AUTOPILOT_MAX_EVADES = 6          # evasions in a row with no progress before Chico gives up the objective
AUTOPILOT_MAX_FAILURES = 6        # failed steps in a row (blocked, stuck, refused) before giving up
AUTOPILOT_CANDIDATES = 4          # closest candidates per kind that get a real A* route when planning

# --- Voice control for Chico (Phase 8) -------------------------------------------------
# Say "Chico, <command>". Vosk spots a possible "Chico", Whisper writes down the whole
# phrase, and game/voice_wake.py decides whether it really was Chico. All of it runs on a
# background thread. Set VOICE_ENABLED = False (or the environment variable
# CHICO_VOICE=off) to turn voice off; typed chat and the keyboard always keep working.
VOICE_ENABLED = True
VOICE_VOSK_MODEL = "models/vosk-model-small-en-us-0.15"   # relative to the project folder
VOICE_WHISPER_MODEL = "base.en"
VOICE_WHISPER_DIR = "models/whisper"
VOICE_SAMPLE_RATE = 16000          # Hz, mono 16-bit: what both Vosk and Whisper expect
VOICE_BLOCK_SECONDS = 0.1          # microphone audio arrives in blocks this long
VOICE_QUEUE_BLOCKS = 50            # at most 5 s of audio may wait; older blocks are dropped
VOICE_PREROLL_SECONDS = 0.4        # audio kept from just before an utterance starts
VOICE_MAX_UTTERANCE_SECONDS = 8.0  # an utterance is cut off after this long
VOICE_COMMAND_TIMEOUT = 5.0        # after a lone "Chico", how long to wait for the command
# Words Whisper may be steered toward. "Chico" is deliberately NOT here: putting it in the
# hint made Whisper hear "Chico" in near misses like "Tico" and "cheek, oh" (Stage 0 tests).
# Phase 11: lists the room names of all three levels. Tested on all the player's recordings
# before adopting it: 31/34 wake phrases (was 30/34), 2/24 false alarms (unchanged), 0 in free talk.
VOICE_WHISPER_HINT = ("heist, explore, escape, advice, stop, resume, hiding spot, loot, kitchen, "
                      "living room, bedroom, office, hallway, entrance, library, studio, master bedroom, "
                      "garage, dining room, laundry, foyer, kitchenette, gallery, master suite, study, "
                      "lounge, guest room, wine cellar, bathroom, lobby.")
# The "she could ..." safeguard: Whisper often writes "Chico" as "she could"/"she cool", so
# such a match only counts when the rest of the phrase contains one of these game words.
VOICE_GAME_WORDS = (
    "hide", "hiding", "explore", "escape", "exit", "stop", "resume", "continue", "advice",
    "heist", "loot", "collect", "gold", "cash", "gem", "watch", "money", "dollars", "guard",
    "guards",
    # How Whisper wrote "advice" and "loot" in the player's recordings (candidate (b)):
    "advise", "lot",
    # Room names are NOT listed here: voice_wake.GAME_WORDS adds every level's room names
    # from the level data (Phase 11).
)
# When does a phrase end? A simple loudness check (Vosk's own end-of-utterance signal
# cut phrases off right after "Chico" in the Stage 1 tests on the player's recordings).
VOICE_END_SILENCE = 0.8            # seconds of quiet after speech that end a phrase
VOICE_SPEECH_FACTOR = 3.0          # louder than 3x the room's background noise = speech
VOICE_MIN_SPEECH_RMS = 150         # ... and never quieter than this (16-bit sample units)

# --- Step plans: commands carried out literally (Phase 8) -------------------------------
# "Chico, go to the living room and collect the loot there" becomes a short list of steps
# (go_to, collect_loot, hide, leave_hiding, go_to_exit, escape, wait). Chico does exactly
# those steps and then stops. See chico_actions.parse_plan and chico_autopilot.
PLAN_MAX_STEPS = 6                 # longer plans are cut off (and the rest reported as skipped)
PLAN_MAX_WAIT_SECONDS = 30         # the longest single wait() step
PLAN_MAX_COUNT = 20                # the most items one collect_loot step may ask for

# --- Guard chase (Phase 9) ----------------------------------------------------------------
# A guard that SEES the thief chases them: PATROL -> CHASE -> SEARCH -> RETURN -> PATROL.
# Only guards whose GuardConfig has chases=True do this (the three house guards).
GUARD_CHASE_SPEED = 100            # px/s while chasing: above patrol (70-90), below the thief (128); was 112
GUARD_RETURN_SPEED = 80            # px/s while walking back to the patrol route
GUARD_REPATH_TIME = 0.4            # seconds between fresh A* paths toward the thief
GUARD_LOST_SIGHT_TIME = 2.0        # seconds without seeing the thief before it starts searching; was 3.0
GUARD_SEARCH_TIME = 3.0            # seconds spent looking around at the last-seen spot
GUARD_SEARCH_SWEEP = 60            # degrees it turns to each side while looking around
GUARD_WAYPOINT_REACH = 4           # px: close enough to a path point to head for the next one
GUARD_STUCK_TIME = 0.8             # seconds without getting closer before it re-paths
GUARD_MAX_REPATHS = 2              # re-paths in a row that may fail before it gives up the move

# --- Pause, hide and resume (Phase 10) ----------------------------------------------------
# During a plan or objective, a threat PAUSES the current step: Chico hides (or steps out of
# sight), waits until it is safe, then resumes that same step. See chico_autopilot.py.
AUTOPILOT_ALERT_TILES = 9          # a chasing or searching guard this close (tiles) is a threat
AUTOPILOT_CLEAR_TIME = 2.5         # seconds of "safe" in a row before Chico comes out and resumes
PAUSE_MAX_WAIT = 30.0              # the longest one pause may last before Chico gives up
PAUSE_MAX_INTERRUPTIONS = 5        # pauses in one plan/objective before Chico gives up

# --- Start menu and difficulty (Phase 12) -------------------------------------------------
# Difficulty multiplies three guard numbers when the guards are built (see difficulty.py).
# Normal is 1.0 everywhere, so it is exactly the numbers above. Hard vision stays at 1.1:
# at 1.15 a level 3 guard spots a thief standing at the start after 4.1 s (unfair start).
DIFFICULTIES = ("easy", "normal", "hard")
DEFAULT_DIFFICULTY = "normal"
DIFFICULTY_MULTIPLIERS = {
    #          vision range, chase speed, lost-sight time
    "easy":   {"vision_range": 0.85, "chase_speed": 0.85, "lost_sight_time": 0.75},
    "normal": {"vision_range": 1.0, "chase_speed": 1.0, "lost_sight_time": 1.0},
    "hard":   {"vision_range": 1.1, "chase_speed": 1.12, "lost_sight_time": 1.5},  # 112 px/s < thief 128
}
COLOR_MENU_BUTTON = (64, 54, 92, 235)        # a menu button
COLOR_MENU_SELECTED = (246, 204, 84, 245)    # the selected / hovered button (HUD gold)
COLOR_MENU_SELECTED_TEXT = (40, 30, 50)

# --- Sound effects (Phase 13) -------------------------------------------------------------
# Every sound is made in code (numpy) at startup; no audio files. See sound.py.
SOUND_VOLUME = 0.25                # loudest sample of any sound, as a part of full scale (0-1)
SOUND_SAMPLE_RATE = 22050          # Hz, used only if the mixer is not open yet
SOUND_SPOT_COOLDOWN = 2.0          # seconds: at most one "spotted" sting this often

# --- Darkness mode (optional, Settings; visual only: guards see exactly as before) ---------
# The world is darkened by a light mask in the framebuffer's alpha channel (renderer.py).
DARKNESS_ALPHA = 0.88                    # how dark unlit places are (0 = normal, 1 = black)
THIEF_LIGHT_RADIUS = 2.5 * TILE_SIZE     # glow around the thief, so they always see themselves
GUARD_GLOW_RADIUS = 1.2 * TILE_SIZE      # small glow around each guard (on top of the flashlight)
LAMP_LIGHT_RADIUS = 3 * TILE_SIZE        # warm glow of a lamp
LAMP_FURNITURE_TYPES = ("desk", "tv_stand", "stove")   # a lamp stands on each of these
LIGHT_RAY_COUNT = 48                     # rays for the thief's glow and each lamp (more = rounder)
GUARD_GLOW_RAY_COUNT = 24                # rays for a guard's small glow
COLOR_LAMP = (255, 190, 110)             # warm tint added in a lamp's glow ...
LAMP_TINT_ALPHA = 46                     # ... this strong at the lamp (0-255), fading to 0
DARK_GLINT_ALPHA = 120                   # exit and loot outlines drawn over the dark (0-255)

# --- Follow camera (optional, Settings: "Camera: Full map / Follow") ----------------------
CAMERA_DEFAULT_ZOOM = 1.8         # how close Follow starts (1.0 = the whole map, as Full map)
CAMERA_MIN_ZOOM = 1.0
CAMERA_MAX_ZOOM = 2.5
CAMERA_ZOOM_STEP = 0.1            # per mouse-wheel notch or +/- key press
CAMERA_FOLLOW_SPEED = 6.0         # how fast the view glides after the thief (higher = snappier)
CAMERA_SHAKE_MAX_PIXELS = 24      # screen pixels of shake at full trauma
CAMERA_SHAKE_DECAY = 1.2          # trauma lost per second (slower fade = longer shake)
CAMERA_TRAUMA_SPOTTED = 0.7       # a clear shake when a guard starts to see the thief ...
CAMERA_TRAUMA_CAUGHT = 1.0        # ... and a strong one when the thief is caught      # ... and a big one when the thief is caught

# --- Minimap (top-right, only with "Camera: Follow"; M shows/hides it) --------------------
MINIMAP_WIDTH = 260                     # px; the height follows the map's shape (143 px for 40x22)
MINIMAP_MARGIN = 16                     # px from the right edge (the HUD panels use 16 too)
MINIMAP_TOP = 74                        # px from the top: below the "HIDING" panel and the message banner
MINIMAP_PADDING = 6                     # px of dark panel around the map picture
MINIMAP_DOT_RADIUS = 3                  # px (on screen) of a loot dot
MINIMAP_ACTOR_RADIUS = 4                # px of a guard or thief dot
COLOR_MINIMAP_GUARD = (232, 92, 84)     # a guard on the minimap (COLOR_ALERT, bigger, when spotting)
COLOR_MINIMAP_THIEF = (120, 232, 255)   # the thief: bright, with a dark outline
COLOR_MINIMAP_OUTLINE = (20, 18, 30)    # the outline around the thief dot
COLOR_MINIMAP_VIEW = (255, 255, 255, 230)   # the rectangle the main camera sees
