"""Sound effects (Phase 13). Made in code with numpy, played with pygame.mixer.

No audio files: every sound is a few sine tones with a soft start and end,
generated ONCE at startup and kept in memory. Playing one is a single
non-blocking Sound.play() call, so the game loop never waits.

Game takes a SoundSnapshot before and after each world update, and
sound_events() turns the difference into sound names:

    before = take_snapshot(mission, player, guards)
    ... update_world(...) ...
    sounds.play_events(sound_events(before, take_snapshot(...), final_level))

If there is no audio device (or the mixer fails), SoundPlayer logs one line
and stays silent; the game runs exactly the same.
"""

import logging
import math
import time
from dataclasses import dataclass

import numpy as np
import pygame

from game import settings

logger = logging.getLogger(__name__)

LOOT = "loot"
SPOTTED = "spotted"
CAUGHT = "caught"
HIDE = "hide"
UNHIDE = "unhide"
LEVEL_COMPLETE = "level_complete"
WIN = "win"
MENU_MOVE = "menu_move"
MENU_SELECT = "menu_select"

SOUND_NAMES = (LOOT, SPOTTED, CAUGHT, HIDE, UNHIDE, LEVEL_COMPLETE, WIN, MENU_MOVE, MENU_SELECT)


# --- Making the sounds (numbers only, no audio device needed) ---------------------------

def _sweep(start_hz, end_hz, seconds, rate):
    """A sine tone gliding from start_hz to end_hz, as floats in -1..1."""
    count = int(seconds * rate)
    freq = np.linspace(start_hz, end_hz, count)
    phase = 2 * math.pi * np.cumsum(freq) / rate
    return np.sin(phase) + 0.25 * np.sin(2 * phase)          # a little 2nd harmonic: "cartoon"


def _fade(wave, rate, attack=0.005, release=0.04):
    """Soft start and end, so a sound never starts or stops with a click."""
    count = len(wave)
    envelope = np.ones(count)
    a, r = min(count, int(attack * rate)), min(count, int(release * rate))
    if a:
        envelope[:a] = np.linspace(0.0, 1.0, a)
    if r:
        envelope[count - r:] *= np.linspace(1.0, 0.0, r)
    return wave * envelope


def _notes(notes, rate, decay=6.0):
    """Notes one after another: [(hz, seconds), ...], each one ringing down a little."""
    parts = []
    for hz, seconds in notes:
        note = _sweep(hz, hz, seconds, rate)
        note *= np.exp(-decay * np.arange(len(note)) / rate)
        parts.append(_fade(note, rate, release=min(0.03, seconds / 3)))
    return np.concatenate(parts)


def make_waves(rate=settings.SOUND_SAMPLE_RATE, volume=settings.SOUND_VOLUME):
    """Every game sound as a float array (-volume..volume), keyed by name."""
    caught = _sweep(440, 220, 0.6, rate) * (0.65 + 0.35 * np.sin(2 * math.pi * 6 *
                                                                 np.arange(int(0.6 * rate)) / rate))
    raw = {
        LOOT: _notes([(880, 0.1), (1320, 0.15)], rate),
        SPOTTED: _notes([(784, 0.12), (0, 0.04), (1047, 0.14)], rate, decay=3.0),
        CAUGHT: _fade(caught, rate, release=0.1),                       # "wah-wah" going down
        HIDE: _fade(_sweep(600, 250, 0.2, rate), rate, attack=0.03, release=0.08),
        UNHIDE: _fade(_sweep(250, 600, 0.2, rate), rate, attack=0.03, release=0.08),
        LEVEL_COMPLETE: _notes([(523, 0.2), (659, 0.2), (784, 0.2)], rate, decay=3.0),
        WIN: _notes([(523, 0.15), (659, 0.15), (784, 0.15), (1047, 0.55)], rate, decay=2.5),
        MENU_MOVE: _fade(_sweep(1200, 1200, 0.04, rate), rate, attack=0.002, release=0.02),
        MENU_SELECT: _fade(_sweep(900, 600, 0.08, rate), rate, attack=0.002, release=0.03),
    }
    waves = {}
    for name, wave in raw.items():
        peak = float(np.max(np.abs(wave))) or 1.0
        waves[name] = (wave / peak * volume).astype(np.float32)      # the loudest sample = volume
    return waves


def to_samples(wave, channels=1, size=-16):
    """Float wave -> the bytes the mixer expects (16-bit signed, or 32-bit float)."""
    if channels > 1:
        wave = np.repeat(wave[:, None], channels, axis=1)            # same sound in every speaker
    if size == 32:
        return wave.astype(np.float32).tobytes()
    return np.round(wave * 32767).astype(np.int16).tobytes()


# --- Which sounds a frame should play ----------------------------------------------------

@dataclass(frozen=True)
class SoundSnapshot:
    collected: int
    hidden: bool
    caught: bool
    complete: bool
    spotting: frozenset          # ids of the guards spotting the thief right now


def take_snapshot(mission, player, guards):
    return SoundSnapshot(mission.collected_count, player.hidden, mission.is_caught,
                         mission.is_complete, frozenset(g.id for g in guards if g.is_spotting))


def sound_events(before, after, final_level=False):
    """The sounds for what changed between two snapshots (in this order)."""
    names = []
    if after.collected > before.collected:
        names.append(LOOT)
    if after.hidden and not before.hidden:
        names.append(HIDE)
    elif before.hidden and not after.hidden:
        names.append(UNHIDE)
    if after.spotting - before.spotting:          # a guard STARTED spotting (not every frame)
        names.append(SPOTTED)
    if after.caught and not before.caught:
        names.append(CAUGHT)
    if after.complete and not before.complete:
        names.append(WIN if final_level else LEVEL_COMPLETE)
    return names


# --- Playing them ------------------------------------------------------------------------

class SoundPlayer:
    """Plays the game sounds. Silent (never crashing) when there is no audio."""

    def __init__(self, mixer=None, clock=time.monotonic):
        self.mixer = pygame.mixer if mixer is None else mixer
        self.clock = clock
        self.enabled = True          # the Settings screen's Sound: On / Off
        self.available = False       # True once the sounds are loaded into the mixer
        self.sounds = {}
        self._last_spotted = -math.inf

    def start(self):
        """Open the mixer (if pygame.init did not) and make the sounds. Never raises."""
        try:
            if not self.mixer.get_init():
                self.mixer.init(frequency=settings.SOUND_SAMPLE_RATE, size=-16, channels=1)
            rate, size, channels = self.mixer.get_init()
            for name, wave in make_waves(rate).items():
                self.sounds[name] = self.mixer.Sound(buffer=to_samples(wave, channels, size))
            self.available = True
        except Exception as error:                     # no audio device, no driver, ...
            self.sounds, self.available = {}, False
            logger.warning("Sound is off: the audio device could not be used (%s)", error)
        return self.available

    def play(self, name):
        """Start one sound (does not wait). Returns True if it was started."""
        sound = self.sounds.get(name)
        if not self.enabled or not self.available or sound is None:
            return False
        try:
            sound.play()
        except Exception:                              # a device that vanished: just stay quiet
            return False
        return True

    def play_events(self, names):
        """Play each named sound; "spotted" at most once per SOUND_SPOT_COOLDOWN."""
        for name in names:
            if name == SPOTTED:
                now = self.clock()
                if now - self._last_spotted < settings.SOUND_SPOT_COOLDOWN:
                    continue
                self._last_spotted = now
            self.play(name)
