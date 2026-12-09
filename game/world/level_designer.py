"""Asks Gemini to design a level ("Generated Level", Stage 2).

    generator = LevelGenerator.from_environment()
    generator.start()                    # a daemon thread does the work
    ...every frame...
    result = generator.take_result()     # None while busy, then (Level or None, message)

What happens on the thread (generate_level):
  1. OUR code makes a random room layout (room_layout.random_layout): exact room
     rectangles and doors, because Gemini is bad at exact geometry.
  2. Gemini gets a fixed system instruction and a random request (theme, guard
     count, feel, seed) with that layout as a list and an ASCII map. It only fills
     the rooms in: each room's kind, furniture, loot, guards, hiding spots, ...
  3. merge_design() puts Gemini's answer on our layout (the full design format of
     generated_level.py), level_repair.repair_design() fixes small mistakes in code,
     and level_validator.validate_design() checks the rest. If something is still
     wrong, Gemini gets its JSON back with the map and the problems, one per line,
     and tries again (at most settings.LEVEL_GEN_ATTEMPTS tries in total).
  4. A good design is saved to generated_levels/ and built into a Level.
     If every try fails (or there is no key, no internet, a timeout, ...), the
     newest saved design is used instead; if there is none, there is no level.

Every list and number in the prompt and the schema comes from the constants in
generated_level.py, so the prompt, the schema and the checker always agree.

The model is LEVEL_GEN_MODEL (environment or .env) if set, else Chico's GEMINI_MODEL.

Try it with your own key (prints each attempt's errors, never the key):
    python -m game.world.level_designer --try
"""

import copy
import json
import logging
import os
import queue
import random
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from game import settings
from game.gemini_client import (
    ERROR_API,
    ERROR_BAD_RESPONSE,
    ERROR_MISSING_KEY,
    ERROR_MODEL_NOT_FOUND,
    ERROR_OFFLINE,
    ERROR_RATE_LIMITED,
    ERROR_TIMEOUT,
    ENV_FILE,
    GeminiResult,
    ask_gemini,
    load_config,
    normalize_model,
    read_env_file,
    send_request,
)
from game.world import generated_level as gen
from game.world.level_repair import repair_design
from game.world.room_layout import ascii_map, random_layout
from game.world.level_validator import validate_design

logger = logging.getLogger(__name__)

THEMES = (
    "a museum at night", "a bank", "a mansion", "a hotel", "an art studio", "an office tower",
    "an old castle", "a jewellery shop", "a casino", "a movie star's villa", "a ski lodge",
    "a toy factory", "a science lab", "a theatre backstage",
)
FEELS = {
    "easy": "easy: slow guards, short simple patrols, plenty of hiding spots",
    "normal": "normal: a fair mix",
    "hard": "hard: faster guards, longer patrols that cover the loot, fewer hiding spots",
}
REQUIRED_SHARE = 0.55            # required_value is about this share of all the loot

# Short reasons for the player, one per gemini_client error code. (GeminiResult.message
# talks about Chico's radio and typing 'help', which would be wrong on a level screen.)
REASONS = {
    ERROR_MISSING_KEY: "no API key",
    ERROR_OFFLINE: "no internet connection",
    ERROR_TIMEOUT: "Gemini took too long",
    ERROR_RATE_LIMITED: "Gemini's request limit was reached",
    ERROR_API: "Gemini returned an error",
    ERROR_BAD_RESPONSE: "Gemini's reply was unreadable",
    ERROR_MODEL_NOT_FOUND: "the Gemini model isn't available",
}
# Trying again right away cannot help with these, so they end the generation at once.
STOP_ERRORS = (ERROR_MISSING_KEY, ERROR_MODEL_NOT_FOUND, ERROR_RATE_LIMITED)
# Temporary server errors: wait a little before the next attempt (2 s, then 4 s).
RETRY_STATUSES = (500, 502, 503, 504)
RETRY_WAITS = (2.0, 4.0)

FIX_HEADER = "Your level has these problems. Fix ONLY these and return the full corrected JSON:"
NOT_JSON_ERROR = "the reply was not one valid JSON object"
CANCELLED = "cancelled"

