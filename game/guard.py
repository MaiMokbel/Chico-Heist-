"""Security guards: patrol routes, a flashlight cone, and detection.

A Guard only holds data and updates it. It does not draw itself (the Renderer
does) and it never decides what is solid: movement goes through
collision.move_box() and sight through vision.py, both of which ask the
TileMap. So guards respect exactly the same walls and furniture as the thief.

A guard patrols by walking in a STRAIGHT LINE from waypoint to waypoint, waits
a moment at each one, turns toward the next, and repeats. Patrolling uses no
pathfinding (only chasing does), so a route has to be authored with clear straight segments;
find_route_problems() checks that when the guard is created, and a guard whose
route is bad stands still instead of walking into things.

Positions are map pixels, like the player's. Angles are radians (0 = right,
pi/2 = down), as in vision.py.

Chasing (Phase 9), only for guards whose config says chases=True. A guard
has three jobs, kept apart so each is easy to follow:
    look_for()  the EYES: can it see the thief? (unchanged detection)
    react()     the BRAIN: picks the mode from what the eyes saw
    update()    the LEGS: moves according to the mode
Modes: patrol -> chase (sees the thief) -> search (lost them, looks around at
the last-seen spot) -> return (A* back to the nearest route waypoint) -> patrol.
Chasing and returning use the Phase 6 A* path and the same move_box()
collision, so walls and furniture still stop guards.
"""

import math
from dataclasses import dataclass

from game import settings
from game.collision import box_is_blocked, move_box
from game.pathfinding import find_path
from game.vision import angle_difference, can_see_box, normalize_angle, visibility_polygon

STATE_PATROLLING = "patrolling"
STATE_SPOTTED = "spotted"

# What a guard is doing (Phase 9). detection_state above is about SEEING; mode is about MOVING.
MODE_PATROL = "patrol"
MODE_CHASE = "chase"
MODE_SEARCH = "search"
MODE_RETURN = "return"

ARRIVAL_DISTANCE = 0.5                      # px: close enough to count as "at the waypoint"
MOVE_ANGLE_TOLERANCE = math.radians(25)     # guards walk only when facing roughly the right way
STUCK_TIMEOUT = 1.0                         # seconds of being blocked before skipping a waypoint
ROUTE_CHECK_STEP = 8                        # px between the spots checked along a route segment


@dataclass(frozen=True, kw_only=True)
class GuardConfig:
    """Everything that can be configured about one guard.

    waypoints: tile coordinates the guard walks to, in order. Each is (x, y),
        or (x, y, wait_seconds) to wait a different time at that waypoint.
        The guard starts standing on the first one.
    ping_pong: False = after the last waypoint go back to the first (a loop).
        True = walk to the end, then walk the route backwards, and so on.
    vision_range: how far the flashlight reaches, in pixels.
    vision_angle: full width of the cone in DEGREES.
    facing: starting direction in degrees (0 = right, 90 = down). Normally
        left out: the guard starts facing its first waypoint.
    """

    id: str
    waypoints: tuple
    speed: float = settings.GUARD_SPEED
    turn_speed: float = settings.GUARD_TURN_SPEED
    wait_time: float = settings.GUARD_WAIT_TIME
    ping_pong: bool = False
    vision_range: float = settings.GUARD_VISION_RANGE
    vision_angle: float = settings.GUARD_VISION_ANGLE
    facing: float | None = None
    chases: bool = False         # Phase 9: run after the thief when seeing them (react())


def find_route_problems(tilemap, route, width, height, ping_pong):
    """Check a patrol route (a list of (x, y, wait) in pixels) against the map.

    Returns a list of human-readable problems; an empty list means the route
    is safe. A waypoint is a problem if a guard standing there would overlap a
    wall, solid furniture or the map edge. A segment is a problem if a guard
    walking its straight line would hit something on the way.
    """
    tile = tilemap.tile_size
    problems = []

    def describe(index):
        x, y, _ = route[index]
        return f"waypoint {index} (tile {int(x // tile)}, {int(y // tile)})"

    bad_waypoints = set()
    for index, (x, y, _) in enumerate(route):
        if box_is_blocked(tilemap, x, y, width, height):
            bad_waypoints.add(index)
            problems.append(f"{describe(index)} is inside a wall, furniture or off the map")

    segments = [(i, i + 1) for i in range(len(route) - 1)]
    if not ping_pong and len(route) > 2:
        segments.append((len(route) - 1, 0))  # a loop also walks last -> first

    for start, end in segments:
        if start in bad_waypoints or end in bad_waypoints:
            continue  # already reported; no point checking the line between them
        if not _segment_is_clear(tilemap, route[start], route[end], width, height):
            problems.append(f"the straight path from {describe(start)} to "
                            f"{describe(end)} is blocked")
    return problems


