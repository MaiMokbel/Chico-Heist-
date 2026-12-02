"""Chico, the thief's AI companion: the background worker and the controller. Phase 7.

How a question travels (see also gemini_client.py and chico_actions.py):

    MAIN THREAD                                   WORKER THREAD
    Chico.ask("take me to the exit")
      builds the snapshot NOW, as a JSON string
      remembers a Stamp of the situation
      worker.submit(Request(id, text)) -------->  requests.get()   (waits here, not in the game)
      returns at once; the game keeps running     ask_gemini(...)  (network, with a timeout)
                                                  results.put(Reply(id, result))
    Chico.update() every frame:
      worker.poll() = results.get_nowait() <-----
      nothing yet? carry on (never waits)
      old id? ignore it
      parse + validate, check the Stamp, act through chico_actions

The worker only ever receives strings and returns a GeminiResult: it never
touches the player, the map, the guards or anything drawn on screen. Every
game change happens on the main thread, in Chico.update() or Chico.ask().

A few short commands ("exit", "hide", "loot", a room name, "help", "heist",
"explore", "escape", "stop", "resume", ...) are handled locally without
Gemini. They are turned into the same JSON text a Gemini reply would be, so
they pass through exactly the same checks.

Ongoing objectives (collect and escape, explore, ...) are run by the
Autopilot (chico_autopilot.py) on the main thread: Gemini only chooses the
objective, the game plans and carries out every step.
"""

import json
import queue
import re
import threading
import time
from dataclasses import dataclass

from game import settings
from game.chat_ui import SPEAKER_CHICO, SPEAKER_PLAYER, SPEAKER_SYSTEM
from game.chico_actions import (
    ACTION_ADVICE,
    ACTION_MOVE,
    ACTION_OBJECTIVE,
    ACTION_PLAN,
    ACTION_STOP,
    REFUSAL_MESSAGES,
    REFUSE_STALE,
    parse_reply,
)
from game.chico_autopilot import (
    END_GAVE_UP,
    END_MANUAL,
    END_STOPPED,
    OBJ_COLLECT_AND_ESCAPE,
    OBJ_ESCAPE,
    OBJ_EXPLORE,
    OBJ_GO_TO,
    OBJ_HIDE_AND_WAIT,
    OBJ_PLAN,
    OBJ_ROOM_THEN_EXPLORE,
    OBJECTIVES,
    Autopilot,
    Objective,
)
from game.chico_context import (
    NEAREST_HIDING_SPOT,
    NEAREST_LOOT,
    allowed_target_names,
    build_snapshot,
    build_targets,
    player_tile,
)
from game.gemini_client import (
    ERROR_API,
    ERROR_BAD_RESPONSE,
    ERROR_MESSAGES,
    ERROR_TIMEOUT,
    GeminiResult,
    ask_gemini,
    load_config,
)
from game.interaction import MESSAGE_INFO

# Objectives Chico may start with SET_OBJECTIVE (single moves use MOVE_TO instead).
PLAYER_OBJECTIVES = tuple(name for name in OBJECTIVES if name != OBJ_GO_TO)