# A short example of the JSON SHAPE (not a full level), for a layout where room r1 is
# x 1..12, y 1..8 and room r2 is x 14..25, y 1..8.
EXAMPLE_SHAPE = {
    "name": "The Night Museum",
    "theme": "a museum at night",
    "required_value": 220,
    "rooms": [{"id": "r1", "kind": "lobby"}, {"id": "r2", "kind": "gallery"}],
    "furniture": [{"id": "gal_bench", "type": "bench", "room": "r2",
                   "x": 17, "y": 4, "width": 4, "height": 1}],
    "loot": [{"id": "gem_1", "type": "gem", "x": 18, "y": 4, "value": 400}],
    "guards": [{"id": "g_gallery", "waypoints": [[16, 2], [23, 2]], "ping_pong": True,
                "speed": 80, "wait_time": 1.0}],
    "hiding_spots": [{"furniture": "gal_bench"}],
    "start_room": "r1",
    "exit_room": "r1",
}


# --- The prompt and the schema ------------------------------------------------------------

def system_instruction():
    """The fixed instructions for Gemini, built from generated_level's constants."""
    solid_note = " and ".join(gen.NON_SOLID_FURNITURE)
    lines = [
        "You design levels for a top-down 2D stealth heist game. A thief sneaks through a "
        "building, collects loot, hides behind furniture from guards with flashlights, and "
        "leaves through the exit.",
        "Reply with ONE JSON object only, and no other text.",
        "",
        "THE MAP IS FIXED",
        f"- The map is {gen.MAP_WIDTH} x {gen.MAP_HEIGHT} tiles. (0,0) is the top-left tile; "
        "x grows to the right, y grows down.",
        "- Every request gives you the rooms (exact rectangles: x, y is the top-left floor tile), "
        "the doors and an ASCII map: '#' wall, '.' floor, 'D' door, 'F' solid furniture, '~' rug. "
        "Column numbers are above the map, row numbers on the left.",
        "- The rooms and doors are FIXED. Do NOT move, resize, add or remove rooms or doors.",
        '- "rooms" lists every given room once: {"id": "<the given id>", "kind": "<kind>"}. '
        "Try to use each kind only once.",
        f"- Room kinds: {', '.join(gen.ROOM_KINDS)}.",
        "- You choose: the level name, each room's kind, furniture, loot, guards, hiding spots, "
        "start_room, exit_room and required_value. Use the given room ids everywhere.",
        "",
        "FURNITURE",
        f"- Furniture types: {', '.join(gen.FURNITURE_TYPES)}.",
        '- Each piece has an id, a type, "room" (its room id), x, y, width and height, and lies '
        "fully inside its room.",
        f"- Only {solid_note} can be walked over; everything else blocks walking.",
        "- Don't block the room's middle paths or the floor in front of a door (the 'D' tiles).",
        "",
        "LOOT",
        f"- Loot types: {', '.join(gen.LOOT_TYPES)}. Every value is "
        f"{gen.MIN_LOOT_VALUE}..{gen.MAX_LOOT_VALUE}.",
        "- Loot sits on a piece of furniture or a floor tile that the thief can walk right next to.",
        f"- required_value is about {round(REQUIRED_SHARE * 100)}% of the total loot value "
        "(above 0 and never more than the total).",
        "",
        "GUARDS",
        f"- Use {gen.MIN_GUARDS} to {gen.MAX_GUARDS} guards. Each guard patrols INSIDE ONE ROOM.",
        '- "waypoints" is a list of at least 2 [x, y] floor tiles. The guard walks between them '
        "in STRAIGHT lines, which must not cross furniture. Keep waypoints at least 1 tile away "
        "from walls and solid furniture.",
        "- ping_pong true = walk to the end and back again; false = loop back to the first waypoint.",
        f"- speed is {gen.MIN_GUARD_SPEED}..{gen.MAX_GUARD_SPEED} (pixels per second) and "
        f"wait_time is {gen.MIN_WAIT_TIME}..{gen.MAX_WAIT_TIME} (seconds at each waypoint).",
        "",
        "HIDING SPOTS",
        f"- Use {gen.MIN_HIDING_SPOTS} to {gen.MAX_HIDING_SPOTS} hiding spots. Each names a solid "
        'piece of furniture by its id: {"furniture": "<furniture id>"}. The game picks the tile.',
        "",
        "START AND EXIT",
        "- start_room and exit_room are room ids. Make them the same room, and don't start any "
        "guard in it.",
        "",
        "The shape of the JSON (a short example, not a full level):",
        json.dumps(EXAMPLE_SHAPE),
    ]
    return "\n".join(lines)


