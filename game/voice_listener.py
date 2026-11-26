"""Chico's ears: the background voice thread (Phase 8).

    microphone (PortAudio's thread)  --bytes-->  audio queue (bounded; oldest dropped)
                                                     |
    LISTENER THREAD (this file)  <-------------------+
        load Vosk + Whisper (slow: never on the game thread)
        every block -> Vosk: "maybe chico?"                          (stage 1, cheap)
        every block -> SpeechEndpointer: "speaking?" / "phrase over?" (loudness)
        phrase over AND it maybe had chico -> Whisper, ONCE           (stage 2)
        -> voice_wake.find_wake(text) decides
        -> events queue: VoiceEvent("command", "take me to the kitchen"), ...
                                                     |
    GAME THREAD: VoiceController.poll() reads the events without waiting.

This thread only ever handles bytes and strings. It never touches the game,
the chat or anything drawn on screen; the game thread does all of that.
Only this thread opens and closes the microphone, so there is never more than
one stream, and muting closes it (no background recording while muted).
"""

import array
import math
import queue
import threading
import time
from dataclasses import dataclass

from game import settings
from game.voice_wake import find_wake, normalize

EVENT_READY = "ready"            # engines loaded, microphone listening
EVENT_WAKE = "wake"              # a lone "Chico": now listening for the command
EVENT_COMMAND = "command"        # text = the command to hand to Chico
EVENT_TIMEOUT = "timeout"        # a lone "Chico" was not followed by a command
EVENT_MUTED = "muted"            # microphone closed on request
EVENT_ERROR = "error"            # text = short message; voice has turned itself off
EVENT_STOPPED = "stopped"        # the thread has finished


@dataclass(frozen=True)
class VoiceEvent:
    kind: str
    text: str = ""


