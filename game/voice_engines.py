"""The real voice engines: microphone, Vosk and Whisper (Phase 8).

Everything here runs on the voice listener's BACKGROUND thread (or, for the
microphone callback, on PortAudio's own thread). Nothing here touches the game.

The packages are imported only when voice starts, so the game and the tests
run without them. Any problem (package missing, model missing, no microphone)
raises VoiceUnavailable with a short message for the player; the listener then
turns voice off and the game carries on.

Tests never use these classes: they hand the listener fakes instead.
"""

import json
import os

from game import settings

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class VoiceUnavailable(Exception):
    """Voice cannot run. str(error) is a short message for the player."""


def project_path(relative):
    return relative if os.path.isabs(relative) else os.path.join(PROJECT_DIR, relative)


class VoskSpotter:
    """Listens for a POSSIBLE "chico" (stage 1, cheap, every audio block).

    Vosk is limited to the words ["chico", "[unk]"]. feed() returns True when
    "chico" shows up in Vosk's (partial or final) guess. Stage 1 is deliberately
    loose; Whisper checks every candidate afterwards (stage 2). Where a phrase
    ENDS is decided by loudness (voice_listener.SpeechEndpointer), not by Vosk:
    Vosk ended phrases right after "Chico" and cut the commands off.
    """

    def __init__(self, model_dir=settings.VOICE_VOSK_MODEL, rate=settings.VOICE_SAMPLE_RATE):
        path = project_path(model_dir)
        if not os.path.isdir(path):
            raise VoiceUnavailable(f"Voice is off: the Vosk model is missing ({model_dir}).")
        try:
            import vosk
        except ImportError:
            raise VoiceUnavailable("Voice is off: the 'vosk' package is not installed.") from None
        vosk.SetLogLevel(-1)
        try:
            self._model = vosk.Model(path)
        except Exception:
            raise VoiceUnavailable("Voice is off: the Vosk model could not be loaded.") from None
        self._recognizer = vosk.KaldiRecognizer(self._model, rate, json.dumps(["chico", "[unk]"]))

    def feed(self, block):
        if self._recognizer.AcceptWaveform(block):
            text = json.loads(self._recognizer.Result()).get("text", "")
        else:
            text = json.loads(self._recognizer.PartialResult()).get("partial", "")
        return "chico" in text.split()

    def reset(self):
        self._recognizer.Reset()


class WhisperTranscriber:
    """Writes a whole phrase down (stage 2). Calling it is the one 'recognition' step."""

    def __init__(self, model=settings.VOICE_WHISPER_MODEL, model_dir=settings.VOICE_WHISPER_DIR):
        path = project_path(model_dir)
        if not os.path.isdir(path):
            raise VoiceUnavailable(f"Voice is off: the Whisper model is missing ({model_dir}).")
        try:
            import numpy
            from faster_whisper import WhisperModel
        except ImportError:
            raise VoiceUnavailable("Voice is off: 'faster-whisper' or 'numpy' is not installed.") from None
        self._numpy = numpy
        try:
            # local_files_only: never download anything while the game runs.
            self._model = WhisperModel(model, device="cpu", compute_type="int8",
                                       download_root=path, local_files_only=True)
        except Exception:
            raise VoiceUnavailable("Voice is off: the Whisper model could not be loaded.") from None

    def __call__(self, pcm):
        """16-bit mono PCM bytes at VOICE_SAMPLE_RATE -> text ('' if nothing was said)."""
        audio = self._numpy.frombuffer(pcm, dtype=self._numpy.int16).astype(self._numpy.float32) / 32768.0
        segments, _ = self._model.transcribe(audio, language="en", vad_filter=True,
                                             initial_prompt=settings.VOICE_WHISPER_HINT)
        return " ".join(segment.text.strip() for segment in segments)


class Microphone:
    """The input stream. PortAudio calls on_block(bytes) on ITS thread for every block."""

    def __init__(self, on_block, rate=settings.VOICE_SAMPLE_RATE,
                 block_seconds=settings.VOICE_BLOCK_SECONDS, device=None):
        try:
            import sounddevice
        except ImportError:
            raise VoiceUnavailable("Voice is off: the 'sounddevice' package is not installed.") from None
        self._on_block = on_block
        try:
            self._stream = sounddevice.RawInputStream(
                samplerate=rate, blocksize=int(rate * block_seconds), channels=1,
                dtype="int16", device=device, callback=self._callback)
        except Exception:
            raise VoiceUnavailable("Voice is off: no microphone could be opened.") from None

    def _callback(self, data, frames, time_info, status):
        self._on_block(bytes(data))           # copy and hand over; nothing else here

    def start(self):
        try:
            self._stream.start()
        except Exception:
            raise VoiceUnavailable("Voice is off: the microphone could not be started.") from None

    def close(self):
        """Stop and release the device. Safe to call twice."""
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()


def load_engines():
    """Load both speech engines (slow: call on the background thread). May raise VoiceUnavailable."""
    return VoskSpotter(), WhisperTranscriber()
