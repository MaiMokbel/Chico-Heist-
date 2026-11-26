"""The Game class: owns the window and runs the main loop.

Game coordinates the application. It creates the Pygame window, handles
 events, advances the game by one step, and asks the Renderer to draw.
"""

import pygame

from game import settings
from game.autowalk import (
    CLICK_ALREADY_THERE,
    CLICK_STARTED,
    AutoWalker,
    screen_to_map,
    update_autowalk,
)
from game.chat_ui import SPEAKER_PLAYER, SPEAKER_SYSTEM, ChatBox
from game.chico import Chico, World
from game.input import any_movement_key, movement_from_keys
from game.interaction import FeedbackLog, build_hud, update_world
from game.player import Player
from game.render.renderer import Renderer
from game.voice import ACTION_ADVICE, VoiceController
from game.world.guard_layout import build_guards
from game.world.house_layout import build_house
from game.world.loot_layout import build_mission


class Game:
    voice = None                     # VoiceController (Phase 8); None means no voice at all

    def __init__(self):
        pygame.init()
        try:
            pygame.display.set_mode(
                (settings.WINDOW_WIDTH, settings.WINDOW_HEIGHT),
                pygame.OPENGL | pygame.DOUBLEBUF,
            )
            pygame.display.set_caption(settings.WINDOW_TITLE)
            self.renderer = Renderer(settings.WINDOW_WIDTH, settings.WINDOW_HEIGHT)
            self.tilemap = build_house()
            self.renderer.load_map(self.tilemap)
            self.player = Player.from_tilemap(self.tilemap)
            self.guards = build_guards(self.tilemap)
            self.mission = build_mission(self.tilemap)
        except Exception:
            pygame.quit()
            raise

        self.feedback = FeedbackLog()
        self.interaction = None
        self._interact_requested = False
        self.autowalk = AutoWalker()
        self._click_pos = None       # screen pixel of this frame's left click, if any
        self._manual_input = False   # True while any movement key is held
        # Chico (Phase 7). Gemini runs on Chico's own thread; only this thread changes the game.
        self.chat = ChatBox()
        self.chico = Chico.from_environment(self.chat.log)
        self._chico_world = World(self.tilemap, self.player, self.guards,
                                  self.mission, self.autowalk)
        # Voice (Phase 8): listens on its own thread; models load there, never here.
        self.voice = VoiceController()
        message = self.voice.start()
        if message:
            self.chat.log.add(SPEAKER_SYSTEM, message)
        self.clock = pygame.time.Clock()
        self.running = True
        self._is_shut_down = False
        self._fps_timer = 0.0

    @property
    def player_spotted(self):
        return any(guard.is_spotting for guard in self.guards)

    def run(self):
        try:
            while self.running:
                delta_time = self.clock.tick(settings.FPS) / 1000.0
                delta_time = min(delta_time, settings.MAX_DELTA_TIME)
                self.handle_events()
                self.update(delta_time)
                self.draw()
        finally:
            self.shutdown()

    def handle_events(self):
        self._interact_requested = False
        self._click_pos = None                                   # a click only counts for one frame
        swallow_h = False            # the H that opens advice must not be typed into the box
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
            elif event.type == pygame.KEYDOWN:
                if self.chat.is_open:
                    self._handle_chat_key(event)                 # keys belong to the chat now
                elif event.key == pygame.K_ESCAPE:
                    self.running = False
                elif event.key == pygame.K_e:
                    self._interact_requested = True
                elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.chat.open_chat()
                elif event.key == pygame.K_h:
                    self.chat.open_advice()                      # pauses the game
                    swallow_h = True
                    self.chico.ask_advice(self._chico_world)
                elif event.key == pygame.K_v and self.voice is not None:
                    self._show(self.voice.toggle_mute())         # mute / unmute the microphone
            elif event.type == pygame.TEXTINPUT:
                if swallow_h and event.text.lower() == "h":
                    swallow_h = False                            # the H that opened advice mode
                elif self.chat.accepts_text:
                    self.chat.add_text(event.text)
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                self._click_pos = event.pos
        pressed = pygame.key.get_pressed()
        if self.chat.accepts_text:   # typing: W must not walk and must not cancel a walk
            self.player.set_direction(0, 0)
            self._manual_input = False
        else:
            self.player.set_direction(*movement_from_keys(pressed))
            self._manual_input = any_movement_key(pressed)

    def _handle_chat_key(self, event):
        """A key press while Chico's chat is open. Letters arrive separately as TEXTINPUT."""
        if event.key == pygame.K_ESCAPE:
            self.chat.close()                                    # also resumes from advice mode
        elif event.key == pygame.K_h and self.chat.paused and not self.chat.text:
            self.chat.close()                                    # H resumes from advice mode
        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            text = self.chat.take_text()
            if text:
                self.chico.ask(text, self._chico_world)
            elif not self.chat.paused:
                self.chat.close()                                # Enter on an empty line closes
        elif event.key == pygame.K_BACKSPACE:
            self.chat.backspace()

    def _show(self, message):
        """A short note in the chat log and on the HUD."""
        self.chat.log.add(SPEAKER_SYSTEM, message)
        self.feedback.show_message(message)

    def _handle_voice(self):
        """Spoken commands, exactly like typed ones. Never waits on the voice thread."""
        if self.voice is None:
            return
        actions, messages = self.voice.poll()
        for message in messages:
            self._show(message)
        for action in actions:
            if action.kind == ACTION_ADVICE:                     # "Chico, advice": pause + advice
                if not self.chat.paused:
                    self.chat.open_advice()
                    self.chico.ask_advice(self._chico_world)
                continue
            log = self.chat.log.messages
            before = log[-1] if log else None
            # The same path as typed chat, with the same manual_input flag:
            # a held movement key still wins over a spoken move.
            self.chico.ask(action.text, self._chico_world, manual_input=self._manual_input)
            reply = log[-1] if log else None
            if reply is not None and reply is not before and reply.speaker != SPEAKER_PLAYER:
                self.feedback.show_message(f'"{action.text}" - {reply.text}')
            else:
                self.feedback.show_message(f'You said: "{action.text}"')

    def update(self, delta_time):
        self._handle_voice()
        if not self.chat.paused:     # advice mode: the thief and the guards stand still
            # Chico first: his autopilot may start a walk or "press E" this frame.
            # Never waits on Gemini: it only picks up answers that are already there.
            chico_presses_e = self.chico.update(
                self._chico_world, manual_input=self._manual_input,
                feedback=self.feedback, delta_time=delta_time)
            click_map_pos = None
            if self._click_pos is not None:
                click_map_pos = screen_to_map(self._click_pos, self.renderer.map_offset)
            outcome = update_autowalk(
                self.autowalk, self.tilemap, self.player, self.mission, delta_time,
                manual_input=self._manual_input, click_map_pos=click_map_pos,
                feedback=self.feedback,
            )
            if outcome in (CLICK_STARTED, CLICK_ALREADY_THERE):
                self.chico.release_walk()        # a click replaced Chico's walk: it's the player's now
            self.interaction = update_world(
                self.tilemap, self.player, self.guards, self.mission, self.feedback,
                delta_time, interact_requested=self._interact_requested or chico_presses_e,
            )
        else:
            # Paused: collect Gemini's answers only; the autopilot stands still too.
            self.chico.update(self._chico_world, feedback=self.feedback, paused=True)
        if self.chico.take_started_action():
            self.chat.continue_in_chat()         # Chico took over: unpause, keep the chat open
        if self.mission.is_caught and self.autowalk.is_active:
            self.autowalk.cancel("caught")       # game over: no route left on screen
        self._fps_timer += delta_time
        if self._fps_timer >= 1.0:
            self._fps_timer = 0.0
            fps = self.clock.get_fps()
            pygame.display.set_caption(f"{settings.WINDOW_TITLE} - {fps:.0f} FPS")

    def draw(self):
        self.renderer.begin_frame()
        self.renderer.draw_ground()
        self.renderer.draw_vision_cones(self.guards)
        self.renderer.draw_foreground()
        self.renderer.draw_mission_world(self.mission, self.feedback)
        self.renderer.draw_route(self.autowalk, self.player)
        self.renderer.draw_guards(self.guards)
        self.renderer.draw_player(self.player)
        self.renderer.draw_alerts(self.guards, self.player)
        hud = build_hud(self.mission, self.player, self.guards,
                        self.interaction, self.feedback)
        self.renderer.draw_hud(hud)
        self.renderer.draw_chat(self.chat, thinking=self.chico.busy, online=self.chico.online,
                                status=self.chico.status,
                                voice=None if self.voice is None else self.voice.status)
        pygame.display.flip()

    def shutdown(self):
        self.running = False
        if self._is_shut_down:
            return
        self._is_shut_down = True
        if self.voice is not None:
            self.voice.shutdown()                # release the microphone first
        self.chico.shutdown()
        self.renderer.shutdown()
        pygame.quit()
