"""Click-to-walk: from a mouse click to a route, and steering the player along it.

Pure logic: no pygame and no OpenGL, so it is easy to test.

How it fits into a frame (see Game.update):

    1. Game reads the keyboard and the mouse.
    2. update_autowalk() decides what the click means and, if the thief is
       auto-walking, points him at the next waypoint with player.set_direction().
    3. update_world() calls player.update(), which does the ACTUAL moving.

So automatic movement is not a second movement system: it presses the same
"direction" the keyboard does, and the player's own speed and collision rules
(collision.move_box) apply unchanged. Nothing is ever teleported.

Rules this file enforces:
    * Any movement key cancels the walk at once, and the walk never resumes.
    * No walking, and clicks are ignored, while the thief is hiding or after
      the mission is complete.
    * A click on a wall, furniture, outside the house or somewhere with no
      route is refused, with a red X and a message.
"""

import math

from game import settings
from game.interaction import MESSAGE_BAD
from game.pathfinding import (
    PATH_ALREADY_THERE,
    PATH_INVALID_GOAL,
    find_path,
)

# What a click turned out to mean.
CLICK_STARTED = "started"              # a route was found and the thief starts walking
CLICK_ALREADY_THERE = "already_there"  # clicked the tile the thief is standing on
CLICK_OUTSIDE_MAP = "outside_map"      # clicked outside the house
CLICK_BLOCKED = "blocked"              # clicked a wall or solid furniture
CLICK_UNREACHABLE = "unreachable"      # a walkable tile, but no route leads to it
CLICK_IGNORED = "ignored"              # hiding, mission complete, or a movement key is held

OUTCOME_MESSAGES = {
    CLICK_OUTSIDE_MAP: "You can't walk there.",
    CLICK_BLOCKED: "You can't walk there.",
    CLICK_UNREACHABLE: "No route to that spot.",
}


def screen_to_map(screen_pos, map_offset):
    """Window pixel (x, y) -> map pixel (x, y).

    The map is drawn centered in the window, with its top-left corner at
    `map_offset` (the Renderer's map_offset). Pygame's mouse positions and our
    drawing both put (0, 0) at the window's TOP-LEFT with y growing downward,
    so converting is just a subtraction.
    """
    return screen_pos[0] - map_offset[0], screen_pos[1] - map_offset[1]


def map_to_tile(map_x, map_y, tile_size):
    """Map pixel -> (tile_x, tile_y). floor() keeps negative positions correct
    (-1 px belongs to tile -1, not tile 0)."""
    return math.floor(map_x / tile_size), math.floor(map_y / tile_size)


