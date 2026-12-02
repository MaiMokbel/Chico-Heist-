"""Voice control for Chico, the game-thread side (Phase 8).

VoiceController owns the VoiceListener (voice_listener.py) and is used ONLY on
the game thread. Once per frame Game calls poll(), which never waits: it reads
the events that are ready and turns them into simple actions for Game:

    VoiceAction("advice")           "Chico, advice": Game pauses and opens advice mode
    VoiceAction("ask", "<text>")    anything else: Game hands it to chico.ask(), exactly
                                    like a typed chat line (same checks, same objectives)

Voice turns itself off (with a short message) if anything is missing or fails;
typed chat and the keyboard keep working. Keys still override voice commands,
because chico.ask() gets the same manual_input flag as typed chat.

Check recordings with the real engines (the same code path as the game):
    python -m game.voice --evaluate recordings/set1 recordings/holdout
"""

import os
import sys
import time
from dataclasses import dataclass

from game import settings
from game.voice_listener import (
    EVENT_COMMAND,
    EVENT_ERROR,
    EVENT_MUTED,
    EVENT_READY,
    EVENT_STOPPED,
    EVENT_TIMEOUT,
    EVENT_WAKE,
    VoiceListener,
    WakeProcessor,
)
from game.voice_wake import normalize

STATE_OFF = "off"
STATE_LOADING = "loading"
STATE_LISTENING = "listening"
STATE_AWAKE = "awake"            # heard a lone "Chico": waiting for the command
STATE_MUTED = "muted"

STATUS_TEXT = {
    STATE_OFF: "Voice: off",
    STATE_LOADING: "Voice: starting...",
    STATE_LISTENING: 'Voice: say "Chico, ..."',
    STATE_AWAKE: "Voice: Chico is listening...",
    STATE_MUTED: "Voice: muted (V)",
}

ACTION_ADVICE = "advice"
ACTION_ASK = "ask"

ADVICE_PHRASES = ("advice", "advice please", "give me advice", "some advice", "i need advice")
DISABLE_VALUES = ("off", "0", "false", "no")


SETTINGS_OFF_TEXT = "Voice: off (Settings)"          # Phase 12
SETTINGS_OFF_MESSAGE = "Voice is off in Settings."


@dataclass(frozen=True)
class VoiceAction:
    kind: str
    text: str = ""


def voice_wanted(environ=None):
    """VOICE_ENABLED in settings, unless the environment says CHICO_VOICE=off."""
    environ = os.environ if environ is None else environ
    return settings.VOICE_ENABLED and environ.get("CHICO_VOICE", "").strip().lower() not in DISABLE_VALUES


def action_for(command):
    """Turn a spoken command into a VoiceAction for Game."""
    words = normalize(command)
    if words in ADVICE_PHRASES:
        return VoiceAction(ACTION_ADVICE)
    return VoiceAction(ACTION_ASK, words)


class VoiceController:
    """Every method runs on the GAME thread and returns immediately."""

    def __init__(self, listener_factory=VoiceListener, environ=None):
        self.state = STATE_OFF
        self._factory = listener_factory
        self._listener = None
        self._wanted = voice_wanted(environ)
        self.off_in_settings = False      # Phase 12: Voice: Off on the settings screen

    @property
    def status(self):
        if self.off_in_settings and self.state != STATE_OFF:
            return SETTINGS_OFF_TEXT
        return STATUS_TEXT[self.state]

    def start(self):
        """Start listening in the background (models load there). Returns a message or None."""
        if not self._wanted:
            return "Voice is off (turned off in settings). Typed chat still works."
        if self._listener is None:
            self._listener = self._factory()
        self._listener.start()
        self.state = STATE_LOADING
        return None

    def poll(self):
        """Returns (actions, messages) from events that are ready. Never waits."""
        actions, messages = [], []
        if self._listener is None:
            return actions, messages
        for event in self._listener.poll():
            if event.kind == EVENT_READY:
                self.state = STATE_MUTED if self._listener.muted else STATE_LISTENING
                messages.append('Voice is on: say "Chico, ..." (V mutes the microphone).')
            elif event.kind == EVENT_WAKE:
                self.state = STATE_AWAKE
            elif event.kind == EVENT_TIMEOUT:
                self.state = STATE_LISTENING
            elif event.kind == EVENT_COMMAND:
                self.state = STATE_LISTENING
                if event.text:
                    actions.append(action_for(event.text))
            elif event.kind == EVENT_MUTED:
                self.state = STATE_MUTED
            elif event.kind == EVENT_ERROR:
                self.state = STATE_OFF
                messages.append(event.text)
            elif event.kind == EVENT_STOPPED:
                self.state = STATE_OFF
        return actions, messages

    def toggle_mute(self):
        """V key: close or re-open the microphone. Returns a message for the player."""
        if self._listener is None or self.state == STATE_OFF:
            return "Voice is off."
        if self.off_in_settings:
            return SETTINGS_OFF_MESSAGE
        return self.set_muted(not self._listener.muted)

    def set_muted(self, muted):
        """Close (True) or re-open (False) the microphone. Returns a message for the player."""
        if self._listener is None or self.state == STATE_OFF:
            return "Voice is off."
        self._listener.set_muted(muted)
        if self.state == STATE_LOADING:
            return "Microphone muted." if muted else "Microphone on."   # READY reports the state
        if muted:
            self.state = STATE_MUTED
            return "Microphone muted. Press V to listen again."
        self.state = STATE_LISTENING
        return "Microphone on."

    def set_voice_on(self, on):
        """Settings screen Voice: On / Off (Phase 12). Off keeps the microphone closed
        (the mute above) and V cannot open it; the models may still be loaded."""
        self.off_in_settings = not on
        self.set_muted(not on)

    def shutdown(self):
        """Stop the thread and release the microphone. Safe to call twice."""
        if self._listener is not None:
            self._listener.stop()
        self.state = STATE_OFF


