"""Chico's autopilot: ongoing objectives, carried out one validated step at a time. Phase 7.

Gemini (or a quick command) only picks the OBJECTIVE, from a fixed list:

    collect_and_escape   collect at least min_value (never less than the mission
                         needs), then use the exit
    explore              collect every piece of loot Chico can reach
    room_then_explore    reach one room first, then explore
    escape               go to the exit and use it (needs enough loot)
    hide_and_wait        hide at a safe spot until the guards have passed
    go_to                walk to one target (the old single MOVE_TO)

The autopilot (this file, on the MAIN thread) decides every step itself:

    plan the next step  ->  walk there with AutoWalker.start() (Phase 6 A*)
    ->  arrive  ->  press E through the normal interaction (collect, hide,
    leave hiding, use the exit)  ->  observe  ->  plan again ...

Danger changes the plan, it does not end it:

    a guard sees the thief, or is close and about to   ->  EVADE: walk to the
    nearest hiding spot no guard is watching (or an unseen tile nearby)
    ->  hide  ->  wait until no guard has threatened for a moment  ->  leave
    cover  ->  carry on with the SAME objective.

It ends when the objective is done, the thief is caught, the player takes
over (any movement key or a click), the player says stop or gives a new
objective, or it can't make progress. Hard limits (evasions without progress,
failed steps, hiding time, E presses) mean it can never loop forever.
Nothing here moves the player directly: walking is AutoWalker + Player.update,
and every action is the same E press the keyboard makes.
"""

import math
from dataclasses import dataclass

from game import settings
from game.autowalk import CLICK_ALREADY_THERE, CLICK_STARTED
from game.chico_actions import (
    REFUSAL_MESSAGES,
    REFUSE_COMPLETE,
    REFUSE_MANUAL,
    REFUSE_SPOTTED,
    REFUSE_UNKNOWN_TARGET,
    STEP_COLLECT,
    STEP_ESCAPE,
    STEP_GO_TO,
    STEP_GO_TO_EXIT,
    STEP_HIDE,
    STEP_LEAVE_HIDING,
    STEP_WAIT,
    PlanStep,
    execute_move,
    resolve_target,
)
from game.chico_context import build_targets, player_tile
from game.guard import MODE_CHASE, MODE_SEARCH
from game.interaction import KIND_COLLECT, KIND_EXIT, KIND_HIDE, find_interaction
from game.pathfinding import PATH_ALREADY_THERE, find_path
from game.vision import can_see_point, line_of_sight, point_in_cone

OBJ_COLLECT_AND_ESCAPE = "collect_and_escape"
OBJ_EXPLORE = "explore"
OBJ_ROOM_THEN_EXPLORE = "room_then_explore"
OBJ_ESCAPE = "escape"
OBJ_HIDE_AND_WAIT = "hide_and_wait"
OBJ_GO_TO = "go_to"
OBJECTIVES = (OBJ_COLLECT_AND_ESCAPE, OBJ_EXPLORE, OBJ_ROOM_THEN_EXPLORE,
              OBJ_ESCAPE, OBJ_HIDE_AND_WAIT, OBJ_GO_TO)
# A step plan (Phase 8): exactly the given steps, in order, then stop. Not a SET_OBJECTIVE name.
OBJ_PLAN = "plan"

MODE_IDLE = "idle"
MODE_WORK = "working"
MODE_EVADE = "evading"
MODE_HIDE_WAIT = "hiding"
MODE_LIE_LOW = "lying low"

END_DONE = "done"
END_COMPLETE = "complete"
END_CAUGHT = "caught"
END_MANUAL = "manual"
END_STOPPED = "stopped"
END_REPLACED = "replaced"
END_GAVE_UP = "gave_up"

END_MESSAGES = {
    END_DONE: "Done!",
    END_COMPLETE: "We're out! Heist complete!",
    END_CAUGHT: "Busted! A guard caught us. Game over.",
    END_MANUAL: "You've got the wheel. Say 'resume' to hand it back to me.",
    END_STOPPED: "Okay, stopping here.",
    END_REPLACED: "",
    END_GAVE_UP: "I'm out of ideas - you take it from here.",
}

MIN_HIDE_TIME = 3.0     # hide_and_wait stays hidden at least this long
MAX_E_PRESSES = 3       # E presses for one step before calling it a failure
RECHECK_TIME = 1.0      # seconds between checks that the chosen refuge is still unseen
RETRY_TIME = 1.0        # seconds to wait after a failed step before planning again
GUARD_BLOCKED = "guard_blocked"   # a route exists, but only past a guard: wait, don't skip
NUDGE_TIME = 0.5        # seconds to step toward loot that is just out of reach after arriving


@dataclass(frozen=True)
class Objective:
    """What Chico is working on. Only names from fixed lists, never coordinates."""

    kind: str
    min_value: int = 0           # collect_and_escape
    room: str | None = None      # room_then_explore: a "room:<id>" target name
    target: str | None = None    # go_to: any allowed target name
    steps: tuple = ()            # plan: checked PlanSteps (chico_actions.parse_plan)


@dataclass(frozen=True)
class Step:
    """One walk the autopilot started. `tiles` count as arrived; `goal` is walked to."""

    kind: str                    # "go_to", "room", "loot", "exit", "hide" or "flee"
    name: str
    tiles: tuple
    goal: tuple


@dataclass(frozen=True)
class StartResult:
    started: bool
    message: str


# --- Reading the danger ----------------------------------------------------------------

def guard_threatens(guard, tilemap, player):
    """True if this guard sees the thief, is still alerted, is close and about to see, or is
    so close that it counts whichever way it faces (Chico is faster: he'd run into its back)."""
    if guard.sees_target or guard.is_spotting:
        return True
    distance = math.hypot(guard.x - player.x, guard.y - player.y)
    if distance <= settings.AUTOPILOT_CLOSE_TILES * tilemap.tile_size             and line_of_sight(tilemap, guard.x, guard.y, player.x, player.y):
        return True
    reach = settings.AUTOPILOT_DANGER_TILES * tilemap.tile_size
    if distance > reach:
        return False
    fov = math.radians(guard.vision_angle + 2 * settings.AUTOPILOT_DANGER_MARGIN)
    return (point_in_cone(guard.x, guard.y, guard.facing_angle, fov, reach, player.x, player.y)
            and line_of_sight(tilemap, guard.x, guard.y, player.x, player.y))