def layout_text(rooms, connections, furniture=None):
    """The fixed layout for Gemini: every room's rectangle, every door, and the ASCII map."""
    rects = {room["id"]: gen.room_rect(room) for room in rooms}
    lines = ["Rooms (FIXED):"]
    for room in rooms:
        x, y, width, height = rects[room["id"]]
        lines.append(f"- {room['id']}: x={x} y={y} width={width} height={height} "
                     f"(floor x {x}..{x + width - 1}, y {y}..{y + height - 1})")
    lines.append("Doors (FIXED):")
    for a, b in connections:
        tiles = gen.door_tiles(rects[a], rects[b])
        lines.append(f"- {a} <-> {b}: door tiles " + ", ".join(f"({x},{y})" for x, y in tiles))
    lines += ["Map:", ascii_map(rooms, connections, furniture)]
    return "\n".join(lines)


def new_level_prompt(rng=None, layout=None):
    """The request for a brand-new level: the fixed layout (rooms, connections) plus a
    random theme, guard count, feel and seed. A random layout is made if none is given."""
    rng = rng or random.Random()
    rooms, connections = layout if layout is not None else random_layout(rng)
    theme = rng.choice(THEMES)
    guards = rng.randint(gen.MIN_GUARDS, gen.MAX_GUARDS)
    feel = rng.choice(list(FEELS))
    seed = rng.randint(1, 999_999)
    return (f"Design a new level. Theme: {theme}. Use exactly {guards} guards. "
            f"Feel: {FEELS[feel]}. Random seed: {seed}. Give the level a short name that fits "
            f"the theme.\n\n{layout_text(rooms, connections)}")


def fix_prompt(previous_text, errors, layout=None, furniture=None):
    """The request to repair the previous answer: its JSON, the map with its furniture
    (when there is a layout), then one problem per line."""
    text = "This is your previous level JSON:\n" + previous_text.strip() + "\n\n"
    if layout is not None:
        text += ("The rooms and doors are still FIXED. This is the map with your furniture:\n"
                 + layout_text(*layout, furniture) + "\n\n")
    return text + FIX_HEADER + "\n" + "\n".join(f"- {error}" for error in errors)


def merge_design(reply, rooms, connections):
    """Put Gemini's answer on our layout. Returns (full design, notes).

    Geometry and connections always come from the layout (rectangles Gemini sends are
    ignored). Each room's kind comes from Gemini; a missing or unknown kind becomes an
    unused valid kind. The result is the full design format of generated_level.py.
    """
    design = copy.deepcopy(reply)
    kinds = {}
    for room in reply.get("rooms") if isinstance(reply.get("rooms"), list) else []:
        if isinstance(room, dict) and isinstance(room.get("id"), str):
            kinds.setdefault(room["id"], room.get("kind"))
    used = {kind for kind in kinds.values() if kind in gen.ROOM_KINDS}
    notes, merged = [], []
    for room in rooms:
        kind = kinds.get(room["id"])
        if kind not in gen.ROOM_KINDS:
            kind = next((k for k in gen.ROOM_KINDS if k not in used), next(iter(gen.ROOM_KINDS)))
            used.add(kind)
            notes.append(f"room '{room['id']}' had no valid kind: used '{kind}'")
        merged.append({"id": room["id"], "kind": kind, "x": room["x"], "y": room["y"],
                       "width": room["width"], "height": room["height"]})
    design["rooms"] = merged
    design["connections"] = [list(pair) for pair in connections]
    return design, notes