# --- python -m game.voice --evaluate <folder> ... ------------------------------------------

def _read_wav(path):
    import wave
    with wave.open(path) as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, settings.VOICE_SAMPLE_RATE):
            raise ValueError(f"{path}: needs 16 kHz mono 16-bit")
        return wav.readframes(wav.getnframes())


def evaluate(folders, out=print):
    """Run WAV files through the game's own WakeProcessor with the real engines.

    File names say what should happen: *_pos_* must wake Chico, *_neg_* must not,
    *_talk_* is free talk in which every wake-up is a false alarm.
    """
    from game.voice_engines import VoskSpotter, WhisperTranscriber
    out("Loading Vosk and Whisper...")
    whisper = WhisperTranscriber()
    timings = []

    def timed(audio):
        start = time.perf_counter()
        text = whisper(audio)
        timings.append(time.perf_counter() - start)
        timed.last_text = text
        return text

    block = int(settings.VOICE_SAMPLE_RATE * settings.VOICE_BLOCK_SECONDS) * 2
    silence = b"\x00\x00" * int(settings.VOICE_SAMPLE_RATE * 2.0)       # lets Vosk end the phrase
    totals = {"pos": [0, 0], "neg": [0, 0], "talk": [0, 0]}
    for folder in folders:
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".wav"):
                continue
            kind = "pos" if "_pos_" in name else "neg" if "_neg_" in name else "talk" if "_talk" in name else None
            if kind is None:
                continue
            pcm = _read_wav(os.path.join(folder, name)) + silence
            timed.last_text = ""
            processor = WakeProcessor(VoskSpotter(), timed)
            events = []
            for start in range(0, len(pcm), block):
                events += processor.feed(pcm[start:start + block])
            commands = [e.text for e in events if e.kind == EVENT_COMMAND]
            wakes = [e for e in events if e.kind in (EVENT_COMMAND, EVENT_WAKE)]
            woke = bool(wakes)
            totals[kind][0] += len(wakes) if kind == "talk" else woke
            totals[kind][1] += 1
            wrong = (kind == "pos" and not woke) or (kind != "pos" and woke)
            out(f"  {kind:4} woke={'Y' if woke else 'n'} {name[:-4]:48} commands={commands}"
                + (f"  heard {timed.last_text!r}" if wrong or not woke else "")
                + ("  <-- WRONG" if wrong else ""))
    out(f"\nwake phrases detected:  {totals['pos'][0]}/{totals['pos'][1]}")
    out(f"near-miss false alarms: {totals['neg'][0]}/{totals['neg'][1]}")
    if totals["talk"][1]:
        out(f"free-talk false wakes:  {totals['talk'][0]} in {totals['talk'][1]} recording(s)")
    if timings:
        timings.sort()
        out(f"Whisper runs: {len(timings)}, median {timings[len(timings) // 2]:.2f}s, max {timings[-1]:.2f}s")
    return totals


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--evaluate":
        evaluate(sys.argv[2:])
    else:
        print("Usage: python -m game.voice --evaluate <folder> [<folder> ...]")
