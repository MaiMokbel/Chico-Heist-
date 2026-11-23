"""The Game class: owns the window and runs the main loop.

Game coordinates the application. It creates the Pygame window, handles
 events, advances the game by one step, and asks the Renderer to draw.
"""

import pygame

from game import settings
from game.input import movement_from_keys
from game.interaction import FeedbackLog, build_hud, update_world
from game.player import Player
from game.render.renderer import Renderer
from game.world.guard_layout import build_guards
from game.world.house_layout import build_house
from game.world.loot_layout import build_mission


class Game:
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
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    self.running = False
                elif event.key == pygame.K_e:
                    self._interact_requested = True
        self.player.set_direction(*movement_from_keys(pygame.key.get_pressed()))

    def update(self, delta_time):
        self.interaction = update_world(
            self.tilemap, self.player, self.guards, self.mission, self.feedback,
            delta_time, interact_requested=self._interact_requested,
        )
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
        self.renderer.draw_guards(self.guards)
        self.renderer.draw_player(self.player)
        self.renderer.draw_alerts(self.guards, self.player)
        hud = build_hud(self.mission, self.player, self.guards,
                        self.interaction, self.feedback)
        self.renderer.draw_hud(hud)
        pygame.display.flip()

    def shutdown(self):
        self.running = False
        if self._is_shut_down:
            return
        self._is_shut_down = True
        self.renderer.shutdown()
        pygame.quit()