def gemini_view(design):
    """A design as Gemini writes it: rooms as id + kind, no connections."""
    view = {key: value for key, value in design.items() if key != "connections"}
    view["rooms"] = [{"id": room["id"], "kind": room["kind"]} for room in design["rooms"]]
    return view


def response_schema():
    """Gemini's responseSchema. It only fixes the shape and the allowed words; the
    validator checks every number and rule."""
    text, whole, number = {"type": "STRING"}, {"type": "INTEGER"}, {"type": "NUMBER"}

    def obj(properties):
        return {"type": "OBJECT", "properties": properties, "required": list(properties)}

    def array(items):
        return {"type": "ARRAY", "items": items}

    def choice(values):
        return {"type": "STRING", "enum": list(values)}

    box = {"x": whole, "y": whole, "width": whole, "height": whole}
    return obj({
        "name": text,
        "theme": text,
        "required_value": whole,
        "rooms": array(obj({"id": text, "kind": choice(gen.ROOM_KINDS)})),
        "furniture": array(obj({"id": text, "type": choice(gen.FURNITURE_TYPES), "room": text, **box})),
        "loot": array(obj({"id": text, "type": choice(gen.LOOT_TYPES), "x": whole, "y": whole,
                           "value": whole})),
        "guards": array(obj({"id": text, "waypoints": array(array(whole)),
                             "ping_pong": {"type": "BOOLEAN"}, "speed": number, "wait_time": number})),
        "hiding_spots": array(obj({"furniture": text})),
        "start_room": text,
        "exit_room": text,
    })


def load_level_config(environ=None, env_file=ENV_FILE):
    """(api_key or None, model, where the model came from). LEVEL_GEN_MODEL (environment,
    then .env) picks the level model; without it, the level uses Chico's model."""
    environ = os.environ if environ is None else environ
    api_key, chico_model = load_config(environ, env_file)
    level_model = environ.get("LEVEL_GEN_MODEL") or read_env_file(env_file).get("LEVEL_GEN_MODEL")
    if level_model and level_model.strip():
        return api_key, normalize_model(level_model), "LEVEL_GEN_MODEL"
    return api_key, chico_model, "the same model as Chico"


def make_level_ask(api_key, model, send=send_request):
    """(system, prompt) -> GeminiResult, with the schema, temperature and timeout of
    level generation. The key stays inside this function."""
    def ask(system, prompt):
        return ask_gemini(system, prompt, api_key=api_key, model=model,
                          timeout=settings.LEVEL_GEN_TIMEOUT, send=send,
                          response_schema=response_schema(),
                          temperature=settings.LEVEL_GEN_TEMPERATURE)
    return ask


# --- Generating -----------------------------------------------------------------------------