SYSTEM_PROMPT = """\
You are Chico, a cheeky, upbeat little sidekick whispering into the thief's earpiece
during a cartoon heist. Be friendly, playful and a bit funny, but always useful.
Keep "say" to one to three short sentences.

You get JSON with "mode" ("chat" or "advice"), "source" ("voice" or "typed"),
"player_says" and "game" (the current situation). Use ONLY facts from "game". If
something is not in it, say you don't know. Never invent rooms, guards, loot or
hiding spots. "distance_tiles" is a straight line that ignores walls. Directions
use a map where north is up.

When "source" is "voice", "player_says" comes from speech recognition and can
contain mishearings. Read it for what the player most likely meant, for example
"lot" or "slot" for "loot", "advise" for "advice", and the name Chico written as
"she could", "she cool", "Shiku", "Shiko" or "Sheku".
For spoken commands Chico only ACTS: your "say" is not shown, so leave it empty or
use a few words at most, and spend your effort on choosing exactly the right steps.

DO ONLY WHAT THE PLAYER SAID. When they give concrete instructions, reply with a
PLAN of exactly those steps, in their order, and nothing more: never add exploring,
hiding, collecting or the exit unless they asked for it. If the thief is hidden
(game.thief.hidden) and the player says "get out" or "come out", that means
leave_hiding (unless they clearly mean escaping the house). If part of a request
cannot be done with the steps below, leave it out and explain it in "skipped".
Avoiding guards is AUTOMATIC: during every plan, if a guard threatens the thief,
the game pauses the step, hides, waits until it is safe and then resumes. So
"without getting caught", "carefully" or "avoid the guards" need NO extra step:
just give the steps for the rest of the request.

Reply with ONE JSON object and nothing else:
  {"action": "CHAT" | "GIVE_ADVICE" | "PLAN" | "MOVE_TO" | "SET_OBJECTIVE" | "STOP",
   "steps": [...], "skipped": "...", "target": "...", "objective": "...",
   "min_value": 0, "room": "...", "say": "..."}

- PLAN: the player's instructions as an ordered list (at most 6 steps), e.g.
  "go to the living room and collect the loot there" ->
  [{"do": "go_to", "target": "room:living_room"},
   {"do": "collect_loot", "scope": "room:living_room"}]
  Steps (every name MUST be copied exactly from game.allowed_targets):
    {"do": "go_to", "target": "<any allowed target>"}         walk there, nothing else
    {"do": "collect_loot", "scope": "all" | "nearest" | "room:<id>" | "loot:<id>",
     "count": <optional number of items>}
    {"do": "hide", "target": "nearest_hiding_spot" | "hiding_spot:<id>" | "room:<id>"}
    {"do": "leave_hiding"}
    {"do": "go_to_exit"}                                       walk to the exit, stay inside
    {"do": "escape"}                                           use the exit (needs enough loot)
    {"do": "wait", "seconds": <1-30>}
  The game walks, collects and hides itself, steps out of sight if a guard comes,
  then finishes your steps and stops. "say" should repeat what you understood.
- CHAT: normal conversation and questions.
- GIVE_ADVICE: stealth advice about the current situation (always in "advice" mode).
- MOVE_TO: a single trip somewhere ("take me to the kitchen"). "target" MUST
  be copied exactly from game.allowed_targets. Use "nearest_hiding_spot" or
  "nearest_loot" for "nearest". For "the next room" choose from
  game.next_rooms; if more than one fits and the player gave no hint, use CHAT
  to ask which one.
- SET_OBJECTIVE: only for open-ended goals ("do the heist", "explore the house");
  the game keeps working on it by itself until it is done. "objective" is one of:
    "collect_and_escape" (with "min_value", e.g. 800, for "collect at least $800 and escape"),
    "explore" (collect all the loot you can reach),
    "room_then_explore" (with "room" copied from game.all_rooms[].target),
    "escape" (go to the exit and leave; needs enough loot),
    "hide_and_wait" (hide until the guards pass).
  The game plans every step, hides from guards on its own and resumes the task.
- STOP: the player wants Chico to stop the current objective.
game.chico_objective tells you what Chico is doing right now.
Never give coordinates. The game checks every request and may refuse it (for
example while hiding), so never promise that it will succeed.
"""

ADVICE_QUESTION = "Chico, what should I do right now?"

_HELP_TEMPLATE = ("Quick commands: 'exit', 'hide', 'loot', a room name ({rooms}), 'heist', "
                  "'explore', 'explore the <room>', 'escape', 'hide and wait', 'stop', 'resume'. "
                  "Press H any time for advice.")
_OFFLINE_START = "My radio's off, so I only understand quick commands right now. "
HELP_TEXT = _HELP_TEMPLATE.format(rooms="kitchen, living room, bedroom, office, hallway")  # level 1
OFFLINE_REPLY = _OFFLINE_START + HELP_TEXT


