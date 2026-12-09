"""What pressing E does, the feedback the player sees, and the game-world step.

Everything here is plain game logic with no OpenGL, so it can be tested
without a window. The Game class calls update_world() once per frame and the
Renderer draws whatever this module reports (prompts, effects, HUD values).

Pressing E does the FIRST of these that applies:

    1. Leave hiding, if the thief is hiding.
    2. Collect the nearest loot within reach.
    3. Hide at a nearby hiding spot.
    4. Use the exit.
"""

import math
from dataclasses import dataclass

from game import settings
from game.mission import EXIT_COMPLETE, EXIT_INSUFFICIENT
from game.vision import line_of_sight

KIND_LEAVE_HIDING = "leave_hiding"
KIND_COLLECT = "collect"
KIND_HIDE = "hide"
KIND_EXIT = "exit"

MESSAGE_INFO = "info"
MESSAGE_GOOD = "good"
MESSAGE_BAD = "bad"


@dataclass(frozen=True)
class Interaction:
    """Something E could do right now. `prompt` is the text shown to the player."""

    kind: str
    prompt: str
    target: object = None  # the LootItem or HidingSpot involved, if any


# --- What is in reach ---------------------------------------------------------------

def _tile_center(tilemap, tile_x, tile_y):
    tile = tilemap.tile_size
    return (tile_x + 0.5) * tile, (tile_y + 0.5) * tile