def parse_design(text):
    """(design dict, None) or (None, NOT_JSON_ERROR). A ```json fence is tolerated."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:]
    try:
        design = json.loads(text)
    except ValueError:
        return None, NOT_JSON_ERROR
    return (design, None) if isinstance(design, dict) else (None, NOT_JSON_ERROR)


def _tries(count):
    return f"{count} {'try' if count == 1 else 'tries'}"


def _wait_without_cancel(seconds):
    """The default wait (for --try): just waits. Returns False = not cancelled."""
    return threading.Event().wait(seconds)


def generate_design(ask, *, rng=None, attempts=None, on_attempt=None, report=None, is_cancelled=None,
                    wait=None):
    """Ask Gemini for a valid design. Returns (design, None) or (None, reason). Never raises.

    ask: (system, prompt) -> GeminiResult (tests pass a fake).
    on_attempt(n): called as attempt n starts.   report(text): progress lines (for --try).
    is_cancelled(): True stops before the next attempt.
    wait(seconds): pauses after a temporary server error (HTTP 500/502/503/504); it returns
        True if it was cancelled, which stops at once (LevelGenerator passes an Event wait).
    A Gemini error or a reply that is not JSON counts as a failed attempt.
    """
    attempts = settings.LEVEL_GEN_ATTEMPTS if attempts is None else attempts
    report = report or (lambda text: None)
    wait = wait or _wait_without_cancel
    waits_done = 0
    rng = rng or random.Random()
    layout = random_layout(rng)                            # our rooms and doors, fixed
    system = system_instruction()
    prompt = new_level_prompt(rng, layout)
    reason = "Gemini was not asked"
    for attempt in range(1, attempts + 1):
        if is_cancelled is not None and is_cancelled():
            return None, CANCELLED
        if on_attempt is not None:
            on_attempt(attempt)
        try:
            result = ask(system, prompt)
        except Exception:                                  # a bug in ask must not escape
            logger.exception("Level generation: ask failed")
            result = GeminiResult(False, error=ERROR_API)
        if not isinstance(result, GeminiResult):
            result = GeminiResult(False, error=ERROR_BAD_RESPONSE)

        if not result.ok:
            reason = REASONS.get(result.error, REASONS[ERROR_API])
            detail = reason
            if result.error == ERROR_API and result.status:
                detail = f"Gemini returned HTTP {result.status}"     # the status only, never the key
            report(f"Attempt {attempt}: the request failed ({detail}).")
            logger.warning("Level generation attempt %d failed: %s", attempt, detail)
            if result.error in STOP_ERRORS:
                return None, reason
            if result.status in RETRY_STATUSES and attempt < attempts:
                seconds = RETRY_WAITS[min(waits_done, len(RETRY_WAITS) - 1)]
                waits_done += 1
                report(f"  waiting {seconds:g} s before the next attempt (temporary server error)")
                if wait(seconds):
                    return None, CANCELLED
            continue                                       # same request again

        reply, problem = parse_design(result.text)
        previous, furniture = result.text, None
        if problem:
            errors = [problem]
        else:
            try:
                design, notes = merge_design(reply, *layout)
                design, repairs = repair_design(design)
                notes += repairs
                for note in notes:
                    report(f"  repaired: {note}")
                errors = validate_design(design)
                previous = json.dumps(gemini_view(design))     # what is left after the repairs
                furniture = design.get("furniture") if isinstance(design.get("furniture"), list) else None
            except Exception:                              # the checker must never crash this
                logger.exception("Level generation: merging or checking the design failed")
                errors = ["the design could not be checked"]
        if not errors:
            report(f"Attempt {attempt}: the level is valid.")
            return design, None
        report(f"Attempt {attempt}: {len(errors)} problem(s):")
        for error in errors:
            report(f"  - {error}")
        reason = f"the level still had problems after {_tries(attempt)}"
        prompt = fix_prompt(previous, errors, layout, furniture)
    return None, reason


@dataclass(frozen=True)
class LevelOutcome:
    """The end of one generation: the level (or None), a message for the player, and
    the file the new design was saved to (None if nothing new was saved)."""

    level: object                # game.levels.Level or None
    message: str
    saved_path: Path | None = None
    from_save: bool = False      # True = the newest saved level, not a new one


def generate_level(ask, *, rng=None, folder=None, attempts=None, on_attempt=None, report=None,
                   is_cancelled=None, wait=None):
    """Generate, save and build a level, else fall back to the newest saved one.
    Returns a LevelOutcome. Never raises."""
    report = report or (lambda text: None)
    design, reason = generate_design(ask, rng=rng, attempts=attempts, on_attempt=on_attempt,
                                     report=report, is_cancelled=is_cancelled, wait=wait)
    if reason == CANCELLED or (is_cancelled is not None and is_cancelled()):
        return LevelOutcome(None, CANCELLED)               # a late answer: nothing saved, ignored
    if design is not None:
        level, errors = gen.build_level(design)
        if level is not None:
            path = None
            try:
                path = gen.save_design(design, folder)
            except OSError as error:
                logger.warning("The new level could not be saved: %s", error)
                report("The new level could not be saved.")
            return LevelOutcome(level, f"New level: {level.name}", path)
        reason = errors[0] if errors else "the level could not be built"

    try:
        saved = gen.load_newest_design(folder)
        level = gen.build_level(saved)[0] if saved is not None else None
    except Exception:                                      # a broken save must not crash this
        logger.exception("Level generation: the saved level could not be loaded")
        level = None
    if level is not None:
        return LevelOutcome(level, f"Couldn't generate a new level ({reason}), "
                                   "loaded your last saved one.", from_save=True)
    return LevelOutcome(None, f"Couldn't generate a level: {reason}")


# --- The background thread ------------------------------------------------------------------

class LevelGenerator:
    """Runs generate_level on a daemon thread. Every method is for the MAIN thread and
    never waits. Like ChicoWorker, the result comes back through a queue.Queue."""

    def __init__(self, ask, folder=None, rng=None):
        self._ask = ask
        self._folder = folder
        self._rng = rng
        self._results = queue.Queue()
        self._token = 0              # changes on start() and cancel(): older results are ignored
        self._busy = False
        self._attempt = 0
        self._thread = None
        self._stop = None            # threading.Event of the running generation; cancel() sets it

    @classmethod
    def from_environment(cls, environ=None, env_file=None, folder=None):
        """A generator using Chico's GEMINI_API_KEY, and LEVEL_GEN_MODEL or else Chico's model."""
        api_key, model, _ = load_level_config(environ, ENV_FILE if env_file is None else env_file)
        return cls(make_level_ask(api_key, model), folder=folder)

    @property
    def is_busy(self):
        return self._busy

    @property
    def attempt(self):
        """The attempt now running (1..attempts), 0 before the first one starts."""
        return self._attempt

    @property
    def attempts(self):
        return settings.LEVEL_GEN_ATTEMPTS

    def start(self):
        """Begin generating. Returns False (and does nothing) if already busy."""
        if self._busy:
            return False
        self._token += 1
        self._busy = True
        self._attempt = 0
        token = self._token
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(token, self._stop),
                                        name="level-generator", daemon=True)
        self._thread.start()
        return True

    def take_result(self):
        """(Level or None, message) once, when the generation has finished; None until then."""
        while True:
            try:
                token, outcome = self._results.get_nowait()
            except queue.Empty:
                return None
            if token == self._token and self._busy:
                self._busy = False
                return outcome.level, outcome.message
            # a result from a cancelled run: drop it and look again

    def cancel(self):
        """Stop waiting. The thread may still finish, but its answer is ignored and the
        design is not saved."""
        self._token += 1
        self._busy = False
        self._attempt = 0
        if self._stop is not None:
            self._stop.set()                 # ends a wait between attempts at once

    def join(self, timeout=None):
        """Wait for the thread (tests and --try only; the game never calls this)."""
        if self._thread is not None:
            self._thread.join(timeout)

    def _set_attempt(self, token, number):
        if token == self._token:
            self._attempt = number

    def _run(self, token, stop):
        try:
            outcome = generate_level(self._ask, rng=self._rng, folder=self._folder,
                                     on_attempt=lambda number: self._set_attempt(token, number),
                                     is_cancelled=lambda: token != self._token,
                                     wait=stop.wait)       # True = cancel() was pressed
        except Exception:                                  # a bug must never kill silently
            logger.exception("Level generation crashed")
            outcome = LevelOutcome(None, "Couldn't generate a level: something went wrong")
        self._results.put((token, outcome))


# --- python -m game.world.level_designer --try ------------------------------------------------

def main(argv=None, environ=None, env_file=None, send=send_request, folder=None, out=print):
    """--try: one full generation in the foreground with the real key. Returns an exit code."""
    argv = sys.argv[1:] if argv is None else argv
    if "--try" not in argv:
        out("Usage: python -m game.world.level_designer --try")
        return 2
    api_key, model, source = load_level_config(environ, ENV_FILE if env_file is None else env_file)
    out("API key: found (not shown)." if api_key else "API key: not found.")
    out(f"Model: {model} ({source}). Up to {settings.LEVEL_GEN_ATTEMPTS} attempts, "
        f"{settings.LEVEL_GEN_TIMEOUT:g} s each at most.")
    outcome = generate_level(
        make_level_ask(api_key, model, send), folder=folder, report=out,
        on_attempt=lambda n: out(f"Attempt {n}/{settings.LEVEL_GEN_ATTEMPTS}: asking Gemini..."))
    out(outcome.message)
    out(f"Saved to: {outcome.saved_path}" if outcome.saved_path else "No new file was saved.")
    return 0 if outcome.level is not None else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(main())