class AutoWalker:
    """The current click-to-walk route and the feedback for a refused click."""

    def __init__(self):
        self.route = []            # waypoints still to visit: tile centers, in map pixels
        self.destination = None    # center of the destination tile while walking, else None
        self.cancel_reason = None  # why the last walk ended: "arrived", "manual", "stuck", ...
        self.invalid_click = None  # (map_x, map_y) of the last refused click (for the red X)
        self._invalid_age = 0.0
        self._best_distance = None  # closest we have got to the current waypoint
        self._stuck_time = 0.0      # how long without getting closer

    # --- Readouts ---------------------------------------------------------------

    @property
    def is_active(self):
        return bool(self.route)

    @property
    def invalid_progress(self):
        """0.0 right after a refused click up to 1.0 when its red X is gone (None if none)."""
        if self.invalid_click is None:
            return None
        return min(self._invalid_age / settings.AUTOWALK_INVALID_TIME, 1.0)

    def route_points(self, player):
        """The line to draw: from the thief's position through the remaining waypoints."""
        if not self.route:
            return []
        return [(player.x, player.y)] + list(self.route)

    # --- Changes ----------------------------------------------------------------

    def cancel(self, reason="cancelled"):
        """Stop walking. The route is forgotten, so it can never resume by itself."""
        if self.route:
            self.cancel_reason = reason
        self.route = []
        self.destination = None
        self._best_distance = None
        self._stuck_time = 0.0

    def start(self, tilemap, player, map_x, map_y):
        """Handle a click at map pixel (map_x, map_y). Returns a CLICK_* outcome."""
        tile = tilemap.tile_size
        goal = map_to_tile(map_x, map_y, tile)
        if not tilemap.in_bounds(*goal):
            return self._refuse(CLICK_OUTSIDE_MAP, map_x, map_y)

        start = map_to_tile(player.x, player.y, tile)
        result = find_path(tilemap, start, goal)
        if result.status == PATH_INVALID_GOAL:
            return self._refuse(CLICK_BLOCKED, map_x, map_y)
        if result.status == PATH_ALREADY_THERE:
            self.cancel("arrived")           # clicking where you stand stops the walk
            return CLICK_ALREADY_THERE
        if not result.found:                 # unreachable (or an unusable start tile)
            return self._refuse(CLICK_UNREACHABLE, map_x, map_y)

        # The route is the centers of the tiles on the path. The first one is
        # the center of the tile the thief stands on: he first settles in the
        # middle of his own tile, which keeps him clear of corners.
        self.route = [((x + 0.5) * tile, (y + 0.5) * tile) for x, y in result.tiles]
        self.destination = self.route[-1]
        self.invalid_click = None
        self.cancel_reason = None
        self._best_distance = None
        self._stuck_time = 0.0
        return CLICK_STARTED

    def _refuse(self, outcome, map_x, map_y):
        """Remember a refused click so a red X can be drawn. A walk already in
        progress carries on."""
        self.invalid_click = (map_x, map_y)
        self._invalid_age = 0.0
        return outcome

    def tick_feedback(self, delta_time):
        """Let the red X fade away."""
        if self.invalid_click is not None:
            self._invalid_age += delta_time
            if self._invalid_age >= settings.AUTOWALK_INVALID_TIME:
                self.invalid_click = None

    def update(self, delta_time, tilemap, player):
        """Point the player at the next waypoint (Player.update does the moving)."""
        if not self.route:
            return

        tile = tilemap.tile_size
        step = player.speed * delta_time                      # how far one frame moves the player
        reach = max(settings.AUTOWALK_ARRIVAL_DISTANCE, step)  # "close enough" grows with the frame

        # Drop every waypoint we are already close enough to. (A long frame can
        # pass more than one.)
        while self.route:
            target_x, target_y = self.route[0]
            if not tilemap.is_walkable(*map_to_tile(target_x, target_y, tile)):
                self.cancel("blocked")                         # the way is no longer open
                return
            dx, dy = target_x - player.x, target_y - player.y
            distance = math.hypot(dx, dy)
            if distance > reach:
                break
            self.route.pop(0)
            self._best_distance = None
            self._stuck_time = 0.0
        if not self.route:                                     # that was the last one: arrived
            self.destination = None
            self.cancel_reason = "arrived"
            return

        # Safety net: if we stop getting closer, something is in the way.
        if self._best_distance is None or distance < self._best_distance - 0.01:
            self._best_distance = distance
            self._stuck_time = 0.0
        else:
            self._stuck_time += delta_time
            if self._stuck_time >= settings.AUTOWALK_STUCK_TIME:
                self.cancel("stuck")
                return

        player.set_direction(dx, dy)  # the same call the keyboard makes; it normalizes


def update_autowalk(walker, tilemap, player, mission, delta_time,
                    manual_input=False, click_map_pos=None, feedback=None):
    """One frame of click-to-walk. Call it after the keyboard has been read and
    before update_world(). Returns the CLICK_* outcome if there was a click.

    manual_input: True while any movement key is held. Manual control always
        wins: it cancels the walk, and a click made at the same time is ignored.
    click_map_pos: the click as a MAP pixel (use screen_to_map), or None.
    feedback: an optional FeedbackLog; refused clicks show a message in it.
    """
    walker.tick_feedback(delta_time)

    if mission.is_complete or player.hidden:     # no automatic movement now
        walker.cancel("complete" if mission.is_complete else "hidden")
        return CLICK_IGNORED if click_map_pos is not None else None
    if manual_input:
        walker.cancel("manual")
        return CLICK_IGNORED if click_map_pos is not None else None

    outcome = None
    if click_map_pos is not None:
        outcome = walker.start(tilemap, player, *click_map_pos)
        if feedback is not None and outcome in OUTCOME_MESSAGES:
            feedback.show_message(OUTCOME_MESSAGES[outcome], MESSAGE_BAD)

    walker.update(delta_time, tilemap, player)
    return outcome
