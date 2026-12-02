"""Was that really someone talking to Chico? Pure text logic, no audio (Phase 8).

The voice listener (voice_listener.py) asks Whisper to write down any phrase in
which Vosk thought it heard "chico". This file then decides, from that text
alone, whether Chico was really addressed, and what the command was.

Whisper often writes the name the way the player pronounces it, so two
patterns are accepted (both were tested on the player's own recordings in
Stage 0 and are frozen; do not change them without testing on NEW audio):

  1. one sound-alike WORD: Chico, Shiku, Shiko, Sheku, Cheeko ...
     (ch/sh + i/ee/ea/e + k/c/ck + o/u/ou/oh). Whole words only, so Chicago,
     chicken and cheeky never count.
  2. "she could" / "she cool" / "is she cool" at the very START of the phrase.
     Ordinary sentences also start like that ("She could do it tomorrow"), so
     this match only counts when the rest of the phrase contains a game word
     from GAME_WORDS: settings.VOICE_GAME_WORDS + every level's room names (the safeguard).
"""

import re
from dataclasses import dataclass

from game import settings
from game.levels import all_room_words

# The game words for the safeguard: the action words from settings plus the room names of
# EVERY level, read from the level data (Phase 11), e.g. "wine cellar" or "foyer".
GAME_WORDS = tuple(dict.fromkeys(settings.VOICE_GAME_WORDS + all_room_words()))

SOUND_ALIKE = re.compile(r"(?<![a-z'])(?:ch|sh)(?:i|ee|ea|e)(?:k|c|ck)(?:o|u|ou|oh)(?![a-z])")
SPLIT_START = re.compile(r"^(?:(?:hey|ok|okay|hmm+|um)[ ,]+)?(?:is )?she (?:could|cool|co)\b")

VIA_WORD = "word"              # matched a sound-alike word
VIA_SHE_COULD = "she_could"    # matched "she could/cool" + a game word


@dataclass(frozen=True)
class WakeMatch:
    """Chico was addressed. `command` is what followed ('' for a lone "Chico")."""

    command: str
    via: str


def normalize(text):
    """Lower case, punctuation turned into spaces, single spaces ('$' and digits kept)."""
    return " ".join(re.sub(r"[^a-z0-9$ ]", " ", str(text).lower()).split())


def has_game_word(text, words=None):
    """True if the text contains one of the game words as a whole word (or phrase)."""
    text = f" {normalize(text)} "
    for word in (GAME_WORDS if words is None else words):
        if f" {word} " in text:
            return True
    return False


def find_wake(text):
    """Return a WakeMatch if the transcript addresses Chico, else None."""
    words = normalize(text)
    match = SOUND_ALIKE.search(words)
    if match:
        return WakeMatch(words[match.end():].strip(), VIA_WORD)
    match = SPLIT_START.search(words)
    if match:
        command = words[match.end():].strip()
        # The safeguard. KNOWN LIMIT (accepted, deliberately not fixed): an ordinary
        # sentence that starts with "She could"/"She cool" AND contains a game word still
        # wakes Chico, e.g. "She could escape tomorrow" (starts the escape objective) or
        # "She could hide if she wanted" (Stage 1 recordings: 2 of 6 such sentences).
        # The common words "lot" and "advise" make it likelier: "She could do a lot".
        if has_game_word(command):
            return WakeMatch(command, VIA_SHE_COULD)
    return None
