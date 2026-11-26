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
    REFUSE_HIDDEN,
    REFUSE_MANUAL,
    REFUSE_UNKNOWN_TARGET,
    execute_move,
    resolve_target,
)
from game.chico_context import build_targets, player_tile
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
NUDGE_TIME = 0.5        # seconds to step toward loot that is just out of reach after arriving


@dataclass(frozen=True)
class Objective:
    """What Chico is working on. Only names from fixed lists, never coordinates."""

    kind: str
    min_value: int = 0           # collect_and_escape
    room: str | None = None      # room_then_explore: a "room:<id>" target name
    target: str | None = None    # go_to: any allowed target name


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
    """True if this guard sees the thief, is still alerted, or is close and about to see."""
    if guard.sees_target or guard.is_spotting:
        return True
    reach = settings.AUTOPILOT_DANGER_TILES * tilemap.tile_size
    if math.hypot(guard.x - player.x, guard.y - player.y) > reach:
        return False
    fov = math.radians(guard.vision_angle + 2 * settings.AUTOPILOT_DANGER_MARGIN)
    return (point_in_cone(guard.x, guard.y, guard.facing_angle, fov, reach, player.x, player.y)
            and line_of_sight(tilemap, guard.x, guard.y, player.x, player.y))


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
        if objective.kind not in OBJECTIVES:
            return StartResult(False, "I don't know that plan.")
        if mission.is_over:
            return StartResult(False, REFUSAL_MESSAGES[REFUSE_COMPLETE])
        if player.hidden:
            return StartResult(False, REFUSAL_MESSAGES[REFUSE_HIDDEN])
        if manual_input:
            return StartResult(False, REFUSAL_MESSAGES[REFUSE_MANUAL])
        targets = build_targets(world.tilemap, mission)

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
        self._plan_and_walk(world)
        if not self.active:                               # nothing to do: it ended at once
            return StartResult(False, self.events.pop() if self.events else "Nothing to do.")
        return StartResult(True, f"New plan: {self.describe()}{extra}. Watch me work!")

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
        threat = any(guard_threatens(guard, world.tilemap, player) for guard in world.guards)
        self._safe_time = 0.0 if threat else self._safe_time + delta_time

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
            self._begin_evade(world, announce=True)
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
        player = world.player
        if player.hidden:                                 # leave cover only when it is safe
            if self._safe_time >= settings.AUTOPILOT_SAFE_TIME:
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

    def _best_loot(self, world, targets, start):
        """The best remaining loot: high value, short walk, not under a guard's nose."""
        mission, tilemap = world.mission, world.tilemap
        room_id = self.objective.room.split(":", 1)[1] if self.objective.room else None
        best, best_score = None, 0.0
        for target in targets.values():
            if target.kind != "loot" or target.name in self._blacklist or not target.tiles:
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

    # --- Danger: evade, hide, wait, resume -----------------------------------------------

    def _begin_evade(self, world, announce):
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
        refuge = self._choose_refuge(world)
        if refuge is not None and self._walk_to(world, refuge):
            self._set_mode(MODE_EVADE)
            self._refuge_picks = 0
            if announce:
                self.events.append("Flashlight! Ducking out of sight.")
            elif self.objective.kind == OBJ_HIDE_AND_WAIT:
                self.events.append("Finding a hiding spot...")
            return
        self._step = None
        self._set_mode(MODE_LIE_LOW)
        if announce:
            self.events.append("Nowhere to hide - keeping still and hoping!")

    def _choose_refuge(self, world):
        """The cheapest unwatched hiding spot, else an unseen tile near the thief, else None."""
        tilemap, guards = world.tilemap, world.guards
        start = player_tile(tilemap, world.player)
        targets = build_targets(tilemap, world.mission)

        best, best_cost = None, None
        for target in targets.values():
            if target.kind != "hiding_spot" or not target.tiles:
                continue
            tile = target.tiles[0]
            if tile_watched(guards, tilemap, tile):
                continue
            cost = route_cost(tilemap, start, tile, guards)
            if cost is None or cost > settings.AUTOPILOT_REFUGE_MAX_COST:
                continue
            if best_cost is None or cost < best_cost:
                best, best_cost = Step("hide", target.name, target.tiles, tile), cost
        if best is not None:
            return best

        size = tilemap.tile_size
        guard_tiles = [(guard.x / size, guard.y / size) for guard in guards]
        radius = settings.AUTOPILOT_FLEE_RADIUS
        candidates = []
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                tile = (start[0] + dx, start[1] + dy)
                if (dx, dy) == (0, 0) or not tilemap.is_walkable(*tile):
                    continue
                if tile_watched(guards, tilemap, tile):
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
        if world.walker.is_active:
            self._recheck += self._dt
            if self._recheck >= RECHECK_TIME and self._step is not None:
                self._recheck = 0.0
                if tile_watched(world.guards, world.tilemap, self._step.goal) and self._refuge_picks < 3:
                    self._refuge_picks += 1
                    refuge = self._choose_refuge(world)
                    if refuge is not None:
                        self._walk_to(world, refuge)
            return False

        self._walking = False
        step = self._step
        here = player_tile(world.tilemap, world.player)
        if step is not None and step.kind == "hide" and here in step.tiles:
            if world.player.hidden:
                self._step = None
                self._set_mode(MODE_HIDE_WAIT)
                self.events.append("Hidden. Waiting for the coast to clear...")
                return False
            interaction = find_interaction(world.player, world.mission, world.tilemap)
            if interaction is not None and interaction.kind in (KIND_HIDE, KIND_COLLECT):
                if self._press_e():
                    return True
        self._step = None
        self._set_mode(MODE_LIE_LOW)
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

        minimum = MIN_HIDE_TIME if self.objective.kind == OBJ_HIDE_AND_WAIT else 0.0
        safe = self._safe_time >= settings.AUTOPILOT_SAFE_TIME and self._mode_time >= minimum
        if safe or self._mode_time >= settings.AUTOPILOT_MAX_HIDE_TIME:
            if self.objective.kind == OBJ_HIDE_AND_WAIT:
                self.stop(END_DONE, world, message="Coast is clear! Press E when you want to come out.")
                return False
            self.events.append("Coast is clear - back to work." if safe else
                               "Waited long enough - back to work.")
            self._set_mode(MODE_WORK)
            return self._press_e()                        # leave the hiding spot
        return False

    def _lie_low(self, world, threat):
        if self._safe_time >= settings.AUTOPILOT_SAFE_TIME:
            if self.objective.kind == OBJ_HIDE_AND_WAIT:
                self.stop(END_DONE, world, message="Couldn't hide, but the coast is clear now.")
                return False
            self.events.append("All clear - back to it.")
            self._set_mode(MODE_WORK)
            return False
        seen_now = any(guard.sees_target for guard in world.guards)
        if threat and (self._mode_time >= settings.AUTOPILOT_LIE_LOW_TIME
                       or (seen_now and self._mode_time >= 0.5)):
            self._begin_evade(world, announce=True)
        return False