def block_rms(block):
    """Loudness of a block of 16-bit mono samples (0 for an empty block). No numpy needed."""
    samples = array.array("h")
    samples.frombytes(block[: len(block) // 2 * 2])
    if not samples:
        return 0.0
    return math.sqrt(sum(sample * sample for sample in samples) / len(samples))


class SpeechEndpointer:
    """Decides, from loudness alone, when someone is speaking and when a phrase is over.

    feed(block) -> (speaking, phrase_ended). Speech means louder than
    VOICE_SPEECH_FACTOR times the room's background noise and at least
    VOICE_MIN_SPEECH_RMS. The background level follows every block: down
    quickly, up very slowly (so speech hardly moves it, but a fan that starts
    humming is learned within seconds). A phrase ends after VOICE_END_SILENCE
    seconds of quiet, or when it gets too long.
    """

    NOISE_DOWN = 0.5        # how fast the background level drops toward a quieter block
    NOISE_UP = 0.005        # how fast it creeps up toward a louder one (steady noise: ~8 s)

    def __init__(self, rate=settings.VOICE_SAMPLE_RATE, block_seconds=settings.VOICE_BLOCK_SECONDS,
                 end_silence=settings.VOICE_END_SILENCE, max_seconds=settings.VOICE_MAX_UTTERANCE_SECONDS,
                 factor=settings.VOICE_SPEECH_FACTOR, min_rms=settings.VOICE_MIN_SPEECH_RMS):
        self.factor = factor
        self.min_rms = min_rms
        self.quiet_blocks_to_end = max(1, round(end_silence / block_seconds))
        self.max_blocks = max(1, round(max_seconds / block_seconds))
        self.noise = 0.0                      # background loudness of the room
        self.in_phrase = False
        self._quiet = 0
        self._length = 0

    @property
    def threshold(self):
        return max(self.min_rms, self.noise * self.factor)

    def feed(self, block):
        rms = block_rms(block)
        loud = rms > self.threshold
        rate = self.NOISE_DOWN if rms < self.noise else self.NOISE_UP
        self.noise += rate * (rms - self.noise)
        if not self.in_phrase:
            if loud:
                self.in_phrase, self._quiet, self._length = True, 0, 1
            return loud, False
        self._length += 1
        self._quiet = 0 if loud else self._quiet + 1
        if self._quiet >= self.quiet_blocks_to_end or self._length >= self.max_blocks:
            self.in_phrase = False
            return loud, True
        return loud, False


class WakeProcessor:
    """The listening logic, without threads (so it can be tested step by step).

    spotter:    object with feed(block) -> said_chico (Vosk's cheap guess)
    transcribe: function(pcm_bytes) -> text      (the one recognition step)
    endpointer: object with feed(block) -> (speaking, phrase_ended)
    """

    def __init__(self, spotter, transcribe, clock=time.monotonic, endpointer=None,
                 rate=settings.VOICE_SAMPLE_RATE, block_seconds=settings.VOICE_BLOCK_SECONDS,
                 preroll_seconds=settings.VOICE_PREROLL_SECONDS,
                 command_timeout=settings.VOICE_COMMAND_TIMEOUT):
        self.spotter = spotter
        self.transcribe = transcribe
        self.clock = clock
        self.endpointer = endpointer if endpointer is not None else SpeechEndpointer(rate, block_seconds)
        self.preroll_blocks = max(1, round(preroll_seconds / block_seconds))
        self.command_timeout = command_timeout
        self.transcriptions = 0                                # how often Whisper ran
        self._blocks = []                                      # the current phrase (with pre-roll)
        self._in_phrase = False
        self._maybe_chico = False
        self._command_deadline = None                          # set after a lone "Chico"

    @property
    def awaiting_command(self):
        return self._command_deadline is not None

    def feed(self, block):
        """One block of audio in; a list of VoiceEvents out (usually empty)."""
        said_chico = bool(self.spotter.feed(block))
        speaking, ended = self.endpointer.feed(block)
        self._blocks.append(block)
        if not self._in_phrase and not speaking:               # quiet: keep only a short pre-roll
            del self._blocks[:-self.preroll_blocks]
            return self.tick()
        self._in_phrase = True
        self._maybe_chico = self._maybe_chico or said_chico
        if not ended:
            return self.tick()

        audio = b"".join(self._blocks)
        wanted = self._maybe_chico or self.awaiting_command
        self._blocks, self._in_phrase, self._maybe_chico = [], False, False
        if hasattr(self.spotter, "reset"):
            self.spotter.reset()                               # a fresh Vosk guess per phrase
        if not wanted:
            return self.tick()
        return self._understand(audio)

    def tick(self):
        """Time passing without a finished utterance: a lone "Chico" can time out."""
        if self.awaiting_command and self.clock() > self._command_deadline:
            self._command_deadline = None
            return [VoiceEvent(EVENT_TIMEOUT)]
        return []

    def _understand(self, audio):
        self.transcriptions += 1
        try:
            text = self.transcribe(audio)
        except Exception:
            return []                                          # one bad phrase never stops voice
        match = find_wake(text)
        if self.awaiting_command:                              # this whole phrase is the command
            self._command_deadline = None
            command = match.command if match else normalize(text)
            return [VoiceEvent(EVENT_COMMAND, command)] if command else [VoiceEvent(EVENT_TIMEOUT)]
        if match is None:
            return []                                          # Vosk guessed wrong: ignore
        if match.command:
            return [VoiceEvent(EVENT_COMMAND, match.command)]  # "Chico, take me to the kitchen"
        self._command_deadline = self.clock() + self.command_timeout
        return [VoiceEvent(EVENT_WAKE)]                        # "Chico." ... wait for the command


class VoiceListener:
    """Runs a WakeProcessor on a daemon thread. Every public method is for the GAME thread.

    load_engines:    function() -> (spotter, transcribe); slow; runs on the thread
    open_microphone: function(on_block) -> object with start() and close()
    """

    def __init__(self, load_engines=None, open_microphone=None, clock=time.monotonic,
                 make_endpointer=SpeechEndpointer):
        self._make_endpointer = make_endpointer
        if load_engines is None or open_microphone is None:
            from game import voice_engines                     # the real engines (not in tests)
            load_engines = load_engines or voice_engines.load_engines
            open_microphone = open_microphone or voice_engines.Microphone
        self._load_engines = load_engines
        self._open_microphone = open_microphone
        self._clock = clock
        self.events = queue.Queue()
        self._audio = queue.Queue(maxsize=settings.VOICE_QUEUE_BLOCKS)
        self._stop = threading.Event()
        self._muted = threading.Event()
        self._thread = None
        self.dropped_blocks = 0

    # --- Game thread ------------------------------------------------------------------

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        """Start listening. Does nothing if the thread is already running."""
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="chico-voice", daemon=True)
        self._thread.start()

    def set_muted(self, muted):
        """Muted: the microphone is closed (not just ignored). The models stay loaded."""
        if muted:
            self._muted.set()
        else:
            self._muted.clear()

    @property
    def muted(self):
        return self._muted.is_set()

    def poll(self):
        """All events that are ready now. Never waits."""
        events = []
        while True:
            try:
                events.append(self.events.get_nowait())
            except queue.Empty:
                return events

    def stop(self, timeout=2.0):
        """Ask the thread to finish and wait briefly. Returns True if it has finished."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        return not self.running

    # --- Microphone thread ------------------------------------------------------------

    def _on_block(self, block):
        """Called for every audio block. Only queues it; drops the oldest if the queue is full."""
        try:
            self._audio.put_nowait(block)
        except queue.Full:
            self.dropped_blocks += 1
            try:
                self._audio.get_nowait()
                self._audio.put_nowait(block)
            except (queue.Empty, queue.Full):
                pass

    # --- Listener thread --------------------------------------------------------------

    def _run(self):
        microphone = None
        try:
            spotter, transcribe = self._load_engines()
            processor = WakeProcessor(spotter, transcribe, clock=self._clock,
                                      endpointer=self._make_endpointer())
            first = True
            while not self._stop.is_set():
                if self._muted.is_set():
                    if microphone is not None:
                        microphone.close()
                        microphone = None
                        self._drain()
                        self.events.put(VoiceEvent(EVENT_MUTED))
                    self._stop.wait(0.1)
                    continue
                if microphone is None:                         # open (or re-open) the one stream
                    microphone = self._open_microphone(self._on_block)
                    microphone.start()
                    if first:
                        self.events.put(VoiceEvent(EVENT_READY))
                        first = False
                try:
                    block = self._audio.get(timeout=0.1)
                except queue.Empty:
                    events = processor.tick()
                else:
                    events = processor.feed(block)
                for event in events:
                    self.events.put(event)
        except Exception as error:
            from game.voice_engines import VoiceUnavailable
            message = str(error) if isinstance(error, VoiceUnavailable) else \
                "Voice is off: something went wrong with the microphone or speech engine."
            self.events.put(VoiceEvent(EVENT_ERROR, message))
        finally:
            if microphone is not None:
                try:
                    microphone.close()
                except Exception:
                    pass
            self._drain()
            self.events.put(VoiceEvent(EVENT_STOPPED))

    def _drain(self):
        while True:
            try:
                self._audio.get_nowait()
            except queue.Empty:
                return