def help_text(targets):
    """The quick-command help with the room names of the CURRENT map (Phase 11).
    On level 1 this is exactly HELP_TEXT."""
    rooms = [target.label.removeprefix("the ").split("/")[0].strip().lower()
             for target in targets.values() if target.kind == "room"]
    return _HELP_TEMPLATE.format(rooms=", ".join(rooms))

# Words that may come before a quick command: "please take me to the kitchen".
_LEAD_IN = re.compile(r"^(please )?(chico )?(take me to|go to|move to|walk to|head to|run to|go)? ?(the )?")


# --- The background worker -----------------------------------------------------------

@dataclass(frozen=True)
class Request:
    id: int
    system: str
    prompt: str


@dataclass(frozen=True)
class Reply:
    id: int
    result: GeminiResult


def make_gemini_ask(api_key, model):
    """The function the worker calls: (system text, prompt text) -> GeminiResult.

    The key stays inside this function; it is never stored on a game object.
    """
    def ask(system, prompt):
        return ask_gemini(system, prompt, api_key=api_key, model=model)
    return ask


class ChicoWorker:
    """One daemon thread that answers Requests, one at a time.

    `ask` is any function (system, prompt) -> GeminiResult. Tests pass a fake.
    Both queues are queue.Queue, which is safe to use from two threads.
    """

    def __init__(self, ask):
        self._ask = ask
        self.requests = queue.Queue()
        self.results = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="chico-worker", daemon=True)
        self._thread.start()

    def submit(self, request):
        """Main thread: hand a Request to the worker. Never blocks."""
        self.requests.put(request)

    def poll(self):
        """Main thread: the next finished Reply, or None. Never blocks."""
        try:
            return self.results.get_nowait()
        except queue.Empty:
            return None

    def stop(self):
        """Ask the thread to finish. It is a daemon, so closing the game never waits on it."""
        self.requests.put(None)

    def _run(self):
        while True:
            request = self.requests.get()
            if request is None:
                return
            try:
                result = self._ask(request.system, request.prompt)
                if not isinstance(result, GeminiResult):
                    result = GeminiResult(False, error=ERROR_BAD_RESPONSE)
            except Exception:                          # a bug must never kill the worker
                result = GeminiResult(False, error=ERROR_API)
            self.results.put(Reply(request.id, result))


# --- Detecting stale replies ------------------------------------------------------------

@dataclass(frozen=True)
class World:
    """The game objects Chico reads (main thread only)."""

    tilemap: object
    player: object
    guards: list
    mission: object
    walker: object


@dataclass(frozen=True)
class Stamp:
    """The situation when a question was asked, to spot replies that came too late."""

    tile: tuple
    hidden: bool
    complete: bool
    collected: int
    spotted: bool
    time: float


def take_stamp(world, now):
    return Stamp(
        tile=player_tile(world.tilemap, world.player),
        hidden=world.player.hidden,
        complete=world.mission.is_complete,
        collected=world.mission.collected_count,
        spotted=any(guard.is_spotting for guard in world.guards),
        time=now,
    )


def is_stale(asked, now, action):
    """True if a reply of this action no longer fits the situation.

    CHAT only has to be recent. Advice must also match the important facts
    (hiding, loot, being spotted). A move must additionally be asked from
    roughly where the thief still stands.
    """
    if now.time - asked.time > settings.CHICO_MAX_REPLY_AGE:
        return True
    if action not in (ACTION_ADVICE, ACTION_MOVE):
        return False
    if (asked.hidden, asked.complete, asked.collected, asked.spotted) != \
            (now.hidden, now.complete, now.collected, now.spotted):
        return True
    if action == ACTION_MOVE:
        drift = max(abs(now.tile[0] - asked.tile[0]), abs(now.tile[1] - asked.tile[1]))
        return drift > settings.CHICO_MAX_DRIFT_TILES
    return False