def _segment_is_clear(tilemap, start, end, width, height):
    """True if a box can slide in a straight line from start to end."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    distance = math.hypot(dx, dy)
    steps = max(1, math.ceil(distance / ROUTE_CHECK_STEP))
    for i in range(steps + 1):
        x = start[0] + dx * i / steps
        y = start[1] + dy * i / steps
        if box_is_blocked(tilemap, x, y, width, height):
            return False
    return True


class Guard:
    def __init__(self, config, tilemap):
        if not config.waypoints:
            raise ValueError(f"guard '{config.id}' has no waypoints")

        self.id = config.id
        self.width = self.height = settings.GUARD_SIZE   # collision box
        self.speed = config.speed                        # pixels per second
        self.turn_speed = config.turn_speed              # radians per second
        self.vision_range = config.vision_range          # pixels
        self.vision_angle = config.vision_angle          # degrees, full cone width
        self.ping_pong = config.ping_pong

        # Convert tile coordinates to pixel coordinates of the tile CENTERS.
        tile = tilemap.tile_size
        self.route = []
        for waypoint in config.waypoints:
            wait = waypoint[2] if len(waypoint) > 2 else config.wait_time
            self.route.append(((waypoint[0] + 0.5) * tile, (waypoint[1] + 0.5) * tile, wait))

        # The guard stands on the first waypoint.
        self.x, self.y = self.route[0][0], self.route[0][1]
        if box_is_blocked(tilemap, self.x, self.y, self.width, self.height):
            raise ValueError(f"guard '{self.id}' would start inside an obstacle "
                             f"(waypoint 0 is tile {config.waypoints[0][:2]})")

        # Anything wrong with the route is recorded here, and the guard then
        # stays put rather than walking through obstacles.
        self.route_problems = find_route_problems(
            tilemap, self.route, self.width, self.height, self.ping_pong)
        self.patrol_enabled = not self.route_problems

        self.target_index = 1 if len(self.route) > 1 else 0  # waypoint walking toward
        self._step = 1               # +1 forwards along the route, -1 backwards (ping-pong)
        self.wait_timer = 0.0        # seconds left to wait at a waypoint
        self._stuck_time = 0.0

        if config.facing is not None:
            self.facing_angle = math.radians(config.facing)
        elif len(self.route) > 1:
            self.facing_angle = self._angle_to_target()
        else:
            self.facing_angle = 0.0

        self.detection_state = STATE_PATROLLING
        self.alert_timer = 0.0
        self.sees_target = False     # did the guard see the target in the latest check?

        self.vision_polygon = []     # flashlight outline, refreshed by update()
        self._vision_key = None
        self._refresh_vision(tilemap)

        # Chasing (Phase 9). All of it stays unused unless chases is True.
        self.chases = config.chases
        self.chase_speed = settings.GUARD_CHASE_SPEED          # Phase 12: difficulty may scale these two
        self.lost_sight_time = settings.GUARD_LOST_SIGHT_TIME
        self.mode = MODE_PATROL
        self.last_seen = None        # (x, y) where it last saw the thief
        self.lost_time = 0.0         # seconds since it last saw the thief (while chasing)
        self.search_left = 0.0       # seconds of looking around left
        self.path = []               # (x, y) points to walk through, from A*
        self.repath_timer = 0.0      # seconds until the chase path is worked out again
        self._search_center = 0.0    # the angle it sweeps around while searching
        self._return_index = 0       # the route waypoint it walks back to
        self._best_distance = None   # stuck check: closest it got to the next path point
        self._no_progress = 0.0      # stuck check: seconds without getting closer
        self._repaths = 0            # stuck check: fresh paths in a row that did not help

    # --- Simple readouts ------------------------------------------------------

    @property
    def facing(self):
        """The direction the guard looks, as a unit vector (x, y)."""
        return math.cos(self.facing_angle), math.sin(self.facing_angle)

    @property
    def current_waypoint(self):
        """(x, y) in pixels of the waypoint the guard is heading to."""
        x, y, _ = self.route[self.target_index]
        return x, y

    @property
    def is_spotting(self):
        return self.detection_state == STATE_SPOTTED

    def _angle_to_target(self):
        target_x, target_y = self.current_waypoint
        return math.atan2(target_y - self.y, target_x - self.x)

    # --- Per-frame update -----------------------------------------------------

    def update(self, delta_time, tilemap):
        """Move for delta_time seconds (by mode), then refresh the flashlight shape."""
        if self.mode == MODE_CHASE:
            self._chase(delta_time, tilemap)
        elif self.mode == MODE_SEARCH:
            self._search(delta_time)
        elif self.mode == MODE_RETURN:
            self._return(delta_time, tilemap)
        elif self.patrol_enabled and len(self.route) > 1:
            self._patrol(delta_time, tilemap)
        self._refresh_vision(tilemap)

    # --- Chasing (Phase 9): the brain and the legs ---------------------------

    def react(self, target, tilemap, delta_time):
        """The BRAIN: call after look_for(). Starts or keeps a chase; nothing if chases is False."""
        if not self.chases:
            return
        if self.sees_target:
            self.last_seen = (target.x, target.y)
            self.lost_time = 0.0
            if self.mode != MODE_CHASE:
                self._start(MODE_CHASE)
            return
        if self.mode == MODE_CHASE:
            self.lost_time += delta_time
            if self.lost_time >= self.lost_sight_time:
                self._start(MODE_SEARCH)

    def _start(self, mode):
        """Switch mode and forget the old path and stuck counters."""
        self.mode = mode
        self.path = []
        self.repath_timer = 0.0
        self._best_distance = None
        self._no_progress = 0.0
        self._repaths = 0
        if mode == MODE_SEARCH:
            self.search_left = settings.GUARD_SEARCH_TIME
            self._search_center = self.facing_angle
        elif mode == MODE_RETURN:            # head for the nearest waypoint of its own route
            self._return_index = min(range(len(self.route)), key=lambda i: math.hypot(
                self.route[i][0] - self.x, self.route[i][1] - self.y))
        elif mode == MODE_PATROL:
            self.target_index = self._return_index
            self.wait_timer = 0.0
            self._stuck_time = 0.0

    def _make_path(self, tilemap, goal):
        """A* from the guard's tile to the goal's tile, as points to walk through (or None)."""
        tile = tilemap.tile_size
        start = (int(self.x // tile), int(self.y // tile))
        end = (int(goal[0] // tile), int(goal[1] // tile))
        result = find_path(tilemap, start, end)
        if not result.found:
            return [goal] if start == end else None
        # Walk through the middle of each tile, and end on the exact goal point.
        return [((x + 0.5) * tile, (y + 0.5) * tile) for x, y in result.tiles[1:-1]] + [goal]

    def _follow(self, delta_time, tilemap, speed, goal, repath_every=None):
        """Walk along an A* path to goal. Returns 'moving', 'arrived' or 'stuck'.

        Stuck check: if it stops getting closer for GUARD_STUCK_TIME it works out a
        fresh path; after GUARD_MAX_REPATHS fresh paths that did not help it gives up
        ('stuck'), so a guard never pushes against something forever.
        """
        self.repath_timer -= delta_time
        if repath_every is not None and self.repath_timer <= 0:
            self.path = []                        # the thief moved: aim at the new spot
        if not self.path:
            self.repath_timer = repath_every or 0.0
            path = self._make_path(tilemap, goal)
            if path is None:
                return "stuck"
            self.path = path
        target_x, target_y = self.path[0]
        distance = math.hypot(target_x - self.x, target_y - self.y)
        if distance <= settings.GUARD_WAYPOINT_REACH:
            self.path.pop(0)
            self._best_distance, self._no_progress, self._repaths = None, 0.0, 0
            return "arrived" if not self.path else "moving"

        self._turn_toward(math.atan2(target_y - self.y, target_x - self.x), delta_time)
        step = min(speed * delta_time, distance)
        self.x, self.y = move_box(tilemap, self.x, self.y, self.width, self.height,
                                  (target_x - self.x) / distance * step,
                                  (target_y - self.y) / distance * step)

        if self._best_distance is None or distance < self._best_distance - 0.01:
            self._best_distance, self._no_progress = distance, 0.0
        else:
            self._no_progress += delta_time
            if self._no_progress >= settings.GUARD_STUCK_TIME:
                self._repaths += 1
                self.path, self._best_distance, self._no_progress = [], None, 0.0
                if self._repaths > settings.GUARD_MAX_REPATHS:
                    return "stuck"
        return "moving"

    def _chase(self, delta_time, tilemap):
        result = self._follow(delta_time, tilemap, self.chase_speed, self.last_seen,
                              repath_every=settings.GUARD_REPATH_TIME)
        if result == "stuck" or (result == "arrived" and not self.sees_target):
            self._start(MODE_SEARCH)              # at the last-seen spot (or blocked): look around

    def _search(self, delta_time):
        """Stand still and sweep the flashlight left and right, then head back."""
        self.search_left -= delta_time
        done = 1.0 - self.search_left / settings.GUARD_SEARCH_TIME
        sweep = math.radians(settings.GUARD_SEARCH_SWEEP) * math.sin(done * 2 * math.pi)
        self._turn_toward(normalize_angle(self._search_center + sweep), delta_time)
        if self.search_left <= 0:
            self._start(MODE_RETURN)

    def _return(self, delta_time, tilemap):
        x, y, _ = self.route[self._return_index]
        result = self._follow(delta_time, tilemap, settings.GUARD_RETURN_SPEED, (x, y))
        if result in ("arrived", "stuck"):        # back on the route (or give up the walk)
            self._start(MODE_PATROL)

    def _patrol(self, delta_time, tilemap):
        target_x, target_y = self.current_waypoint
        dx, dy = target_x - self.x, target_y - self.y
        distance = math.hypot(dx, dy)
        wanted_angle = math.atan2(dy, dx) if distance > ARRIVAL_DISTANCE else self.facing_angle

        # Always keep turning toward where we are going next, even while waiting.
        self._turn_toward(wanted_angle, delta_time)

        if self.wait_timer > 0:
            self.wait_timer = max(0.0, self.wait_timer - delta_time)
            return

        # Turn on the spot until we roughly face the waypoint, then walk.
        if abs(angle_difference(wanted_angle, self.facing_angle)) > MOVE_ANGLE_TOLERANCE:
            return

        step = min(self.speed * delta_time, distance)
        if distance > 0:
            move_x, move_y = dx / distance * step, dy / distance * step
        else:
            move_x = move_y = 0.0
        new_x, new_y = move_box(tilemap, self.x, self.y, self.width, self.height,
                                move_x, move_y)
        moved = math.hypot(new_x - self.x, new_y - self.y)
        self.x, self.y = new_x, new_y

        if math.hypot(target_x - self.x, target_y - self.y) <= ARRIVAL_DISTANCE:
            self._arrive()
        else:
            self._check_stuck(moved, step, delta_time)

    def _turn_toward(self, wanted_angle, delta_time):
        """Rotate the facing direction toward wanted_angle at turn_speed."""
        difference = angle_difference(wanted_angle, self.facing_angle)
        largest_turn = self.turn_speed * delta_time
        if abs(difference) <= largest_turn:
            self.facing_angle = wanted_angle
        else:
            self.facing_angle = normalize_angle(
                self.facing_angle + math.copysign(largest_turn, difference))

    def _arrive(self):
        """Reached a waypoint: wait there (if configured), then pick the next."""
        self.wait_timer = self.route[self.target_index][2]
        self._stuck_time = 0.0
        self._advance_target()

    def _advance_target(self):
        count = len(self.route)
        if self.ping_pong:
            following = self.target_index + self._step
            if not 0 <= following < count:  # hit an end: walk the route backwards
                self._step = -self._step
                following = self.target_index + self._step
            self.target_index = following
        else:
            self.target_index = (self.target_index + 1) % count

    def _check_stuck(self, moved, step, delta_time):
        """Safety net: if something keeps the guard from moving, skip the waypoint
        and record a problem instead of pushing against the obstacle forever."""
        if step > 0 and moved < step * 0.25:
            self._stuck_time += delta_time
        else:
            self._stuck_time = 0.0
        if self._stuck_time >= STUCK_TIMEOUT:
            problem = f"blocked on the way to waypoint {self.target_index}; skipping it"
            if problem not in self.route_problems:
                self.route_problems.append(problem)
            self._stuck_time = 0.0
            self._advance_target()

    # --- Flashlight and detection ---------------------------------------------

    def _refresh_vision(self, tilemap):
        """Recompute the flashlight polygon, but only if the guard moved or turned.

        Casting the rays is the costly part, and a waiting guard that has
        finished turning looks exactly the same as last frame.
        """
        key = (round(self.x, 2), round(self.y, 2), round(self.facing_angle, 4),
               self.vision_range)                  # Phase 12: difficulty may change the range
        if key == self._vision_key:
            return
        self._vision_key = key
        self.vision_polygon = visibility_polygon(
            tilemap, self.x, self.y, self.facing_angle,
            math.radians(self.vision_angle), self.vision_range, settings.VISION_RAY_COUNT)

    def look_for(self, target, tilemap, delta_time):
        """Check whether the guard can see `target` (anything with x, y, width, height).

        The target's whole collision box is considered, not just its center.
        Once spotted, the guard stays in the spotted state for ALERT_HOLD_TIME
        after losing sight, so the warning does not flicker. Spotting does not
        change the patrol: there is no chasing in this phase.
        """
        self.sees_target = can_see_box(
            tilemap, self.x, self.y, self.facing_angle,
            math.radians(self.vision_angle), self.vision_range,
            target.x, target.y, target.width, target.height)

        if self.sees_target:
            self.detection_state = STATE_SPOTTED
            self.alert_timer = settings.ALERT_HOLD_TIME
        elif self.alert_timer > 0:
            self.alert_timer -= delta_time
            if self.alert_timer <= 0:
                self.alert_timer = 0.0
                self.detection_state = STATE_PATROLLING