def _nearest_loot(player, mission, tilemap):
    """The closest uncollected item within INTERACT_RANGE, in the thief's own room.

    Requiring the same room keeps the thief from reaching through a wall.
    """
    tile = tilemap.tile_size
    room = tilemap.room_id_at(int(player.x // tile), int(player.y // tile))
    best, best_distance = None, math.inf
    for item in mission.remaining_loot:
        if tilemap.room_id_at(item.x, item.y) != room:
            continue
        center_x, center_y = _tile_center(tilemap, item.x, item.y)
        distance = math.hypot(center_x - player.x, center_y - player.y)
        if distance <= settings.INTERACT_RANGE and distance < best_distance:
            best, best_distance = item, distance
    return best


def _nearest_hiding_spot(player, mission, tilemap):
    """The closest hiding spot within HIDE_RANGE that the thief can see directly
    (no wall or furniture between them, which also stops hiding through walls)."""
    best, best_distance = None, math.inf
    for spot in mission.hiding_spots:
        center_x, center_y = _tile_center(tilemap, spot.x, spot.y)
        distance = math.hypot(center_x - player.x, center_y - player.y)
        if distance > settings.HIDE_RANGE or distance >= best_distance:
            continue
        if line_of_sight(tilemap, player.x, player.y, center_x, center_y):
            best, best_distance = spot, distance
    return best


def _near_exit(player, tilemap):
    """True if the thief is on, or within EXIT_RANGE of, the exit mat."""
    marker = tilemap.get_marker("exit")
    tile = tilemap.tile_size
    left, top = marker.x * tile, marker.y * tile
    right, bottom = (marker.x + marker.width) * tile, (marker.y + marker.height) * tile
    gap_x = max(left - player.x, 0, player.x - right)
    gap_y = max(top - player.y, 0, player.y - bottom)
    return math.hypot(gap_x, gap_y) <= settings.EXIT_RANGE


def find_interaction(player, mission, tilemap):
    """What pressing E would do right now (None if nothing), in priority order."""
    if mission.is_complete:
        return None
    if player.hidden:
        return Interaction(KIND_LEAVE_HIDING, "Press E to leave hiding")

    item = _nearest_loot(player, mission, tilemap)
    if item is not None:
        return Interaction(KIND_COLLECT,
                           f"Press E to collect {item.name} (${item.value:,})", item)

    spot = _nearest_hiding_spot(player, mission, tilemap)
    if spot is not None:
        return Interaction(KIND_HIDE, "Press E to hide", spot)

    if _near_exit(player, tilemap):
        return Interaction(KIND_EXIT, "Press E to exit")
    return None


# --- Visual feedback -----------------------------------------------------------------

@dataclass
class Effect:
    """A short visual effect at a map position (pixels), such as a sparkle."""

    kind: str
    x: float
    y: float
    text: str = ""
    duration: float = 1.0
    age: float = 0.0

    @property
    def progress(self):
        """0.0 when it starts, 1.0 when it is over."""
        return min(self.age / self.duration, 1.0)


class FeedbackLog:
    """Timed effects and the current HUD message. Everything fades with delta_time."""

    def __init__(self):
        self.effects = []
        self.message = None
        self.message_kind = MESSAGE_INFO
        self._message_time = 0.0

    def add_effect(self, kind, x, y, text=""):
        self.effects.append(Effect(kind, x, y, text, settings.EFFECT_DURATIONS[kind]))

    def show_message(self, text, kind=MESSAGE_INFO, duration=settings.MESSAGE_TIME):
        self.message = text
        self.message_kind = kind
        self._message_time = duration

    def update(self, delta_time):
        for effect in self.effects:
            effect.age += delta_time
        self.effects = [effect for effect in self.effects if effect.age < effect.duration]
        if self.message is not None:
            self._message_time -= delta_time
            if self._message_time <= 0:
                self.message = None


# --- Doing it -----------------------------------------------------------------------

def interact(tilemap, player, mission, feedback):
    """Do what pressing E does right now. Returns the Interaction done, or None."""
    action = find_interaction(player, mission, tilemap)
    if action is None:
        return None

    if action.kind == KIND_LEAVE_HIDING:
        player.stop_hiding()
        feedback.add_effect("unhide", player.x, player.y)

    elif action.kind == KIND_COLLECT:
        item = action.target
        if mission.collect(item.id):
            x, y = _tile_center(tilemap, item.x, item.y)
            feedback.add_effect("collect", x, y, f"+${item.value:,}")
            feedback.show_message(f"Collected {item.name}: +${item.value:,}", MESSAGE_GOOD)

    elif action.kind == KIND_HIDE:
        spot = action.target
        x, y = _tile_center(tilemap, spot.x, spot.y)
        player.start_hiding(spot.id, x, y)
        feedback.add_effect("hide", x, y)
        feedback.show_message("Hiding. Guards can still see you if they have a clear view.",
                              MESSAGE_INFO)

    elif action.kind == KIND_EXIT:
        result = mission.try_exit()
        if result == EXIT_COMPLETE:
            feedback.show_message("Mission complete!", MESSAGE_GOOD)
        elif result == EXIT_INSUFFICIENT:
            marker = tilemap.get_marker("exit")
            x, y = _tile_center(tilemap, marker.x + (marker.width - 1) / 2,
                                marker.y + (marker.height - 1) / 2)
            feedback.add_effect("denied", x, y)
            feedback.show_message(
                f"Not enough loot! You need ${mission.shortfall:,} more.", MESSAGE_BAD)
    return action


def boxes_touch(guard, player, reach=settings.CATCH_REACH):
    """True if the guard's and the thief's collision boxes touch or overlap.

    Both boxes are centered on (x, y), so they touch when the centers are no
    further apart, on BOTH axes, than half of the two widths (or heights) added.
    """
    reach_x = (guard.width + player.width) / 2 + reach
    reach_y = (guard.height + player.height) / 2 + reach
    return abs(guard.x - player.x) <= reach_x and abs(guard.y - player.y) <= reach_y


def catching_guard(guards, player):
    """The guard that catches the thief right now, or None.

    It must SEE the thief this frame (sees_target, not the short "spotted"
    alert that lingers afterwards) AND physically touch them.
    """
    for guard in guards:
        if guard.sees_target and boxes_touch(guard, player):
            return guard
    return None


def update_world(tilemap, player, guards, mission, feedback, delta_time,
                 interact_requested=False):
    """One step of the game world (everything except drawing and reading the keyboard).

    Returns the Interaction available afterwards (for the on-screen prompt).
    Once the mission is over (complete, or the thief was caught) the world
    stops: the player and the guards no longer move and nothing more can be
    collected.
    """
    feedback.update(delta_time)
    if mission.is_over:
        return None

    if interact_requested:
        interact(tilemap, player, mission, feedback)
        if mission.is_complete:  # the exit was just used successfully
            return None

    player.update(delta_time, tilemap)

    # The player moves first, so each guard looks at the player's new position.
    for guard in guards:
        guard.update(delta_time, tilemap)             # legs
        guard.look_for(player, tilemap, delta_time)   # eyes
        guard.react(player, tilemap, delta_time)      # brain: chase / search (Phase 9)

    if catching_guard(guards, player) is not None:   # seen AND touched: game over
        mission.mark_caught()
        feedback.show_message("Caught! A guard grabbed you.", MESSAGE_BAD)
        return None

    return find_interaction(player, mission, tilemap)


# --- What the HUD shows ----------------------------------------------------------------

@dataclass(frozen=True)
class HudState:
    """Everything the on-screen display needs, gathered in one place."""

    loot_value: int
    required_value: int
    items_collected: int
    items_total: int
    progress: float          # 0.0-1.0 of the required value
    requirement_met: bool
    hidden: bool
    hidden_seen: bool        # hiding, but a guard can still see the thief
    prompt: str | None
    message: str | None
    message_kind: str
    complete: bool
    caught: bool = False     # a guard caught the thief (game over)
    level_number: int = 1    # Phase 11: "Level 2/3 - The Townhouse" on the HUD
    level_count: int = 1
    level_name: str = ""

    @property
    def generated(self):
        """A level designed by Gemini: its number comes after the built-in levels."""
        return self.level_number > self.level_count

    @property
    def final_level(self):
        """True on the last built-in level: completing it wins the game."""
        return self.level_number == self.level_count

    @property
    def level_label(self):
        """'Level 2/3 - The Townhouse', or 'Generated: The Night Museum'."""
        if self.generated:
            return f"Generated: {self.level_name}"
        return f"Level {self.level_number}/{self.level_count} - {self.level_name}"


def build_hud(mission, player, guards, interaction, feedback, level_number=1, level_count=1,
              level_name=""):
    spotted = any(guard.is_spotting for guard in guards)
    return HudState(
        loot_value=mission.collected_value,
        required_value=mission.required_value,
        items_collected=mission.collected_count,
        items_total=mission.total_count,
        progress=mission.progress,
        requirement_met=mission.requirement_met,
        hidden=player.hidden,
        hidden_seen=player.hidden and spotted,
        prompt=None if interaction is None else interaction.prompt,
        message=feedback.message,
        message_kind=feedback.message_kind,
        complete=mission.is_complete,
        caught=mission.is_caught,
        level_number=level_number,
        level_count=level_count,
        level_name=level_name,
    )