# --- Quick local commands and offline advice ---------------------------------------------

def _room_words(targets):
    """{"kitchen": "room:kitchen", "living room": ..., "hallway": ..., "entrance": ...}"""
    words = {}
    for target in targets.values():
        if target.kind != "room":
            continue
        room_id = target.name.split(":", 1)[1]
        words[room_id.replace("_", " ")] = target.name
        for part in target.label.removeprefix("the ").split("/"):
            words[part.strip().lower()] = target.name
    return words


def local_command(text, targets):
    """A quick command as JSON reply text (same format as Gemini), or None.

    Only short, exact commands match, so real questions ("where is the exit?")
    still go to Gemini.
    """
    words = " ".join(re.sub(r"[^a-z ]", " ", text.lower()).split())
    if words in ("help", "commands"):
        return json.dumps({"action": "CHAT", "say": help_text(targets)})
    if words in ("stop", "stop it", "halt", "cancel"):
        return json.dumps({"action": "STOP", "say": "Hitting the brakes."})

    objective = {
        "heist": OBJ_COLLECT_AND_ESCAPE, "do the heist": OBJ_COLLECT_AND_ESCAPE,
        "collect and escape": OBJ_COLLECT_AND_ESCAPE,
        "explore": OBJ_EXPLORE, "explore the house": OBJ_EXPLORE,
        "escape": OBJ_ESCAPE, "escape now": OBJ_ESCAPE,
        "hide and wait": OBJ_HIDE_AND_WAIT, "wait in hiding": OBJ_HIDE_AND_WAIT,
    }.get(words)
    if objective is not None:
        return json.dumps({"action": "SET_OBJECTIVE", "objective": objective,
                           "say": "On it - leave it to me!"})
    if words.startswith("explore "):                 # "explore the kitchen"
        room = _room_words(targets).get(words[len("explore "):].removeprefix("the ").strip())
        if room is not None:
            return json.dumps({"action": "SET_OBJECTIVE", "objective": OBJ_ROOM_THEN_EXPLORE,
                               "room": room, "say": "Heading there, then I'll sniff around!"})
    words = _LEAD_IN.sub("", words).strip()

    target = None
    if words in ("exit", "way out"):
        target = "exit"
    elif words in ("hide", "hiding spot", "nearest hiding spot", "hiding place"):
        target = NEAREST_HIDING_SPOT
    elif words in ("loot", "nearest loot", "treasure"):
        target = NEAREST_LOOT
    else:
        target = _room_words(targets).get(words)
    if target is None:
        return None
    return json.dumps({"action": "MOVE_TO", "target": target, "say": "On it - quick route!"})


def local_advice(snapshot):
    """Simple advice built only from the snapshot, for when Gemini is not available."""
    thief, mission = snapshot["thief"], snapshot["mission"]
    if mission["status"] == "complete":
        say = "We did it! Nothing left to do but count the loot."
    elif thief["spotted_by_a_guard"]:
        say = "You're spotted! Break line of sight: duck behind furniture or slip through a door."
    elif thief["hidden"]:
        say = "Nice and hidden. Wait for the flashlight to pass, then press E to slip out."
    elif any(guard["same_room_as_thief"] for guard in snapshot["guards"]):
        guard = next(g for g in snapshot["guards"] if g["same_room_as_thief"])
        say = (f"Careful - a guard is {guard['distance_tiles']} tiles to the "
               f"{guard['direction_from_thief']}, facing {guard['facing']}. Type 'hide' to duck out of sight.")
    elif not mission["can_escape_now"] and snapshot["remaining_loot"]:
        item = snapshot["remaining_loot"][0]
        say = (f"The closest loot is the {item['item']} (${item['value']}) in the {item['room']}. "
               f"You still need ${mission['still_needed']}. Type 'loot' to go.")
    else:
        say = f"You've got enough! The exit is in the {snapshot['exit']['room']} - type 'exit'."
    return json.dumps({"action": "GIVE_ADVICE", "say": say})


