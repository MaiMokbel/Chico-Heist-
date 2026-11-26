"""Chico's actions: read his structured reply, check it, and carry it out. Phase 7.

The rule: Chico (Gemini, or the offline commands) only SUGGESTS. This file,
running on the main thread, decides.

    1. parse_reply()   turns Chico's JSON text into a ChicoReply, or refuses it.
                       Only three actions exist: CHAT, GIVE_ADVICE and MOVE_TO.
                       One action per reply. MOVE_TO must name a target from
                       the allowed list (chico_context.py); coordinates are
                       never accepted.
    2. execute_move()  re-checks the game rules (hidden, mission over, spotted,
                       keys held), turns the target name into real tiles, finds
                       the closest reachable one with the Phase 6 A* search,
                       and starts the walk with AutoWalker.start() - exactly
                       what a mouse click does. Player.update() then moves the
                       thief with the normal speed and collision rules.

Nothing here runs code from a reply, moves the player directly or edits
game objects other than starting a normal walk.
"""

import json
from dataclasses import dataclass

from game import settings
from game.autowalk import CLICK_STARTED
from game.chico_context import NEAREST_HIDING_SPOT, NEAREST_LOOT, player_tile
from game.pathfinding import PATH_ALREADY_THERE, find_path

ACTION_CHAT = "CHAT"
ACTION_ADVICE = "GIVE_ADVICE"
ACTION_MOVE = "MOVE_TO"
ACTION_OBJECTIVE = "SET_OBJECTIVE"     # start an ongoing objective (see chico_autopilot.py)
ACTION_STOP = "STOP"                   # end the current objective
ACTIONS = (ACTION_CHAT, ACTION_ADVICE, ACTION_MOVE, ACTION_OBJECTIVE, ACTION_STOP)

MAX_MIN_VALUE = 1_000_000              # a sanity limit for "collect at least $X"

# Keys that would smuggle in a position. A reply containing any of them is refused.
FORBIDDEN_KEYS = {"x", "y", "tile", "tiles", "position", "coordinates", "coords", "path", "route"}

# Why a move was not started.
MOVE_STARTED = "started"
REFUSE_COMPLETE = "complete"
REFUSE_HIDDEN = "hidden"
REFUSE_SPOTTED = "spotted"
REFUSE_MANUAL = "manual"
REFUSE_UNKNOWN_TARGET = "unknown_target"
REFUSE_UNREACHABLE = "unreachable"
REFUSE_ALREADY_THERE = "already_there"
REFUSE_STALE = "stale"

REFUSAL_MESSAGES = {
    REFUSE_COMPLETE: "The heist is over - there's nowhere left to sneak to!",
    REFUSE_HIDDEN: "You're hiding! Press E to come out first, then ask me again.",
    REFUSE_SPOTTED: "A guard has eyes on you! Move yourself - I won't walk you into trouble.",
    REFUSE_MANUAL: "You're steering yourself right now, so I'll keep my hands off.",
    REFUSE_UNKNOWN_TARGET: "I don't know that place. Try a room name, the exit, loot or a hiding spot.",
    REFUSE_UNREACHABLE: "I can't find a safe way there from here.",
    REFUSE_ALREADY_THERE: "You're already there, boss!",
    REFUSE_STALE: "Things changed while I was thinking - ask me again.",
}

# Which kind of target each alias picks from.
ALIAS_KINDS = {NEAREST_HIDING_SPOT: "hiding_spot", NEAREST_LOOT: "loot"}


@dataclass(frozen=True)
class ChicoReply:
    """One checked reply from Chico. `target` is only set for MOVE_TO;
    `objective`, `min_value` and `room` only for SET_OBJECTIVE."""

    action: str
    say: str
    target: str | None = None
    objective: str | None = None
    min_value: int = 0
    room: str | None = None


@dataclass(frozen=True)
class MoveResult:
    """What happened when the game tried to carry out a MOVE_TO."""

    outcome: str             # MOVE_STARTED or one of the REFUSE_* codes
    label: str = ""          # e.g. "the Kitchen", when known

    @property
    def started(self):
        return self.outcome == MOVE_STARTED

    @property
    def message(self):
        if self.started:
            return f"Heading to {self.label}. Press any movement key to take over."
        return REFUSAL_MESSAGES.get(self.outcome, "I can't do that.")


# --- 1. Parsing ---------------------------------------------------------------------

def _clean_text(text):
    """One line of printable text, cut to a sensible length."""
    text = " ".join(str(text).split())                       # newlines/tabs -> single spaces
    text = "".join(ch for ch in text if ch.isprintable())
    if len(text) > settings.CHICO_MAX_SAY_CHARS:
        text = text[:settings.CHICO_MAX_SAY_CHARS - 3].rstrip() + "..."
    return text


