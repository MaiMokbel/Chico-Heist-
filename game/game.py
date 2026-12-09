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
from game.camera import Camera
from game.chat_ui import SPEAKER_SYSTEM, ChatBox
from game.chico import Chico, World
from game.difficulty import apply_difficulty
from game.input import any_movement_key, movement_from_keys
from game.interaction import FeedbackLog, build_hud, update_world
from game.levels import (
    LEVEL_COUNT,
    get_level,
    level_number_from_environment,
    level_requested_by_environment,
)
from game.menu import (
    ITEM_BACK,
    ITEM_CAMERA,
    ITEM_DARKNESS,
    ITEM_DIFFICULTY,
    ITEM_GENERATED,
    ITEM_LEVELS,
    ITEM_QUIT,
    ITEM_SETTINGS,
    ITEM_SOUND,
    ITEM_START,
    ITEM_VOICE,
    LEVEL_ITEMS,
    MAIN_ITEMS,
    SETTINGS_ITEMS,
    Menu,
    Options,
    change_option,
    label,
    level_number,
)
from game.player import Player
from game.render.renderer import Renderer
from game.sound import (
    CAUGHT,
    MENU_MOVE,
    MENU_SELECT,
    SPOTTED,
    SoundPlayer,
    sound_events,
    take_snapshot,
)
from game.voice import ACTION_ADVICE, VoiceController
from game.world.generated_level import GENERATED_LEVEL_NUMBER
from game.world.level_designer import LevelGenerator


# Phase 12: what the game is showing. Only STATE_PLAYING runs the world, Chico,
# the chat, voice commands and click-to-walk.
STATE_MENU = "menu"
STATE_SETTINGS = "settings"
STATE_LEVELS = "levels"
STATE_GENERATING = "generating"      # waiting for Gemini to design a level

ZOOM_IN_KEYS = (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS)   # '=' is '+' without Shift
ZOOM_OUT_KEYS = (pygame.K_MINUS, pygame.K_KP_MINUS)
STATE_PLAYING = "playing"