def guard_alerted_near(guard, tilemap, player):
    """True if this guard is chasing or searching (Phase 9) close to the thief."""
    if getattr(guard, "mode", None) not in (MODE_CHASE, MODE_SEARCH):
        return False
    reach = settings.AUTOPILOT_ALERT_TILES * tilemap.tile_size
    return math.hypot(guard.x - player.x, guard.y - player.y) <= reach


def is_threatened(guards, tilemap, player):
    """A threat pauses Chico's step: a guard sees the thief or is still alerted, is about to
    see them, or is chasing/searching nearby. The opposite, held for AUTOPILOT_CLEAR_TIME
    seconds in a row, is what "safe" means before Chico resumes."""
    return any(guard_threatens(guard, tilemap, player) or guard_alerted_near(guard, tilemap, player)
               for guard in guards)


def chasers_in_view(guards):
    """Guards that are chasing the thief AND can see them this frame (Phase 10)."""
    return [guard for guard in guards
            if getattr(guard, "mode", None) == MODE_CHASE and guard.sees_target]


def chaser_points(guards):
    """Where chasing/searching guards ARE and where they are HEADING (their last-seen spot)."""
    points = []
    for guard in guards:
        if getattr(guard, "mode", None) in (MODE_CHASE, MODE_SEARCH):
            points.append((guard.x, guard.y))
            if getattr(guard, "last_seen", None) is not None:
                points.append(guard.last_seen)
    return points


def threat_points(guards, tilemap, player):
    """For each guard that threatens the thief: where it IS and where it is HEADING.
    Heading = its last-seen spot while chasing/searching, and the waypoints of its patrol
    route (it walks all of them, so a spot in view of the route will be seen sooner or later)."""
    points = []
    for guard in guards:
        if not (guard_threatens(guard, tilemap, player) or guard_alerted_near(guard, tilemap, player)):
            continue
        points.append((guard.x, guard.y))
        if getattr(guard, "mode", None) in (MODE_CHASE, MODE_SEARCH) and getattr(guard, "last_seen", None):
            points.append(guard.last_seen)
        points.extend((x, y) for x, y, *_ in getattr(guard, "route", ()))
    return points


def tile_watched(guards, tilemap, tile):
    """True if a guard could see this tile now (with a safety margin), or stands right by it."""
    size = tilemap.tile_size
    center_x, center_y = (tile[0] + 0.5) * size, (tile[1] + 0.5) * size
    for guard in guards:
        if math.hypot(guard.x - center_x, guard.y - center_y) < 2 * size:
            return True
        fov = math.radians(guard.vision_angle + 2 * settings.AUTOPILOT_DANGER_MARGIN)
        if can_see_point(tilemap, guard.x, guard.y, guard.facing_angle, fov,
                         guard.vision_range + size, center_x, center_y):
            return True
    return False


def route_cost(tilemap, start, tile, guards=()):
    """Walking cost from start to tile with the Phase 6 A* (0 if already there), or None.

    A* knows nothing about guards, so a route that would brush past a guard
    (walking into it means getting caught) also counts as "no route" here.
    AutoWalker.start() runs the very same A* search, so it walks this route.
    """
    result = find_path(tilemap, start, tile)
    if result.status == PATH_ALREADY_THERE:
        return 0.0
    if not result.found:
        return None
    size = tilemap.tile_size
    for x, y in result.tiles[1:]:
        for guard in guards:
            if abs((x + 0.5) * size - guard.x) < 1.2 * size and abs((y + 0.5) * size - guard.y) < 1.2 * size:
                return None
    return result.cost


def _nearest_first(tiles, start, count):
    return sorted(tiles, key=lambda t: math.hypot(t[0] - start[0], t[1] - start[1]))[:count]


def _item_tile(mission, loot_name):
    item = mission.get_item(loot_name.split(":", 1)[1])
    return item.x, item.y


# --- The autopilot -----------------------------------------------------------------------