# --- The controller (main thread) --------------------------------------------------------

@dataclass(frozen=True)
class _Pending:
    id: int
    stamp: Stamp
    sent: float
    source: str = "typed"          # "voice": the answer is acted on, not shown


class Chico:
    """Everything Chico does in the game. Every method runs on the MAIN thread.

    log:    the ChatLog to write messages into.
    worker: a ChicoWorker, or None when there is no API key (offline mode).
    clock:  where "now" comes from (tests pass a fake clock).
    """

    def __init__(self, log, worker=None, clock=time.monotonic):
        self.log = log
        self.worker = worker
        self.clock = clock
        self.autopilot = Autopilot()   # runs Chico's objectives, one checked step at a time
        self._started_action = False   # set when Chico takes control (Game ends advice mode)
        self._pending = None           # the one question waiting for an answer
        self._next_id = 0
        self._last_sent = None
        self._hud = []                 # lines for the HUD message, shown on the next update()
        self._heard = None             # what speech recognition heard (shown with the answer)

    @classmethod
    def from_environment(cls, log, environ=None, env_file=None):
        """Create Chico from GEMINI_API_KEY / GEMINI_MODEL (or the .env file)."""
        if env_file is None:
            api_key, model = load_config(environ)
        else:
            api_key, model = load_config(environ, env_file)
        worker = ChicoWorker(make_gemini_ask(api_key, model)) if api_key else None
        chico = cls(log, worker)
        if worker is None:
            log.add(SPEAKER_SYSTEM, ERROR_MESSAGES["missing_key"])
        return chico

    # --- Readouts ---------------------------------------------------------------------

    @property
    def online(self):
        return self.worker is not None

    @property
    def busy(self):
        """True while waiting for Gemini (show "Chico is thinking...")."""
        return self._pending is not None

    @property
    def controls_walk(self):
        """True while Chico is working on an objective (and so steering the thief)."""
        return self.autopilot.active

    @property
    def status(self):
        """What Chico is doing, for the chat panel (None when idle)."""
        return self.autopilot.status

    def take_started_action(self):
        """True once after Chico took control (so Game can leave the paused advice mode)."""
        started, self._started_action = self._started_action, False
        return started

    # --- Asking -----------------------------------------------------------------------

    def ask(self, text, world, advice=False, manual_input=False, source="typed"):
        """The player said something. Returns True if it was taken on. Never waits.

        source: "voice" (speech recognition, may contain mishearings) or "typed".
        """
        text = " ".join(str(text).split())
        if not text:
            return False
        self.log.add(SPEAKER_PLAYER, text)
        now = self.clock()

        # Quick commands are handled at once, with no network, even while Gemini is busy.
        targets = build_targets(world.tilemap, world.mission)
        quick = None if advice else (self._resume_command(text) or local_command(text, targets))
        if quick is not None:
            self._handle_text(quick, take_stamp(world, now), world, manual_input, source)
            return True

        if self._pending is not None:
            self._tell(SPEAKER_SYSTEM, "Chico is still thinking about your last question...", True)
            return False

        snapshot = build_snapshot(world.tilemap, world.player, world.guards, world.mission, targets)
        snapshot["thief"]["auto_walking"] = world.walker.is_active
        snapshot["chico_objective"] = self.autopilot.status or "none"

        if not self.online:                      # no key: canned answers only
            reply = local_advice(snapshot) if advice else json.dumps(
                {"action": "CHAT", "say": _OFFLINE_START + help_text(targets)})
            self._handle_text(reply, take_stamp(world, now), world, manual_input, source)
            return True

        if self._last_sent is not None and now - self._last_sent < settings.CHICO_COOLDOWN:
            self._tell(SPEAKER_SYSTEM, "Easy, boss - give Chico a second.", True)
            return False

        prompt = json.dumps({
            "mode": "advice" if advice else "chat",
            "source": "voice" if source == "voice" else "typed",
            "player_says": text,
            "game": snapshot,
        })
        self._next_id += 1
        self._pending = _Pending(self._next_id, take_stamp(world, now), now,
                                 "voice" if source == "voice" else "typed")
        self._last_sent = now
        self.worker.submit(Request(self._next_id, SYSTEM_PROMPT, prompt))
        return True

    def ask_advice(self, world):
        """H was pressed: ask what to do (the game pauses meanwhile)."""
        return self.ask(ADVICE_QUESTION, world, advice=True)

    # --- Every frame ------------------------------------------------------------------

    def update(self, world, manual_input=False, feedback=None, delta_time=0.0, paused=False):
        """Once per frame: collect finished replies and run the autopilot. Never waits.

        Returns True when the autopilot wants to press E this frame (Game passes
        that to update_world exactly like the E key). While paused, only replies
        are collected; the autopilot stands still like everything else.
        """
        if self.worker is not None:
            while True:
                reply = self.worker.poll()
                if reply is None:
                    break
                self._receive(reply, world, manual_input)

        if self._pending is not None and \
                self.clock() - self._pending.sent > settings.CHICO_TIMEOUT + 5:
            self._pending = None                 # the answer never came: give up on it
            self._tell(SPEAKER_SYSTEM, ERROR_MESSAGES[ERROR_TIMEOUT], True)

        press_e = False
        if not paused:
            press_e = self.autopilot.update(world, delta_time, manual_input)
        self._say_autopilot_events(feedback)
        return press_e

    HUD_MAX_CHARS = 110                    # what fits on the HUD message line

    def _tell(self, speaker, text, important=False):
        """A line for the chat log AND the HUD (so it is seen with the chat closed).

        important: skipped parts, refusals and errors. They are always shown on
        the HUD, even when newer lines arrive in the same frame.
        """
        self.log.add(speaker, text)
        self._hud.append((text, important or text.startswith("Skipped")))

    def heard(self, text):
        """Show what speech recognition heard, ahead of Chico's answer, on the HUD."""
        self._heard = text

    def _show_hud(self, feedback):
        """New lines as ONE HUD message (the HUD shows one message at a time).

        Important lines (skipped parts, refusals, errors) are always kept; the
        rest of the space goes to the NEWEST ordinary lines, so the latest step
        is shown rather than older chatter. Lines keep their original order.
        """
        heard = self._heard
        if feedback is None or not (self._hud or heard):
            return
        head = f'"{heard}" -> ' if heard else ""
        self._heard = None
        if not self._hud:
            feedback.show_message(f'You said: "{heard}"', MESSAGE_INFO)
            return
        room = self.HUD_MAX_CHARS - len(head) - len("Chico: ")
        order = [i for i, (_, important) in enumerate(self._hud) if important]
        order += [i for i in reversed(range(len(self._hud))) if not self._hud[i][1]]
        chosen, used = [], 0
        for index in order:
            line = self._hud[index][0]
            if used + len(line) + 2 > room:
                if not chosen:                                   # one long line: shorten it
                    self._hud[index] = (line[:max(room - 3, 0)].rstrip() + "...", True)
                    chosen.append(index)
                break
            chosen.append(index)
            used += len(line) + 2
        text = "  ".join(self._hud[index][0] for index in sorted(chosen))
        self._hud = []
        feedback.show_message(head + "Chico: " + text, MESSAGE_INFO)

    def start_new_level(self):
        """The level restarted (Phase 9): forget everything tied to the old one.

        A fresh autopilot (so no old plan or objective runs on), and the pending
        Gemini question is forgotten, so a reply that arrives later no longer
        matches and is ignored by _receive() instead of acting on the new level.
        The chat log and the connection to Gemini stay.
        """
        self.autopilot = Autopilot()
        self._pending = None
        self._hud = []
        self._heard = None
        self._started_action = False

    def release_walk(self):
        """The player clicked a destination: they take over and Chico's objective ends."""
        self.autopilot.stop(END_MANUAL, cancel_walk=False)
        self._say_autopilot_events(None)

    def _say_autopilot_events(self, feedback):
        """Show what the autopilot reports, in the chat and (with feedback) on the HUD.
        Without feedback the HUD lines wait for the next update()."""
        while self.autopilot.events:
            self._tell(SPEAKER_CHICO, self.autopilot.events.pop(0))
        self._show_hud(feedback)

    def _resume_command(self, text):
        """'resume' hands control back to Chico: his last objective, as reply JSON."""
        if " ".join(re.sub(r"[^a-z ]", " ", text.lower()).split()) not in ("resume", "continue", "carry on"):
            return None
        last = self.autopilot.last_ended
        if self.autopilot.active or last is None or last[1] not in (END_MANUAL, END_STOPPED, END_GAVE_UP):
            return json.dumps({"action": "CHAT", "say": "There's nothing for me to resume right now."})
        objective = last[0]
        if objective.kind == OBJ_GO_TO:
            return json.dumps({"action": "MOVE_TO", "target": objective.target, "say": "Back on it!"})
        reply = {"action": "SET_OBJECTIVE", "objective": objective.kind,
                 "min_value": objective.min_value, "say": "Back on it!"}
        if objective.room:
            reply["room"] = objective.room
        return json.dumps(reply)

    def shutdown(self):
        if self.worker is not None:
            self.worker.stop()

    # --- Inside ----------------------------------------------------------------------

    def _receive(self, reply, world, manual_input):
        if self._pending is None or reply.id != self._pending.id:
            return                               # an old or unexpected answer: ignore it
        pending, self._pending = self._pending, None
        if not reply.result.ok:
            self._tell(SPEAKER_SYSTEM, reply.result.message, True)
            return
        self._handle_text(reply.result.text, pending.stamp, world, manual_input, pending.source)

    def _handle_text(self, text, stamp, world, manual_input, source="typed"):
        """Validate a reply (from Gemini OR a quick command) and carry it out.

        source "voice": Chico just ACTS. His reply text and the plan summary are not
        shown; only the current step, skipped parts, refusals and errors are.
        """
        voice = source == "voice"
        targets = build_targets(world.tilemap, world.mission)
        reply, _problem = parse_reply(text, allowed_target_names(targets), PLAYER_OBJECTIVES)
        if reply is None:
            self._tell(SPEAKER_SYSTEM, ERROR_MESSAGES[ERROR_BAD_RESPONSE], True)
            return
        if is_stale(stamp, take_stamp(world, self.clock()), reply.action):
            self._tell(SPEAKER_SYSTEM, REFUSAL_MESSAGES[REFUSE_STALE], True)
            return

        if reply.say and not voice:               # spoken commands: act, don't talk
            self._tell(SPEAKER_CHICO, reply.say)
        if reply.action == ACTION_STOP:
            if self.autopilot.active:
                self.autopilot.stop(END_STOPPED, world)
                self._say_autopilot_events(None)
            return
        if reply.action == ACTION_PLAN:
            for note in reply.skipped:             # the parts of the request that were dropped
                self._tell(SPEAKER_SYSTEM, f"Skipped: {note}.")
            if not reply.steps:
                return
            objective = Objective(OBJ_PLAN, steps=reply.steps)
        elif reply.action == ACTION_MOVE:
            objective = Objective(OBJ_GO_TO, target=reply.target)
        elif reply.action == ACTION_OBJECTIVE:
            objective = Objective(reply.objective, min_value=reply.min_value, room=reply.room)
        else:
            return

        # The autopilot re-checks the game rules and starts the first step itself.
        result = self.autopilot.start(objective, world, manual_input)
        if not (voice and result.started):        # spoken: the steps show progress instead
            self._tell(SPEAKER_SYSTEM if result.started else SPEAKER_CHICO, result.message,
                       important=not result.started)      # a refusal must be seen
        self._started_action = self._started_action or result.started
        self._say_autopilot_events(None)