class Game:
    voice = None                     # VoiceController (Phase 8); None means no voice at all
    level_number = 1                 # Phase 11: the level being played (1 = the house)
    state = STATE_PLAYING            # Phase 12: __init__ starts on STATE_MENU
    options = None                   # Phase 12: Options (difficulty, voice); None = the defaults
    sounds = None                    # Phase 13: SoundPlayer; None = no sound at all
    level_generator = None           # Generated Level: LevelGenerator (Gemini on its own thread)
    generated_level = None           # the Level it made, played as level GENERATED_LEVEL_NUMBER
    menu_message = None              # a note under the main menu's subtitle ...
    menu_message_left = 0.0          # ... for this many more seconds
    camera = None                    # the Follow camera (only used when Settings say Follow)
    minimap_visible = True           # the minimap (Follow only); M shows/hides it

    def __init__(self):
        pygame.init()
        try:
            # Darkness mode keeps its light mask in the alpha channel, so ask for 8 alpha bits.
            pygame.display.gl_set_attribute(pygame.GL_ALPHA_SIZE, 8)
            try:
                pygame.display.set_mode(
                    (settings.WINDOW_WIDTH, settings.WINDOW_HEIGHT),
                    pygame.OPENGL | pygame.DOUBLEBUF,
                )
            except pygame.error:                 # no window with alpha here: the usual one
                pygame.display.gl_set_attribute(pygame.GL_ALPHA_SIZE, 0)
                pygame.display.set_mode(
                    (settings.WINDOW_WIDTH, settings.WINDOW_HEIGHT),
                    pygame.OPENGL | pygame.DOUBLEBUF,
                )
            pygame.display.set_caption(settings.WINDOW_TITLE)
            self.renderer = Renderer(settings.WINDOW_WIDTH, settings.WINDOW_HEIGHT)
            self.level_number = level_number_from_environment()   # SNEAKY_LEVEL=2 for testing
            self.tilemap = self.level.build_tilemap()
            self.renderer.load_map(self.tilemap, self.level.floor_colors)
            self.player = Player.from_tilemap(self.tilemap)
            self.guards = apply_difficulty(self.level.build_guards(self.tilemap))
            self.mission = self.level.build_mission(self.tilemap)
            self.camera = Camera(settings.WINDOW_WIDTH, settings.WINDOW_HEIGHT,
                                 self.tilemap.pixel_width, self.tilemap.pixel_height)
            self.camera.snap_to(self.player.x, self.player.y)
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
        self.level_generator = LevelGenerator.from_environment()   # nothing runs until start()
        self._chico_world = World(self.tilemap, self.player, self.guards,
                                  self.mission, self.autowalk)
        # Voice (Phase 8): listens on its own thread; models load there, never here.
        self.voice = VoiceController()
        self.sounds = SoundPlayer()          # Phase 13: made once now; silent if there is no audio
        self.sounds.start()
        message = self.voice.start()
        if message:
            self.chat.log.add(SPEAKER_SYSTEM, message)
        # Start menu (Phase 12). A valid SNEAKY_LEVEL skips it and plays that level at once.
        self.options = Options(darkness_supported=self.renderer.darkness_supported)
        self.main_menu = Menu(MAIN_ITEMS)
        self.settings_menu = Menu(SETTINGS_ITEMS)
        self.level_menu = Menu(LEVEL_ITEMS)
        self.state = STATE_PLAYING if level_requested_by_environment() else STATE_MENU
        self.clock = pygame.time.Clock()
        self.running = True
        self._is_shut_down = False
        self._fps_timer = 0.0

    @property
    def level(self):
        """The current Level (its data: map, guards, loot ...)."""
        if self.level_number == GENERATED_LEVEL_NUMBER and self.generated_level is not None:
            return self.generated_level
        return get_level(self.level_number)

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
            elif self.state == STATE_GENERATING:
                self._handle_generating_event(event)
            elif self.state != STATE_PLAYING:
                self._handle_menu_event(event)                   # menu or settings screen
            elif event.type == pygame.KEYDOWN:
                if self.chat.is_open:
                    self._handle_chat_key(event)                 # keys belong to the chat now
                elif event.key == pygame.K_ESCAPE:
                    self.main_menu.selected = 0
                    self.state = STATE_MENU                      # back to the main menu
                elif event.key == pygame.K_e:
                    self._interact_requested = True
                elif event.key == pygame.K_m:
                    self.minimap_visible = not self.minimap_visible  # the chat is closed here
                elif event.key in ZOOM_IN_KEYS + ZOOM_OUT_KEYS and self._camera_follows():
                    self.camera.change_zoom(1 if event.key in ZOOM_IN_KEYS else -1)
                elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    if self.mission.is_complete and self.level_number < LEVEL_COUNT:
                        self.start_level(self.level_number + 1)   # level complete: the next one
                    else:
                        self.chat.open_chat()
                elif event.key == pygame.K_h:
                    self.chat.open_advice()                      # pauses the game
                    swallow_h = True
                    self.chico.ask_advice(self._chico_world)
                elif event.key == pygame.K_v and self.voice is not None:
                    self._show(self.voice.toggle_mute())         # mute / unmute the microphone
                elif (event.key == pygame.K_g and self.mission.is_over
                      and self.level_number == GENERATED_LEVEL_NUMBER):
                    self._start_generating()                     # a new generated level
                elif event.key == pygame.K_r and self.mission.is_over:
                    if self.mission.is_complete and self.level_number == LEVEL_COUNT:
                        self.start_level(1)                      # won the game: from level 1 again
                    else:
                        self.restart_level()                     # caught or escaped: this level again
            elif event.type == pygame.TEXTINPUT:
                if swallow_h and event.text.lower() == "h":
                    swallow_h = False                            # the H that opened advice mode
                elif self.chat.accepts_text:
                    self.chat.add_text(event.text)
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                self._click_pos = event.pos
            elif (event.type == pygame.MOUSEWHEEL and self._camera_follows()
                  and not self.chat.accepts_text):
                self.camera.change_zoom(event.y)                 # wheel up = zoom in
        pressed = pygame.key.get_pressed()
        if self.state != STATE_PLAYING:   # on the menu nobody walks
            self.player.set_direction(0, 0)
            self._manual_input = False
        elif self.chat.accepts_text:   # typing: W must not walk and must not cancel a walk
            self.player.set_direction(0, 0)
            self._manual_input = False
        else:
            self.player.set_direction(*movement_from_keys(pressed))
            self._manual_input = any_movement_key(pressed)

    # --- Phase 12: the start menu and settings screen ------------------------------------

    @property
    def current_menu(self):
        if self.state == STATE_SETTINGS:
            return self.settings_menu
        if self.state == STATE_LEVELS:
            return self.level_menu
        return self.main_menu

    def _handle_menu_event(self, event):
        """Keys and the mouse on the menu: Up/Down or W/S move, Enter or a click chooses,
        Left/Right (A/D) change a setting, Esc goes back (and quits from the main menu)."""
        menu = self.current_menu
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_w):
                menu.move(-1)
                self._play(MENU_MOVE)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                menu.move(1)
                self._play(MENU_MOVE)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._choose(menu.current)
            elif event.key in (pygame.K_LEFT, pygame.K_a, pygame.K_RIGHT, pygame.K_d):
                if self.state == STATE_SETTINGS:
                    step = -1 if event.key in (pygame.K_LEFT, pygame.K_a) else 1
                    self._change_setting(menu.current, step)
                    self._play(MENU_MOVE)
            elif event.key == pygame.K_ESCAPE:
                if self.state in (STATE_SETTINGS, STATE_LEVELS):
                    self.state = STATE_MENU
                else:
                    self.running = False
        elif event.type == pygame.MOUSEMOTION:
            old = menu.selected
            menu.hover(event.pos, settings.WINDOW_WIDTH)
            if menu.selected != old:
                self._play(MENU_MOVE)                    # only when the highlight really moves
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            item = menu.hover(event.pos, settings.WINDOW_WIDTH)
            if item is not None:
                self._choose(item)

    def _choose(self, item):
        """Enter or a click on a menu button."""
        self._play(MENU_SELECT)
        if item == ITEM_START:
            self.start_level(1)
            self.state = STATE_PLAYING
        elif item == ITEM_GENERATED:
            self._start_generating()
        elif item == ITEM_LEVELS:
            self.level_menu.selected = 0
            self.state = STATE_LEVELS
        elif level_number(item) is not None:
            self.start_level(level_number(item))
            self.state = STATE_PLAYING
        elif item == ITEM_SETTINGS:
            self.settings_menu.selected = 0
            self.state = STATE_SETTINGS
        elif item == ITEM_QUIT:
            self.running = False                     # run() then shuts down as usual
        elif item in (ITEM_DIFFICULTY, ITEM_VOICE, ITEM_SOUND, ITEM_DARKNESS, ITEM_CAMERA):
            self._change_setting(item, 1)
        elif item == ITEM_BACK:
            self.state = STATE_MENU

    # --- Generated Level: a level designed by Gemini ----------------------------------

    def _start_generating(self):
        """Ask Gemini for a new level (menu or G). Never waits: a thread does the work."""
        if self.level_generator is not None:
            self.level_generator.start()         # already busy: keep the running generation
        self.state = STATE_GENERATING

    def _handle_generating_event(self, event):
        """Only Esc does something while generating: cancel and go back to the main menu."""
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            if self.level_generator is not None:
                self.level_generator.cancel()    # a late answer is ignored
            self.main_menu.selected = 0
            self.state = STATE_MENU

    def _poll_generator(self):
        """Pick up a finished generation, if there is one. Never waits."""
        result = self.level_generator.take_result() if self.level_generator is not None else None
        if result is None:
            return
        level, message = result
        if level is None:                        # nothing to play: say why on the main menu
            self.main_menu.selected = 0
            self.state = STATE_MENU
            self.menu_message = message
            self.menu_message_left = settings.MENU_MESSAGE_TIME
            return
        self.generated_level = level
        self.start_level(GENERATED_LEVEL_NUMBER, message)
        self.state = STATE_PLAYING

    def _change_setting(self, item, step):
        if change_option(item, self.options, step) and item == ITEM_VOICE and self.voice is not None:
            self.voice.set_voice_on(self.options.voice_on)     # Off = microphone closed (mute)
        if item == ITEM_SOUND and self.sounds is not None:
            self.sounds.enabled = self.options.sound_on         # Off = no sounds at all
        if item == ITEM_DARKNESS:
            self.renderer.set_darkness(self.options.darkness_on)   # kept for every level
        if item == ITEM_CAMERA and self.camera is not None:
            self.camera.snap_to(self.player.x, self.player.y)      # back in play: start on the thief

    def _play(self, name):
        """Play one sound effect (Phase 13). Never waits; nothing if sound is off or missing."""
        if self.sounds is not None:
            self.sounds.play(name)

    def _play_world_sounds(self, before):
        """Sounds for what this frame changed: loot, hiding, spotted, caught, level done.
        The Follow camera shakes on the same "spotted" and "caught" changes."""
        if self.sounds is None and not self._camera_follows():
            return
        after = take_snapshot(self.mission, self.player, self.guards)
        events = sound_events(before, after, self.level_number == LEVEL_COUNT)
        if self.sounds is not None:
            self.sounds.play_events(events)
        if self._camera_follows():
            if SPOTTED in events:
                self.camera.add_trauma(settings.CAMERA_TRAUMA_SPOTTED)
            if CAUGHT in events:
                self.camera.add_trauma(settings.CAMERA_TRAUMA_CAUGHT)

    def _camera_follows(self):
        """True when Settings say Follow (the camera then zooms in on the thief)."""
        return self.camera is not None and self.options is not None and self.options.camera_follow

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

    def restart_level(self):
        """Start the level again (R after being caught or escaping). Phase 9.

        Everything that belongs to one play-through is built anew, and everything
        that pointed at the old objects is replaced: Chico's World and autopilot,
        the walker, and any Gemini answer or voice command still on its way.
        The map, the window, the chat log, Gemini and the voice models stay.
        """
        self._start_play("New attempt! Good luck.")

    def start_level(self, number, message=None):
        """Load level `number` and start it fresh (Phase 11): a new map, then the same
        clean start as restart_level (new thief, guards, loot, walker and Chico World).
        GENERATED_LEVEL_NUMBER plays self.generated_level, with its own message."""
        self.level_number = number
        self.tilemap = self.level.build_tilemap()
        self.renderer.load_map(self.tilemap, self.level.floor_colors)
        self._start_play(message or f"Level {number}/{LEVEL_COUNT}: {self.level.name}. Good luck!")

    def _start_play(self, message):
        """Build everything for one play-through of the current level on self.tilemap."""
        self.player = Player.from_tilemap(self.tilemap)
        difficulty = self.options.difficulty if self.options else settings.DEFAULT_DIFFICULTY
        self.guards = apply_difficulty(self.level.build_guards(self.tilemap), difficulty)
        self.mission = self.level.build_mission(self.tilemap)
        if self.camera is not None:                  # start on the thief: never swoop across the map
            self.camera.set_map_size(self.tilemap.pixel_width, self.tilemap.pixel_height)
            self.camera.snap_to(self.player.x, self.player.y)
        self.autowalk = AutoWalker()
        self.feedback = FeedbackLog()
        self.interaction = None
        self._interact_requested = False
        self._click_pos = None
        self._chico_world = World(self.tilemap, self.player, self.guards,
                                  self.mission, self.autowalk)
        self.chico.start_new_level()                 # new autopilot; a late Gemini reply is ignored
        if self.chat.paused:
            self.chat.close()                        # leave advice mode
        self._show(message)
        self._drop_voice_commands()                       # commands from before the restart

    def _drop_voice_commands(self):
        """Throw away waiting voice commands, but still show voice notes (errors)."""
        if self.voice is not None:
            _old_commands, messages = self.voice.poll()
            for message in messages:
                self.chat.log.add(SPEAKER_SYSTEM, message)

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
            # The same path as typed chat, with the same manual_input flag:
            # a held movement key still wins over a spoken move. Chico's answer, plan,
            # steps and refusals reach the HUD through chico.update() (also when they
            # arrive later from Gemini), shown after what was heard.
            self.chico.heard(action.text)
            self.chico.ask(action.text, self._chico_world, manual_input=self._manual_input,
                           source="voice")

    def update(self, delta_time):
        if self.state == STATE_GENERATING:
            self._poll_generator()               # may switch to playing (or back to the menu)
        if self.state != STATE_PLAYING:
            self.menu_message_left = max(0.0, self.menu_message_left - delta_time)
            if self.menu_message_left == 0.0:
                self.menu_message = None
            self._drop_voice_commands()          # on the menu: no world, no Chico, no voice commands
            return
        self._handle_voice()
        if not self.chat.paused:     # advice mode: the thief and the guards stand still
            # Chico first: his autopilot may start a walk or "press E" this frame.
            # Never waits on Gemini: it only picks up answers that are already there.
            chico_presses_e = self.chico.update(
                self._chico_world, manual_input=self._manual_input,
                feedback=self.feedback, delta_time=delta_time)
            click_map_pos = None
            if self._click_pos is not None and self._camera_follows():
                click_map_pos = self.camera.screen_to_map(*self._click_pos)   # zoomed view
            elif self._click_pos is not None:
                click_map_pos = screen_to_map(self._click_pos, self.renderer.map_offset)
            outcome = update_autowalk(
                self.autowalk, self.tilemap, self.player, self.mission, delta_time,
                manual_input=self._manual_input, click_map_pos=click_map_pos,
                feedback=self.feedback,
            )
            if outcome in (CLICK_STARTED, CLICK_ALREADY_THERE):
                self.chico.release_walk()        # a click replaced Chico's walk: it's the player's now
            before = take_snapshot(self.mission, self.player, self.guards)      # Phase 13: sounds
            self.interaction = update_world(
                self.tilemap, self.player, self.guards, self.mission, self.feedback,
                delta_time, interact_requested=self._interact_requested or chico_presses_e,
            )
            self._play_world_sounds(before)
        else:
            # Paused: collect Gemini's answers only; the autopilot stands still too.
            self.chico.update(self._chico_world, feedback=self.feedback, paused=True)
        if self.chico.take_started_action():
            self.chat.continue_in_chat()         # Chico took over: unpause, keep the chat open
        if self._camera_follows():                       # glide after the thief, fade the shake
            self.camera.set_target(self.player.x, self.player.y)
            self.camera.update(delta_time)
        if self.mission.is_caught and self.autowalk.is_active:
            self.autowalk.cancel("caught")       # game over: no route left on screen
        self._fps_timer += delta_time
        if self._fps_timer >= 1.0:
            self._fps_timer = 0.0
            fps = self.clock.get_fps()
            pygame.display.set_caption(f"{settings.WINDOW_TITLE} - {fps:.0f} FPS")

    def draw(self):
        # Menus and the generating screen always show the whole map.
        follow = self.state == STATE_PLAYING and self._camera_follows()
        self.renderer.set_camera(self.camera if follow else None)
        if self.state == STATE_GENERATING:
            self._draw_generating()
            return
        if self.state != STATE_PLAYING:
            self._draw_menu()
            return
        self.renderer.begin_frame()
        self.renderer.draw_ground()
        self.renderer.draw_vision_cones(self.guards)
        self.renderer.draw_foreground()
        self.renderer.draw_mission_world(self.mission, self.feedback)
        self.renderer.draw_route(self.autowalk, self.player)
        self.renderer.draw_guards(self.guards)
        self.renderer.draw_player(self.player)
        self.renderer.draw_alerts(self.guards, self.player)
        self.renderer.draw_darkness(self.guards, self.player, self.mission)   # before the HUD
        if self._camera_follows() and self.minimap_visible:      # after darkness: never dark
            self.renderer.draw_minimap(self.guards, self.player, self.mission, self.camera)
        hud = build_hud(self.mission, self.player, self.guards, self.interaction, self.feedback,
                        self.level_number, LEVEL_COUNT, self.level.name)
        self.renderer.draw_hud(hud)
        self.renderer.draw_chat(self.chat, thinking=self.chico.busy, online=self.chico.online,
                                status=self.chico.status,
                                voice=None if self.voice is None else self.voice.status)
        pygame.display.flip()

    def _draw_menu(self):
        """The map, dimmed, behind the menu buttons (Phase 12)."""
        self.renderer.begin_frame()
        self.renderer.draw_ground()
        self.renderer.draw_foreground()
        menu = self.current_menu
        if self.state == STATE_SETTINGS:
            subtitle = "Settings (kept until you close the game)"
            hint = "Up/Down choose, Enter or Left/Right change, Esc goes back"
        elif self.state == STATE_LEVELS:
            subtitle = "Choose a level"
            hint = "Up/Down and Enter, or use the mouse. Esc goes back"
        else:
            subtitle = "Sneak in, grab the loot, get out - with Chico's help"
            hint = "Up/Down or W/S and Enter, or use the mouse. Esc quits."
        self.renderer.draw_menu(menu, [label(item, self.options) for item in menu.items],
                                "SNEAKY HEIST", subtitle, hint,
                                message=self.menu_message if self.state == STATE_MENU else None)
        pygame.display.flip()

    def _draw_generating(self):
        """The dimmed map with "Generating level..." while Gemini designs one."""
        self.renderer.begin_frame()
        self.renderer.draw_ground()
        self.renderer.draw_foreground()
        generator = self.level_generator
        attempt = max(1, generator.attempt) if generator is not None else 1
        attempts = generator.attempts if generator is not None else 1
        self.renderer.draw_status_screen(
            "Generating level...",
            [f"Asking Gemini - attempt {attempt}/{attempts}{self.renderer.thinking_dots()}"],
            "Esc cancels")
        pygame.display.flip()

    def shutdown(self):
        self.running = False
        if self._is_shut_down:
            return
        self._is_shut_down = True
        if self.voice is not None:
            self.voice.shutdown()                # release the microphone first
        self.chico.shutdown()
        if self.level_generator is not None:
            self.level_generator.cancel()        # a daemon thread: closing never waits on it
        self.renderer.shutdown()
        pygame.quit()
