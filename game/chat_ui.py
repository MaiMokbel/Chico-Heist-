"""Chico's chat box: the message log, the text being typed and the open/closed
state. Phase 7.

Pure logic, no pygame and no OpenGL, so it is easy to test. The Renderer draws
it (Renderer.draw_chat) and Game feeds it key presses.

Modes:
    MODE_CLOSED  normal play. Keys move the thief and E interacts.
    MODE_CHAT    Enter opened the text box. The game KEEPS RUNNING, but typed
                 letters go into the box (W does not walk, E does not interact).
    MODE_ADVICE  H asked Chico for advice. The game is PAUSED (player and
                 guards stand still) until H or ESC resumes it.
"""

import textwrap
from collections import deque
from dataclasses import dataclass

from game import settings

MODE_CLOSED = "closed"
MODE_CHAT = "chat"
MODE_ADVICE = "advice"

SPEAKER_PLAYER = "you"
SPEAKER_CHICO = "chico"
SPEAKER_SYSTEM = "system"

PREFIXES = {SPEAKER_PLAYER: "You: ", SPEAKER_CHICO: "Chico: ", SPEAKER_SYSTEM: "* "}


@dataclass(frozen=True)
class ChatMessage:
    speaker: str
    text: str


class ChatLog:
    """The last few chat messages, oldest first."""

    def __init__(self, size=settings.CHICO_LOG_SIZE):
        self.messages = deque(maxlen=size)

    def add(self, speaker, text):
        text = " ".join(str(text).split())
        if text:
            self.messages.append(ChatMessage(speaker, text))

    def lines(self, width=settings.CHAT_WRAP_CHARS):
        """Every message wrapped to `width` characters: [(speaker, line), ...]."""
        result = []
        for message in self.messages:
            text = PREFIXES.get(message.speaker, "") + message.text
            for line in textwrap.wrap(text, width) or [""]:
                result.append((message.speaker, line))
        return result

    def last_lines(self, count=settings.CHAT_VISIBLE_LINES, width=settings.CHAT_WRAP_CHARS):
        """The newest `count` wrapped lines (what fits in the panel)."""
        return self.lines(width)[-count:]


class ChatBox:
    """Open/closed state plus the line being typed."""

    def __init__(self):
        self.mode = MODE_CLOSED
        self.text = ""
        self.log = ChatLog()

    # --- State --------------------------------------------------------------------

    @property
    def is_open(self):
        return self.mode != MODE_CLOSED

    @property
    def paused(self):
        """True while the game must stand still (advice mode only)."""
        return self.mode == MODE_ADVICE

    @property
    def accepts_text(self):
        """While open, typed keys belong to the chat, not to the game."""
        return self.is_open

    # --- Opening and closing -------------------------------------------------------

    def open_chat(self):
        if self.mode == MODE_CLOSED:
            self.mode = MODE_CHAT

    def open_advice(self):
        self.mode = MODE_ADVICE

    def continue_in_chat(self):
        """Leave the paused advice mode but keep the chat open (Chico started working)."""
        if self.mode == MODE_ADVICE:
            self.mode = MODE_CHAT

    def close(self):
        """Close the box (and resume the game if it was paused). Unsent text is dropped."""
        self.mode = MODE_CLOSED
        self.text = ""

    # --- Typing --------------------------------------------------------------------

    def add_text(self, typed):
        """Add typed characters, ignoring anything unprintable and beyond the limit."""
        if not self.accepts_text:
            return
        for char in str(typed):
            if char.isprintable() and len(self.text) < settings.CHICO_MAX_INPUT_CHARS:
                self.text += char

    def backspace(self):
        self.text = self.text[:-1]

    def take_text(self):
        """Return the typed line (trimmed) and clear the box."""
        text = self.text.strip()
        self.text = ""
        return text