def _strip_code_fence(text):
    """Accept ```json ... ``` around the JSON, which models sometimes add."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:]
    return text.strip()


def parse_reply(text, allowed_targets, objectives=()):
    """Return (ChicoReply, None) for a valid reply, or (None, reason) if refused.

    `objectives` are the objective names SET_OBJECTIVE may use; with none
    given, SET_OBJECTIVE is refused.
    """
    try:
        data = json.loads(_strip_code_fence(str(text)))
    except (ValueError, TypeError):
        return None, "not JSON"
    if not isinstance(data, dict):
        return None, "not a single JSON object (only one action per reply)"
    if FORBIDDEN_KEYS & {str(key).lower() for key in data}:
        return None, "contains coordinates"

    action = data.get("action")
    if not isinstance(action, str) or action.strip().upper() not in ACTIONS:
        return None, "unknown action"
    action = action.strip().upper()

    say = data.get("say", "")
    if not isinstance(say, str):
        return None, "'say' is not text"
    say = _clean_text(say)

    if action == ACTION_OBJECTIVE:
        return _parse_objective(data, say, allowed_targets, objectives)

    if action != ACTION_MOVE:
        if not say:
            return None, "empty message"
        return ChicoReply(action, say), None

    target = data.get("target")
    if not isinstance(target, str) or target.strip() not in allowed_targets:
        return None, "unknown target"
    return ChicoReply(action, say, target.strip()), None


def _parse_objective(data, say, allowed_targets, objectives):
    """Check a SET_OBJECTIVE reply: a known objective name plus simple, checked settings."""
    objective = data.get("objective")
    if not isinstance(objective, str) or objective.strip().lower() not in objectives:
        return None, "unknown objective"
    objective = objective.strip().lower()

    min_value = data.get("min_value", 0)
    if min_value is None:
        min_value = 0
    if isinstance(min_value, bool) or not isinstance(min_value, (int, float)):
        return None, "min_value is not a number"
    if not 0 <= min_value <= MAX_MIN_VALUE:
        return None, "min_value out of range"

    room = data.get("room")
    if objective == "room_then_explore":
        if not isinstance(room, str) or not room.strip().startswith("room:") \
                or room.strip() not in allowed_targets:
            return None, "unknown room"
        room = room.strip()
    else:
        room = None
    return ChicoReply(ACTION_OBJECTIVE, say, objective=objective,
                      min_value=int(round(min_value)), room=room), None


# --- 2. Carrying out a move ---------------------------------------------------------

def resolve_target(name, targets, tilemap, player):
    """Turn a target name into (Target, goal tile, path status) using real map data.

    Aliases pick the target whose closest tile has the SHORTEST walking route.
    Returns (None, None, None) if the name is unknown, and (target, None, None)
    if no tile of it can be reached.
    """
    if name in ALIAS_KINDS:
        candidates = [t for t in targets.values() if t.kind == ALIAS_KINDS[name]]
    elif name in targets:
        candidates = [targets[name]]
    else:
        return None, None, None
    if not candidates:
        return None, None, None

    start = player_tile(tilemap, player)
    best = (candidates[0], None, None, float("inf"))
    for target in candidates:
        for tile in target.tiles:
            result = find_path(tilemap, start, tile)
            if result.status == PATH_ALREADY_THERE:
                return target, tile, PATH_ALREADY_THERE
            if result.found and result.cost < best[3]:
                best = (target, tile, result.status, result.cost)
    return best[0], best[1], best[2]


def check_rules(player, guards, mission, manual_input):
    """The game rules a Chico move must pass right now. Returns a REFUSE_* code or None."""
    if mission.is_complete:
        return REFUSE_COMPLETE
    if player.hidden:
        return REFUSE_HIDDEN
    if any(guard.is_spotting for guard in guards):
        return REFUSE_SPOTTED
    if manual_input:
        return REFUSE_MANUAL
    return None


def execute_move(target_name, *, tilemap, player, guards, mission, walker, targets,
                 manual_input=False):
    """Validate and start a MOVE_TO through Phase 6's AutoWalker. Returns a MoveResult."""
    problem = check_rules(player, guards, mission, manual_input)
    if problem:
        return MoveResult(problem)

    target, goal, status = resolve_target(target_name, targets, tilemap, player)
    if target is None:
        return MoveResult(REFUSE_UNKNOWN_TARGET)
    if status == PATH_ALREADY_THERE:
        return MoveResult(REFUSE_ALREADY_THERE, target.label)
    if goal is None:
        return MoveResult(REFUSE_UNREACHABLE, target.label)

    # Exactly what a mouse click on that tile does (A*, walls, furniture, collision).
    tile = tilemap.tile_size
    outcome = walker.start(tilemap, player, (goal[0] + 0.5) * tile, (goal[1] + 0.5) * tile)
    if outcome != CLICK_STARTED:
        return MoveResult(REFUSE_UNREACHABLE, target.label)
    return MoveResult(MOVE_STARTED, target.label)
