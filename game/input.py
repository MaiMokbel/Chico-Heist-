"""Turns keyboard state into a movement direction.

Kept separate from the Game class so the key mapping can be tested without
opening a window.
"""

import pygame

# Each direction can be triggered by either a letter key or an arrow key.
LEFT_KEYS = (pygame.K_a, pygame.K_LEFT)
RIGHT_KEYS = (pygame.K_d, pygame.K_RIGHT)
UP_KEYS = (pygame.K_w, pygame.K_UP)
DOWN_KEYS = (pygame.K_s, pygame.K_DOWN)


def movement_from_keys(pressed):
    """Return (dx, dy), each -1, 0 or 1, from the keys currently held down.

    `pressed` is what pygame.key.get_pressed() returns: something you can
    index with a key constant to ask "is this key down?".

    Holding opposite keys (for example A and D) cancels out to 0. Releasing
    all keys gives (0, 0), which makes the player stop.
    """
    dx = int(any(pressed[key] for key in RIGHT_KEYS)) - int(any(pressed[key] for key in LEFT_KEYS))
    dy = int(any(pressed[key] for key in DOWN_KEYS)) - int(any(pressed[key] for key in UP_KEYS))
    return dx, dy


def any_movement_key(pressed):
    """Return True if any movement key (WASD or an arrow key) is held down.

    Unlike movement_from_keys, opposite keys do not cancel out here: holding
    A and D together still counts as pressing a movement key.
    """
    return any(pressed[key] for key in LEFT_KEYS + RIGHT_KEYS + UP_KEYS + DOWN_KEYS)
