"""The start menu and the settings screen (Phase 12). Pure logic, no drawing.

A Menu is a column of buttons with one selected. Game moves the selection
(Up/Down, W/S, mouse hover) and asks which button was chosen (Enter, click).
The renderer draws the buttons at exactly the rectangles button_rects() gives,
so a mouse click and the picture always agree.

    menu = Menu(MAIN_ITEMS)
    menu.move(1)                     # down: "settings" is selected
    menu.item_at((640, 400), 1280)   # the item under the mouse, or None

Settings only last until the game is closed (nothing is saved to a file).
"""

from dataclasses import dataclass

from game import settings
from game.difficulty import next_difficulty
from game.levels import LEVEL_COUNT, get_level

ITEM_START = "start"
ITEM_LEVELS = "levels"
ITEM_GENERATED = "generated"         # a level designed by Gemini
ITEM_SETTINGS = "settings"
ITEM_QUIT = "quit"
ITEM_DIFFICULTY = "difficulty"
ITEM_VOICE = "voice"
ITEM_SOUND = "sound"                 # Phase 13
ITEM_DARKNESS = "darkness"           # darkness mode (visual only)
ITEM_CAMERA = "camera"               # Full map or Follow camera
ITEM_BACK = "back"

MAIN_ITEMS = (ITEM_START, ITEM_LEVELS, ITEM_GENERATED, ITEM_SETTINGS, ITEM_QUIT)
SETTINGS_ITEMS = (ITEM_DIFFICULTY, ITEM_VOICE, ITEM_SOUND, ITEM_DARKNESS, ITEM_CAMERA, ITEM_BACK)
LEVEL_PREFIX = "level_"
LEVEL_ITEMS = tuple(f"{LEVEL_PREFIX}{n}" for n in range(1, LEVEL_COUNT + 1)) + (ITEM_BACK,)

BUTTON_WIDTH = 380
BUTTON_HEIGHT = 46
BUTTON_GAP = 10                      # 6 buttons end at y 626, above the hint at WINDOW_HEIGHT - 70
BUTTONS_TOP = 300                    # screen y of the first button


@dataclass
class Options:
    """The player's choices on the settings screen."""

    difficulty: str = settings.DEFAULT_DIFFICULTY
    voice_on: bool = True
    sound_on: bool = True            # Phase 13: sound effects
    darkness_on: bool = False        # darkness mode: lit only by flashlights, glows and lamps
    darkness_supported: bool = True  # False if the graphics card has no alpha channel for it
    camera_follow: bool = False      # False = the whole map (as always), True = Follow camera


class Menu:
    def __init__(self, items):
        self.items = tuple(items)
        self.selected = 0

    @property
    def current(self):
        return self.items[self.selected]

    def move(self, step):
        """Up (-1) or down (+1), wrapping around."""
        self.selected = (self.selected + step) % len(self.items)

    def button_rects(self, screen_width):
        """(x, y, width, height) of every button, top to bottom, in screen pixels."""
        x = (screen_width - BUTTON_WIDTH) / 2
        return [(x, BUTTONS_TOP + index * (BUTTON_HEIGHT + BUTTON_GAP), BUTTON_WIDTH, BUTTON_HEIGHT)
                for index in range(len(self.items))]

    def item_at(self, pos, screen_width):
        """The item whose button contains the screen point `pos`, or None."""
        for item, (x, y, width, height) in zip(self.items, self.button_rects(screen_width)):
            if x <= pos[0] < x + width and y <= pos[1] < y + height:
                return item
        return None

    def hover(self, pos, screen_width):
        """Select the button under the mouse (if any). Returns that item or None."""
        item = self.item_at(pos, screen_width)
        if item is not None:
            self.selected = self.items.index(item)
        return item


def level_number(item):
    """The level number of a level-select item ("level_2" -> 2), or None for other items."""
    if item.startswith(LEVEL_PREFIX) and item[len(LEVEL_PREFIX):].isdigit():
        return int(item[len(LEVEL_PREFIX):])
    return None


def label(item, options):
    """The text on a button."""
    number = level_number(item)
    if number is not None:
        return f"Level {number}: {get_level(number).name}"
    if item == ITEM_LEVELS:
        return "Select Level"
    if item == ITEM_GENERATED:
        return "Generated Level"
    if item == ITEM_DIFFICULTY:
        return f"Difficulty: < {options.difficulty.capitalize()} >"
    if item == ITEM_VOICE:
        return f"Voice: {'On' if options.voice_on else 'Off'}"
    if item == ITEM_SOUND:
        return f"Sound: {'On' if options.sound_on else 'Off'}"
    if item == ITEM_CAMERA:
        return f"Camera: {'Follow' if options.camera_follow else 'Full map'}"
    if item == ITEM_DARKNESS:
        if not options.darkness_supported:
            return "Darkness: not supported"
        return f"Darkness: {'On' if options.darkness_on else 'Off'}"
    return item.capitalize()


def change_option(item, options, step=1):
    """Change a settings value (Enter / click = +1, Left = -1, Right = +1).
    Returns True if something changed."""
    if item == ITEM_DIFFICULTY:
        options.difficulty = next_difficulty(options.difficulty, step)
        return True
    if item == ITEM_VOICE:
        options.voice_on = not options.voice_on
        return True
    if item == ITEM_SOUND:
        options.sound_on = not options.sound_on
        return True
    if item == ITEM_DARKNESS and options.darkness_supported:
        options.darkness_on = not options.darkness_on
        return True
    if item == ITEM_CAMERA:
        options.camera_follow = not options.camera_follow
        return True
    return False