class Autopilot:
    """Runs one Objective. Every method runs on the MAIN thread.

    update() is called once per frame (not while paused) and returns True when
    the thief should "press E" this frame. `events` collects lines for Chico to say.
    """

    def __init__(self):
        self.objective = None
        self.mode = MODE_IDLE
        self.events = []
        self.last_ended = None        # (Objective, reason) of the most recent objective
        self._label = ""
        self._reset()

    def _reset(self):
        self._step = None
        self._walking = False
        self._goal_value = 0
        self._room_reached = False
        self._blacklist = set()       # targets that failed during this objective
        self._failures = 0
        self._evades = 0
        self._safe_time = 0.0
        self._mode_time = 0.0
        self._recheck = 0.0
        self._refuge_picks = 0
        self._e_presses = 0
        self._seen_hidden = 0.0
        self._expect = None           # (target name, collected count) after pressing E on loot
        self._retry_wait = 0.0        # pause before planning again after a failure
        self._nudge = None            # (loot step, seconds left) while edging toward loot
        self._leave_first = False     # the command came while hiding: come out first
        self._plan_steps = []         # plan: the steps still to do (index below)
        self._plan_index = 0
        self._plan_state = {}         # plan: bookkeeping for the current step
        self._plan_skipped = []       # plan: notes on steps that could not be done
        self._interruptions = 0       # Phase 10: how often a threat paused this plan/objective
        self._pause_time = 0.0        # Phase 10: seconds the current pause has lasted
        self._in_pause = False        # Phase 10: True from a threat until "Clear - resuming"
        self._breaking_los = False    # Phase 10: running out of a chasing guard's sight first
        self._los_retry = 0.0         # Phase 10: seconds until we may look for a way out of sight again
        self._dt = 0.0

    # --- Readouts --------------------------------------------------------------------

    @property
    def active(self):
        return self.objective is not None

    def describe(self, objective=None):
        objective = objective or self.objective
        if objective is None:
            return ""
        if objective.kind == OBJ_COLLECT_AND_ESCAPE:
            value = self._goal_value if objective is self.objective else objective.min_value
            return f"collect ${value:,} and escape"
        if objective.kind == OBJ_EXPLORE:
            return "explore and grab the loot"
        if objective.kind == OBJ_ROOM_THEN_EXPLORE:
            return f"reach {self._label or 'the room'}, then explore"
        if objective.kind == OBJ_ESCAPE:
            return "escape through the exit"
        if objective.kind == OBJ_HIDE_AND_WAIT:
            return "hide until the coast is clear"
        if objective.kind == OBJ_PLAN:
            if objective is not self.objective or self._plan_index >= len(self._plan_steps):
                return "your plan"
            step = self._plan_steps[self._plan_index]
            return f"step {self._plan_index + 1}/{len(self._plan_steps)}: {self._step_text(step)}"
        return f"go to {self._label or 'the target'}"

    @property
    def status(self):
        """One line for the chat panel, e.g. 'collect $800 and escape (evading)'."""
        if not self.active:
            return None
        return f"{self.describe()} ({self.mode})"

    # --- Starting and stopping ----------------------------------------------------------

    def start(self, objective, world, manual_input=False):
        """Validate and begin an objective. Returns a StartResult. Never moves the player."""
        mission, player = world.mission, world.player
        if objective.kind not in OBJECTIVES and objective.kind != OBJ_PLAN:
            return StartResult(False, "I don't know that plan.")
        if mission.is_over:
            return StartResult(False, REFUSAL_MESSAGES[REFUSE_COMPLETE])
        if manual_input:
            return StartResult(False, REFUSAL_MESSAGES[REFUSE_MANUAL])
        targets = build_targets(world.tilemap, mission)
        hidden = player.hidden          # a command while hiding: come out first, then do it

        if objective.kind == OBJ_PLAN:
            return self._start_plan(objective, world, targets, hidden)

        if objective.kind == OBJ_GO_TO and hidden:
            if any(guard.is_spotting for guard in world.guards):
                return StartResult(False, REFUSAL_MESSAGES[REFUSE_SPOTTED])
            target, goal, _ = resolve_target(objective.target, targets, world.tilemap, player)
            if target is None:
                return StartResult(False, REFUSAL_MESSAGES[REFUSE_UNKNOWN_TARGET])
            self._begin(objective, target.label)
            self._leave_first = True                  # _work presses E, then _plan walks
            return StartResult(True, f"Coming out of hiding, then heading to {target.label}.")

        if objective.kind == OBJ_GO_TO:
            # Exactly the old MOVE_TO checks and walk (refused while spotted, hidden, ...).
            result = execute_move(objective.target, tilemap=world.tilemap, player=player,
                                  guards=world.guards, mission=mission, walker=world.walker,
                                  targets=targets, manual_input=manual_input)
            if not result.started:
                return StartResult(False, result.message)
            target, goal, _ = resolve_target(objective.target, targets, world.tilemap, player)
            self._begin(objective, target.label)
            self._step = Step("go_to", objective.target, target.tiles, goal)
            self._walking = True
            return StartResult(True, result.message)

        label = ""
        if objective.kind == OBJ_ROOM_THEN_EXPLORE:
            room = targets.get(objective.room or "")
            if room is None or room.kind != "room":
                return StartResult(False, REFUSAL_MESSAGES[REFUSE_UNKNOWN_TARGET])
            label = room.label

        self._begin(objective, label)
        extra = ""
        if objective.kind == OBJ_COLLECT_AND_ESCAPE:
            wanted = max(int(objective.min_value), mission.required_value)
            self._goal_value = min(wanted, mission.total_value)
            if wanted > mission.total_value:
                extra = f" (there's only ${mission.total_value:,} in the house)"
        if hidden:
            self._leave_first = True                      # _work comes out first, then plans
            return StartResult(True, f"Coming out of hiding first. New plan: {self.describe()}{extra}.")
        self._plan_and_walk(world)
        if not self.active:                               # nothing to do: it ended at once
            return StartResult(False, self.events.pop() if self.events else "Nothing to do.")
        return StartResult(True, f"New plan: {self.describe()}{extra}. Watch me work!")

    def _start_plan(self, objective, world, targets, hidden):
        steps = list(objective.steps)
        if not steps:
            return StartResult(False, "There's nothing in that plan I can do.")
        if hidden and steps[0].kind not in (STEP_LEAVE_HIDING, STEP_WAIT):
            steps.insert(0, PlanStep(STEP_LEAVE_HIDING))   # the game adds this, not Gemini
        self._begin(objective, "")
        self._plan_steps = steps
        self._targets = targets
        summary = ", then ".join(self._step_text(step, present=False) for step in steps)
        return StartResult(True, f"Plan: {summary}.")

    def _begin(self, objective, label):
        if self.active:
            self.last_ended = (self.objective, END_REPLACED)
        self.objective = objective
        self._label = label
        self._reset()
        self.mode = MODE_WORK

    def stop(self, reason, world=None, cancel_walk=True, message=None):
        """End the objective (player said stop, took over, ...). Safe when idle."""
        if not self.active:
            return
        if cancel_walk and world is not None and world.walker.is_active:
            world.walker.cancel("chico")
        self.last_ended = (self.objective, reason)
        self.objective = None
        self.mode = MODE_IDLE
        self._step = None
        self._walking = False
        text = END_MESSAGES.get(reason, "") if message is None else message
        if text:
            self.events.append(text)

    # --- Every frame ------------------------------------------------------------------

    def update(self, world, delta_time, manual_input=False):
        """Advance the objective by one frame. Returns True to press E this frame."""
        if not self.active:
            return False
        mission, player, walker = world.mission, world.player, world.walker
        if mission.is_caught:
            self.stop(END_CAUGHT, world)
            return False
        if mission.is_complete:
            self.stop(END_COMPLETE, world)
            return False
        if manual_input or (self._walking and not walker.is_active
                            and walker.cancel_reason == "manual"):
            self.stop(END_MANUAL, world, cancel_walk=False)    # the keys already stopped the walk
            return False

        self._dt = delta_time
        self._mode_time += delta_time
        threat = is_threatened(world.guards, world.tilemap, player)
        self._safe_time = 0.0 if threat else self._safe_time + delta_time

        if self.mode in (MODE_EVADE, MODE_HIDE_WAIT, MODE_LIE_LOW) \
                and self.objective.kind != OBJ_HIDE_AND_WAIT:
            self._pause_time += delta_time                # how long this pause has lasted
            if self._pause_time > settings.PAUSE_MAX_WAIT:
                self.stop(END_GAVE_UP, world, message="Guards stayed too close - giving up.")
                return False

        if self._expect is not None:                      # did last frame's E collect the loot?
            name, count = self._expect
            self._expect = None
            if mission.collected_count > count:
                self._progress()
            else:
                self._blacklist.add(name)
                self._fail(world)
                if not self.active:
                    return False

        if threat and self.mode == MODE_WORK and not player.hidden:
            same_pause = self._in_pause                   # cover failed: still the same pause
            if not same_pause:                            # a NEW interruption
                self._pause(world)                        # remember the step, then hide
                if not self.active:
                    return False
            self._begin_evade(world, announce=True, same_pause=same_pause)
            if not self.active:
                return False

        if self.mode == MODE_WORK:
            return self._work(world)
        if self.mode == MODE_EVADE:
            return self._evade(world)
        if self.mode == MODE_HIDE_WAIT:
            return self._hide_wait(world)
        if self.mode == MODE_LIE_LOW:
            return self._lie_low(world, threat)
        return False

    # --- Helpers ------------------------------------------------------------------------

    def _set_mode(self, mode):
        self.mode = mode
        self._mode_time = 0.0
        self._e_presses = 0
        self._recheck = 0.0

    def _progress(self):
        """Something useful happened: reset the give-up counters."""
        self._failures = 0
        self._evades = 0
        self._e_presses = 0

    def _fail(self, world, message="I keep hitting dead ends - you take it from here."):
        """A step failed. Wait a moment (guards move on), and give up after too many in a row."""
        self._failures += 1
        self._retry_wait = RETRY_TIME
        if self._failures > settings.AUTOPILOT_MAX_FAILURES:
            self.stop(END_GAVE_UP, world, message=message)

    def _press_e(self):
        self._e_presses += 1
        return self._e_presses <= MAX_E_PRESSES

    def _walk_to(self, world, step):
        """Start walking (exactly like a mouse click on step.goal). Returns True if under way."""
        size = world.tilemap.tile_size
        outcome = world.walker.start(world.tilemap, world.player,
                                     (step.goal[0] + 0.5) * size, (step.goal[1] + 0.5) * size)
        self._step = step
        self._walking = outcome == CLICK_STARTED
        return outcome in (CLICK_STARTED, CLICK_ALREADY_THERE)

    def _best_tile(self, world, tiles, start, count):
        """(tile, cost) with the cheapest guard-free route among the `count` nearest tiles."""
        best = (None, None)
        for tile in _nearest_first(tiles, start, count):
            cost = route_cost(world.tilemap, start, tile, world.guards)
            if cost is not None and (best[1] is None or cost < best[1]):
                best = (tile, cost)
        return best

    # --- Working on the objective --------------------------------------------------------

    def _plan_and_walk(self, world):
        step = self._plan(world)
        if step is None or not self.active:
            return
        if not self._walk_to(world, step):
            self._blacklist.add(step.name)
            self._step = None
            self._fail(world)

    def _work(self, world):
        if self.objective.kind == OBJ_PLAN:
            return self._work_plan(world)
        player = world.player
        if not player.hidden:
            self._leave_first = False
        if player.hidden:                                 # leave cover only when it is safe
            if self._leave_first or self._safe_time >= settings.AUTOPILOT_SAFE_TIME:
                if self._press_e():
                    return True
                self._fail(world)                         # E did not get us out: count it
            return False
        if self._nudge is not None:
            return self._edge_toward_loot(world)
        if self._step is None:
            if self._retry_wait > 0:
                self._retry_wait -= self._dt
                return False
            self._plan_and_walk(world)
            return False
        if world.walker.is_active:
            return False

        self._walking = False
        step, self._step = self._step, None
        if player_tile(world.tilemap, player) not in step.tiles:   # stuck, blocked or refused
            if step.kind == "loot":
                self._blacklist.add(step.name)
            self._fail(world)
            return False

        interaction = find_interaction(player, world.mission, world.tilemap)
        if step.kind == "go_to":
            self.stop(END_DONE, world, message=f"Made it to {self._label}!")
            return False
        if step.kind == "room":
            self._room_reached = True
            self._progress()
            self.events.append(f"Made it to {self._label}. Exploring!")
            return False
        if step.kind == "loot":
            if interaction is not None and interaction.kind == KIND_COLLECT:
                self._expect = (step.name, world.mission.collected_count)
                return True
            # "Arrived" means within a few pixels of the tile center; loot beside a corner
            # can be just out of reach from there. Edge a little closer first.
            self._nudge = (step, NUDGE_TIME)
            return self._edge_toward_loot(world)
        if step.kind == "exit":
            if interaction is not None and interaction.kind in (KIND_EXIT, KIND_COLLECT):
                if self._press_e():
                    return True
            self._fail(world)
        return False

    def _edge_toward_loot(self, world):
        """Steer toward the item (like the walker does) until E can collect it, briefly."""
        step, time_left = self._nudge
        player, mission = world.player, world.mission
        interaction = find_interaction(player, mission, world.tilemap)
        if interaction is not None and interaction.kind == KIND_COLLECT:
            self._nudge = None
            player.set_direction(0, 0)
            self._expect = (step.name, mission.collected_count)
            return True
        if time_left <= 0:
            self._nudge = None
            player.set_direction(0, 0)
            self._blacklist.add(step.name)
            self._fail(world)
            return False
        item = mission.get_item(step.name.split(":", 1)[1])
        size = world.tilemap.tile_size
        player.set_direction((item.x + 0.5) * size - player.x, (item.y + 0.5) * size - player.y)
        self._nudge = (step, time_left - self._dt)
        return False

    def _plan(self, world):
        """Choose the next step, or end the objective. Returns a Step or None."""
        objective, mission = self.objective, world.mission
        targets = build_targets(world.tilemap, mission)
        start = player_tile(world.tilemap, world.player)

        if objective.kind == OBJ_GO_TO:
            target, goal, status = resolve_target(objective.target, targets, world.tilemap, world.player)
            if status == PATH_ALREADY_THERE:
                self.stop(END_DONE, world, message=f"Made it to {self._label}!")
                return None
            if target is None or goal is None:
                self._fail(world, message="I can't find a way there any more.")
                return None
            return Step("go_to", objective.target, target.tiles, goal)

        if objective.kind == OBJ_HIDE_AND_WAIT:
            self._begin_evade(world, announce=False)
            return None

        if objective.kind == OBJ_ROOM_THEN_EXPLORE and not self._room_reached:
            room = targets[objective.room]
            if start in room.tiles or world.tilemap.room_id_at(*start) == objective.room.split(":", 1)[1]:
                self._room_reached = True
            else:
                goal, _ = self._best_tile(world, room.tiles, start, len(room.tiles))
                if goal is None:                          # maybe a guard is in the way: retry
                    self._fail(world, message=f"I can't find a way into {self._label}.")
                    return None
                return Step("room", objective.room, room.tiles, goal)

        wants_exit = (objective.kind == OBJ_ESCAPE or
                      (objective.kind == OBJ_COLLECT_AND_ESCAPE
                       and mission.collected_value >= self._goal_value))
        if wants_exit:
            return self._exit_step(world, targets, start)

        loot = self._best_loot(world, targets, start)
        if loot is not None:
            return loot
        if objective.kind == OBJ_COLLECT_AND_ESCAPE:
            if mission.requirement_met:
                return self._exit_step(world, targets, start)
            self.stop(END_GAVE_UP, world, message=(
                f"There's no loot left I can reach, and we're ${mission.shortfall:,} short."))
            return None
        self.stop(END_DONE, world, message="That's all the loot I can reach. Say 'escape' when you're ready!")
        return None

    def _exit_step(self, world, targets, start):
        if not world.mission.requirement_met:
            self.stop(END_GAVE_UP, world, message=(
                f"The exit won't let us out yet - we need ${world.mission.shortfall:,} more."))
            return None
        exit_target = targets["exit"]
        goal, _ = self._best_tile(world, exit_target.tiles, start, len(exit_target.tiles))
        if goal is None:                                  # maybe a guard is in the way: retry
            self._fail(world, message="I can't find a way to the exit.")
            return None
        return Step("exit", "exit", exit_target.tiles, goal)

    def _best_loot(self, world, targets, start, only=None):
        """The best remaining loot: high value, short walk, not under a guard's nose.
        `only`: if given, just these target names (a plan's collect_loot scope)."""
        mission, tilemap = world.mission, world.tilemap
        room_id = self.objective.room.split(":", 1)[1] if self.objective.room else None
        best, best_score = None, 0.0
        for target in targets.values():
            if target.kind != "loot" or target.name in self._blacklist or not target.tiles:
                continue
            if only is not None and target.name not in only:
                continue
            goal, cost = self._best_tile(world, target.tiles, start, 1)
            if goal is None:
                continue
            item = mission.get_item(target.name.split(":", 1)[1])
            score = item.value / (cost + 4.0)
            if tile_watched(world.guards, tilemap, goal):
                score *= 0.3
            if room_id is not None and tilemap.room_id_at(item.x, item.y) == room_id:
                score *= 1.5
            if best is None or score > best_score:
                best, best_score = Step("loot", target.name, target.tiles, goal), score
        return best

    # --- Step plans: exactly the given steps, in order, then stop ------------------------

    def _label_of(self, name):
        target = getattr(self, "_targets", {}).get(name)
        return target.label if target is not None else name

    def _step_text(self, step, present=True):
        """'Going to the Living Room...' (present) or 'go to the Living Room' (summary)."""
        if step.kind == STEP_LEAVE_HIDING:
            text = ("Leaving", "leave") [not present] + " the hiding spot"
        elif step.kind == STEP_GO_TO:
            text = ("Going", "go")[not present] + f" to {self._label_of(step.target)}"
        elif step.kind == STEP_GO_TO_EXIT:
            text = ("Heading", "head")[not present] + " to the exit"
        elif step.kind == STEP_ESCAPE:
            text = ("Escaping", "escape")[not present] + " through the exit"
        elif step.kind == STEP_WAIT:
            text = ("Waiting", "wait")[not present] + f" {step.seconds:g} seconds"
        elif step.kind == STEP_HIDE:
            where = "" if step.target == "nearest_hiding_spot" else f" ({self._label_of(step.target)})"
            text = ("Hiding", "hide")[not present] + where
        else:
            scope = step.scope
            amount = "the nearest loot" if scope == "nearest" else (
                f"{step.count} item(s)" if step.count else "the loot")
            where = "" if scope in ("all", "nearest") else (
                f" in {self._label_of(scope)}" if scope.startswith("room:") else "")
            if scope.startswith("loot:"):
                amount = self._label_of(scope)
            text = ("Collecting", "collect")[not present] + f" {amount}{where}"
        return text + ("..." if present else "")

    def _next_step(self):
        self._plan_index += 1
        self._plan_state = {}
        self._step = None
        self._nudge = None
        self._progress()

    def _skip_step(self, reason):
        self._plan_skipped.append(reason)
        self.events.append(f"Skipped: {reason}.")
        self._next_step()

    def _work_plan(self, world):
        if self._nudge is not None:
            return self._edge_toward_loot(world)
        if self._plan_index >= len(self._plan_steps):
            done = "Done - that's everything you asked."
            if self._plan_skipped:
                done += " Skipped: " + "; ".join(self._plan_skipped) + "."
            self.stop(END_DONE, world, message=done)
            return False
        step, state = self._plan_steps[self._plan_index], self._plan_state
        self._targets = build_targets(world.tilemap, world.mission)
        if not state.get("announced"):
            state["announced"] = True
            state["collected_at_start"] = world.mission.collected_count
            self.events.append(self._step_text(step))
        handler = {
            STEP_LEAVE_HIDING: self._plan_leave_hiding, STEP_GO_TO: self._plan_go_to,
            STEP_GO_TO_EXIT: self._plan_go_to, STEP_ESCAPE: self._plan_escape,
            STEP_COLLECT: self._plan_collect, STEP_HIDE: self._plan_hide, STEP_WAIT: self._plan_wait,
        }[step.kind]
        return handler(world, step, state)

    def _plan_walk(self, world, state, make_step):
        """Walk for a plan step. Returns 'walking', 'arrived' or 'failed' (after 3 tries)."""
        if self._step is None:
            if self._retry_wait > 0:
                self._retry_wait -= self._dt
                return "walking"
            step = make_step()
            if step == GUARD_BLOCKED:                         # only a guard is in the way: wait
                return self._wait_for_guard(state)
            if step is None or not self._walk_to(world, step):
                self._step = None
                state["fails"] = state.get("fails", 0) + 1
                self._retry_wait = RETRY_TIME
                return "failed" if state["fails"] >= 3 else "walking"
            return "walking"
        if world.walker.is_active:
            return "walking"
        self._walking = False
        step, self._step = self._step, None
        if player_tile(world.tilemap, world.player) in step.tiles:
            return "arrived"
        state["fails"] = state.get("fails", 0) + 1           # stuck or blocked: try again
        self._retry_wait = RETRY_TIME
        return "failed" if state["fails"] >= 3 else "walking"

    def _walk_step_to(self, world, name, kind="go_to"):
        """A Step toward a target name (room, exit, loot, hiding spot), GUARD_BLOCKED if the
        only routes pass a guard, or None if it can't be reached at all."""
        target = self._targets.get(name)
        if target is None or not target.tiles:
            return None
        goal, _ = self._best_tile(world, target.tiles, player_tile(world.tilemap, world.player),
                                  len(target.tiles))
        if goal is None:
            return GUARD_BLOCKED if self._reachable_ignoring_guards(world, target.tiles) else None
        return Step(kind, name, target.tiles, goal)

    def _reachable_ignoring_guards(self, world, tiles):
        """True if A* finds a way to any of these tiles when the guards are left out."""
        start = player_tile(world.tilemap, world.player)
        return any(route_cost(world.tilemap, start, tile) is not None
                   for tile in _nearest_first(tiles, start, settings.AUTOPILOT_CANDIDATES))

    def _wait_for_guard(self, state):
        """A guard stands in the only way: wait (not a failure), but no longer than PAUSE_MAX_WAIT.
        Returns 'walking' while waiting, or 'blocked' when it has waited too long."""
        if not state.get("blocked_note"):
            state["blocked_note"] = True
            self.events.append("Waiting for the guard to move...")
        state["blocked_for"] = state.get("blocked_for", 0.0) + RETRY_TIME
        self._retry_wait = RETRY_TIME
        return "blocked" if state["blocked_for"] >= settings.PAUSE_MAX_WAIT else "walking"

    def _plan_leave_hiding(self, world, step, state):
        if not world.player.hidden:
            self._next_step()
            return False
        state["presses"] = state.get("presses", 0) + 1
        if state["presses"] > MAX_E_PRESSES:
            self._skip_step("couldn't leave the hiding spot")
            return False
        return True                                           # E leaves hiding first (E priority)

    def _plan_go_to(self, world, step, state):
        name = "exit" if step.kind == STEP_GO_TO_EXIT else step.target
        result = self._plan_walk(world, state, lambda: self._walk_step_to(world, name))
        if result == "arrived":
            self._next_step()
        elif result == "failed":
            self._skip_step(f"couldn't reach {self._label_of(name)}")
        elif result == "blocked":
            self._skip_step(f"going to {self._label_of(name)} (a guard blocked the way too long)")
        return False

    def _plan_escape(self, world, step, state):
        mission = world.mission
        if not mission.requirement_met:
            self._skip_step(f"escaping - we need ${mission.shortfall:,} more loot first")
            return False
        if state.get("at_exit"):
            interaction = find_interaction(world.player, mission, world.tilemap)
            if interaction is not None and interaction.kind == KIND_EXIT and self._press_e():
                return True                                   # update() ends it as complete
            self._skip_step("couldn't use the exit")
            return False
        result = self._plan_walk(world, state, lambda: self._walk_step_to(world, "exit", "exit"))
        if result == "arrived":
            state["at_exit"] = True
        elif result == "failed":
            self._skip_step("couldn't reach the exit")
        elif result == "blocked":
            self._skip_step("escaping (a guard blocked the way too long)")
        return False

    def _scope_names(self, world, scope):
        """Target names of the remaining loot a collect_loot scope covers."""
        loot = [t for t in self._targets.values() if t.kind == "loot"]
        if scope.startswith("room:"):
            room_id = scope.split(":", 1)[1]
            return {t.name for t in loot
                    if world.tilemap.room_id_at(*_item_tile(world.mission, t.name)) == room_id}
        if scope.startswith("loot:"):
            return {t.name for t in loot if t.name == scope}
        return {t.name for t in loot}                        # "all" and "nearest"

    def _plan_collect(self, world, step, state):
        mission = world.mission
        wanted = 1 if step.scope == "nearest" else step.count
        collected = mission.collected_count - state["collected_at_start"]
        names = self._scope_names(world, step.scope) - self._blacklist
        if (wanted is not None and collected >= wanted) or not names:
            missed = len(self._scope_names(world, step.scope) & self._blacklist)
            if missed:
                self._plan_skipped.append(f"{missed} item(s) I couldn't reach")
            self._next_step()
            return False
        if self._step is None:
            if self._retry_wait > 0:
                self._retry_wait -= self._dt
                return False
            start = player_tile(world.tilemap, world.player)
            if step.scope == "nearest":
                target, goal, _ = resolve_target("nearest_loot", self._targets, world.tilemap, world.player)
                loot = None if goal is None else Step("loot", target.name, target.tiles, goal)
            else:
                loot = self._best_loot(world, self._targets, start, only=names)
            if loot is None:                                  # nothing in scope can be reached ...
                blocked_only_by_guards = any(
                    self._reachable_ignoring_guards(world, self._targets[name].tiles)
                    for name in names if name in self._targets)
                if blocked_only_by_guards and self._wait_for_guard(state) == "walking":
                    return False                              # ... right now: wait for the guard
                self._blacklist |= names
                return False
            if not self._walk_to(world, loot):
                self._blacklist.add(loot.name)
                self._step = None
            return False
        if world.walker.is_active:
            return False
        self._walking = False
        loot, self._step = self._step, None
        if player_tile(world.tilemap, world.player) not in loot.tiles:
            self._blacklist.add(loot.name)
            return False
        interaction = find_interaction(world.player, mission, world.tilemap)
        if interaction is not None and interaction.kind == KIND_COLLECT:
            self._expect = (loot.name, mission.collected_count)
            return True
        self._nudge = (loot, NUDGE_TIME)
        return self._edge_toward_loot(world)

    def _hiding_spot_for(self, world, target_name):
        """The cheapest reachable hiding spot for a hide step's target, as a Step, or a reason."""
        tilemap, mission = world.tilemap, world.mission
        spots = [t for t in self._targets.values() if t.kind == "hiding_spot" and t.tiles]
        if target_name.startswith("hiding_spot:"):
            spots = [t for t in spots if t.name == target_name]
        elif target_name.startswith("room:"):
            room_id = target_name.split(":", 1)[1]
            spots = [t for t in spots if tilemap.room_id_at(*t.tiles[0]) == room_id]
        if not spots:
            return None, f"hiding in {self._label_of(target_name)} (no hiding spot there)"
        # E grabs loot before it hides, so a spot with loot in reach would collect it:
        # skip those spots rather than take loot you didn't ask for.
        size, reach = tilemap.tile_size, settings.INTERACT_RANGE
        free = [t for t in spots if not any(
            math.hypot((item.x - t.tiles[0][0]) * size, (item.y - t.tiles[0][1]) * size) <= reach + size / 2
            for item in mission.remaining_loot)]
        if not free:
            return None, "hiding there (the only spot has loot in reach, and E would grab it)"
        start = player_tile(tilemap, world.player)
        best, best_cost = None, None
        for spot in free:
            cost = route_cost(tilemap, start, spot.tiles[0], world.guards)
            if cost is not None and (best_cost is None or cost < best_cost):
                best, best_cost = Step("hide", spot.name, spot.tiles, spot.tiles[0]), cost
        return (best, None) if best is not None else (None, "hiding (couldn't reach a hiding spot)")

    def _plan_hide(self, world, step, state):
        if world.player.hidden and state.get("pressed"):
            self._next_step()                                 # hidden: stay hidden, carry on
            return False
        if state.get("at_spot"):
            state["presses"] = state.get("presses", 0) + 1
            interaction = find_interaction(world.player, world.mission, world.tilemap)
            if state["presses"] <= MAX_E_PRESSES and interaction is not None and interaction.kind == KIND_HIDE:
                state["pressed"] = True
                return True
            self._skip_step("hiding (E didn't work at that spot)")
            return False
        if "spot" not in state:
            spot, reason = self._hiding_spot_for(world, step.target)
            if spot is None:
                self._skip_step(reason)
                return False
            state["spot"] = spot
        result = self._plan_walk(world, state, lambda: state["spot"])
        if result == "arrived":
            state["at_spot"] = True
        elif result == "failed":
            self._skip_step("hiding (couldn't reach the hiding spot)")
        return False

    def _plan_wait(self, world, step, state):
        state["left"] = state.get("left", step.seconds) - self._dt
        if state["left"] <= 0:
            self._next_step()
        return False

    # --- Danger: pause, hide, wait, resume (Phase 10) ------------------------------------

    # The parts of a plan step's bookkeeping that only describe the walk in progress.
    # A pause forgets them (the path is re-planned from wherever Chico is when he
    # resumes) but keeps the step's progress, e.g. how many items it had collected.
    WALK_ONLY_KEYS = ("fails", "spot", "at_spot", "at_exit", "presses", "pressed",
                      "blocked_for", "blocked_note")

    def _pause(self, world):
        """A threat interrupts the current step. The step is NOT skipped: the plan keeps its
        place (_plan_index) and the step's progress (_plan_state); only the walk is dropped."""
        self._interruptions += 1
        if self._interruptions > settings.PAUSE_MAX_INTERRUPTIONS:
            self.stop(END_GAVE_UP, world, message="Guards kept coming back - giving up.")
            return
        self._pause_time = 0.0
        self._in_pause = True
        for key in self.WALK_ONLY_KEYS:
            self._plan_state.pop(key, None)
        self._retry_wait = 0.0

    def _spot_has_loot_in_reach(self, world, tile):
        """True if E at this hiding spot would grab loot instead of hiding (E priority)."""
        size, reach = world.tilemap.tile_size, settings.INTERACT_RANGE
        return any(math.hypot((item.x - tile[0]) * size, (item.y - tile[1]) * size) <= reach + size / 2
                   for item in world.mission.remaining_loot)

    def _begin_evade(self, world, announce, same_pause=False):
        """Get out of sight. same_pause=True: cover failed during an ongoing pause; that is
        already limited by PAUSE_MAX_WAIT, so it does not count as another evasion."""
        if not same_pause:
            self._evades += 1
        if self._evades > settings.AUTOPILOT_MAX_EVADES:
            self.stop(END_GAVE_UP, world,
                      message="It's too hot in here - I keep getting cornered. You take over!")
            return
        self._step = None
        self._nudge = None
        if world.player.hidden:
            self._set_mode(MODE_HIDE_WAIT)
            return
        # Chased by a guard that can see him: hiding in its view would fail (hiding is cover,
        # not invisibility). First break line of sight with the step-out-of-sight search,
        # then hide (see _evade). No such tile (a dead end): carry on as below.
        chasers = chasers_in_view(world.guards)
        if chasers:
            escape = self._choose_refuge(world, allow_hiding=False, unseen_from=chaser_points(chasers))
            self._los_retry = RECHECK_TIME                # don't search again every frame (dead ends)
            if escape is not None and self._walk_to(world, escape):
                self._set_mode(MODE_EVADE)
                self._breaking_los = True
                if announce:
                    self.events.append("Guard chasing! Breaking line of sight...")
                return
        # The nearest safe hiding spot that the threatening guards can't see from where they
        # are or where they are heading; if there is none, any unwatched one (as before);
        # if none can be reached, an unseen tile nearby.
        points = threat_points(world.guards, world.tilemap, world.player)
        refuge = self._choose_refuge(world, unseen_from=points)       # spot, else unseen tile
        if refuge is None:                                            # nothing near: a safe spot further away
            refuge = self._choose_refuge(world, unseen_from=points,
                                         max_cost=settings.AUTOPILOT_REFUGE_FAR_COST)
        if refuge is None:
            refuge = self._choose_refuge(world)                       # as before
        if refuge is not None and self._walk_to(world, refuge):
            self._set_mode(MODE_EVADE)
            self._refuge_picks = 0
            if announce:
                self.events.append("Guard! Hiding..." if refuge.kind == "hide" else
                                   "Guard! Stepping out of sight...")
            elif self.objective.kind == OBJ_HIDE_AND_WAIT:
                self.events.append("Finding a hiding spot...")
            return
        self._step = None
        self._set_mode(MODE_LIE_LOW)
        if announce:
            self.events.append("Nowhere to hide - keeping still and hoping!")

    def _choose_refuge(self, world, allow_hiding=True, unseen_from=(),
                       max_cost=settings.AUTOPILOT_REFUGE_MAX_COST):
        """The cheapest unwatched hiding spot, else an unseen tile near the thief, else None.
        Spots with loot in reach are skipped (E would collect instead of hiding).
        allow_hiding=False skips the hiding spots and only steps out of sight.
        unseen_from: points (x, y) that must have NO line of sight to the chosen tile."""
        tilemap, guards = world.tilemap, world.guards
        size = tilemap.tile_size

        def seen(tile):
            x, y = (tile[0] + 0.5) * size, (tile[1] + 0.5) * size
            return any(line_of_sight(tilemap, px, py, x, y) for px, py in unseen_from)
        start = player_tile(tilemap, world.player)
        targets = build_targets(tilemap, world.mission)

        best, best_cost = None, None
        for target in targets.values():
            if not allow_hiding:
                break
            if target.kind != "hiding_spot" or not target.tiles:
                continue
            tile = target.tiles[0]
            if tile_watched(guards, tilemap, tile) or self._spot_has_loot_in_reach(world, tile)                     or seen(tile):
                continue
            cost = route_cost(tilemap, start, tile, guards)
            if cost is None or cost > max_cost:
                continue
            if best_cost is None or cost < best_cost:
                best, best_cost = Step("hide", target.name, target.tiles, tile), cost
        if best is not None:
            return best

        guard_tiles = [(guard.x / size, guard.y / size) for guard in guards]
        radius = settings.AUTOPILOT_FLEE_RADIUS
        candidates = []
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                tile = (start[0] + dx, start[1] + dy)
                if (dx, dy) == (0, 0) or not tilemap.is_walkable(*tile):
                    continue
                if tile_watched(guards, tilemap, tile) or seen(tile):
                    continue
                away = min((math.hypot(tile[0] + 0.5 - gx, tile[1] + 0.5 - gy)
                            for gx, gy in guard_tiles), default=radius)
                candidates.append((-away + 0.3 * math.hypot(dx, dy), tile))
        candidates.sort()
        for _, tile in candidates[:settings.AUTOPILOT_CANDIDATES * 2]:
            if route_cost(tilemap, start, tile, guards) is not None:
                return Step("flee", "flee", (tile,), tile)
        return None

    def _evade(self, world):
        # A guard started chasing (in view) while Chico was on his way to cover: hiding in
        # its view would fail, so break line of sight first. Retried once a second at most.
        self._los_retry -= self._dt
        if not self._breaking_los and self._los_retry <= 0 and chasers_in_view(world.guards):
            self._begin_evade(world, announce=True, same_pause=True)
            return False
        if world.walker.is_active:
            self._recheck += self._dt
            if self._recheck >= RECHECK_TIME and self._step is not None and not self._breaking_los:
                self._recheck = 0.0
                if tile_watched(world.guards, world.tilemap, self._step.goal) and self._refuge_picks < 3:
                    self._refuge_picks += 1
                    refuge = self._choose_refuge(world)
                    if refuge is not None:
                        self._walk_to(world, refuge)
            return False

        self._walking = False
        if self._breaking_los:                            # out of the chaser's sight: now hide
            self._breaking_los = False                    # where it can't see from where it's heading
            spot = self._choose_refuge(world, unseen_from=chaser_points(world.guards))
            if spot is not None and spot.kind == "hide" and self._walk_to(world, spot):
                self.events.append("Guard! Hiding...")
                return False
        step = self._step
        here = player_tile(world.tilemap, world.player)
        if step is not None and step.kind == "hide" and here in step.tiles:
            if world.player.hidden:
                self._step = None
                self._set_mode(MODE_HIDE_WAIT)
                self.events.append("Waiting...")
                return False
            interaction = find_interaction(world.player, world.mission, world.tilemap)
            if interaction is not None and interaction.kind in (KIND_HIDE, KIND_COLLECT):
                if self._press_e():
                    return True
        self._step = None
        self._set_mode(MODE_LIE_LOW)
        self.events.append("Waiting...")
        return False

    def _hide_wait(self, world):
        player = world.player
        if not player.hidden:                             # cover was left: plan again
            self._set_mode(MODE_WORK)
            return False
        seen = any(guard.sees_target for guard in world.guards)
        self._seen_hidden = self._seen_hidden + self._dt if seen else 0.0
        if self._seen_hidden > 0.4:                       # cover isn't working: get out, then evade
            self._seen_hidden = 0.0
            self._set_mode(MODE_WORK)
            return self._press_e()

        hide_and_wait = self.objective.kind == OBJ_HIDE_AND_WAIT
        minimum = MIN_HIDE_TIME if hide_and_wait else 0.0
        safe = self._safe_time >= settings.AUTOPILOT_CLEAR_TIME and self._mode_time >= minimum
        if hide_and_wait and (safe or self._mode_time >= settings.AUTOPILOT_MAX_HIDE_TIME):
            self.stop(END_DONE, world, message="Coast is clear! Press E when you want to come out.")
            return False
        if safe:                                          # (no "carry on anyway": PAUSE_MAX_WAIT gives up)
            self.events.append("Clear - resuming...")
            self._pause_time = 0.0
            self._in_pause = False
            self._set_mode(MODE_WORK)
            return self._press_e()                        # leave the hiding spot, resume the step
        return False

    def _lie_low(self, world, threat):
        if self._safe_time >= settings.AUTOPILOT_CLEAR_TIME:
            if self.objective.kind == OBJ_HIDE_AND_WAIT:
                self.stop(END_DONE, world, message="Couldn't hide, but the coast is clear now.")
                return False
            self.events.append("Clear - resuming...")
            self._pause_time = 0.0
            self._in_pause = False
            self._set_mode(MODE_WORK)
            return False
        seen_now = any(guard.sees_target for guard in world.guards)
        if threat and (self._mode_time >= settings.AUTOPILOT_LIE_LOW_TIME
                       or (seen_now and self._mode_time >= 0.5)):
            self._begin_evade(world, announce=True, same_pause=self._in_pause)
        return False
