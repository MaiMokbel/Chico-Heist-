"""Difficulty: Easy / Normal / Hard (Phase 12).

The difficulty scales three numbers of each guard right after the guards are
built (multipliers in settings.DIFFICULTY_MULTIPLIERS):

    vision range     how far the flashlight reaches
    chase speed      how fast a chasing guard runs
    lost-sight time  how long a chasing guard keeps going after losing sight

Normal multiplies by 1.0, so it is exactly the game as it was before.
"""

from game import settings


def apply_difficulty(guards, difficulty=settings.DEFAULT_DIFFICULTY):
    """Scale the guards for this difficulty. Unknown names count as Normal."""
    scale = settings.DIFFICULTY_MULTIPLIERS.get(difficulty, settings.DIFFICULTY_MULTIPLIERS["normal"])
    for guard in guards:
        guard.vision_range *= scale["vision_range"]
        guard.chase_speed *= scale["chase_speed"]
        guard.lost_sight_time *= scale["lost_sight_time"]
    return guards


def next_difficulty(difficulty, step=1):
    """The difficulty after (step=1) or before (step=-1) this one, wrapping around."""
    names = settings.DIFFICULTIES
    index = names.index(difficulty) if difficulty in names else names.index("normal")
    return names[(index + step) % len(names)]
