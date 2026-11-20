"""The Game class: owns the window and runs the main loop.

Game coordinates the application. It creates the Pygame window, handles
events, advances the game by one step, and asks the Renderer to draw. It does
not contain any OpenGL drawing code itself; that lives in game/render/.
"""

import pygame

from game import settings
from game.input import movement_from_keys
from game.player import Player
from game.render.renderer import Renderer
from game.world.guard_layout import build_guards
from game.world.house_layout import build_house


class Game:
    def __init__(self):
        pygame.init()
        try:
            # DOUBLEBUF + OPENGL asks Pygame for a window with an OpenGL
            # context. DOUBLEBUF means we draw on a hidden "back buffer" and
            # swap it to the screen once per frame, which avoids flicker.
            pygame.display.set_mode(
                (settings.WINDOW_WIDTH, settings.WINDOW_HEIGHT),
                pygame.OPENGL | pygame.DOUBLEBUF,
            )
            pygame.display.set_caption(settings.WINDOW_TITLE)

            # The OpenGL context exists now, so the Renderer can set it up.
            self.renderer = Renderer(settings.WINDOW_WIDTH, settings.WINDOW_HEIGHT)

            # The map is plain data; the Renderer reads it and prepares to draw.
            self.tilemap = build_house()
            self.renderer.load_map(self.tilemap)

            # The thief starts on the map's "player_start" marker.
            self.player = Player.from_tilemap(self.tilemap)

            # The security guards, built from the data in guard_layout.py.
            self.guards = build_guards(self.tilemap)
        except Exception:
            # Don't leave a half-initialized Pygame running if setup fails.
            pygame.quit()
            raise

        self.clock = pygame.time.Clock()
        self.running = True
        self._is_shut_down = False

        # Used to show the measured FPS in the window title once per second.
        self._fps_timer = 0.0

    @property
    def player_spotted(self):
        """True while at least one guard has spotted the player."""
        return any(guard.is_spotting for guard in self.guards)

    # --- Main loop ----------------------------------------------------------

    def run(self):
        """Run the game until the player quits, then clean up."""
        try:
            while self.running:
                # Wait just long enough to hold the target FPS. tick() returns
                # the milliseconds since the previous frame: our delta time.
                delta_time = self.clock.tick(settings.FPS) / 1000.0
                delta_time = min(delta_time, settings.MAX_DELTA_TIME)

                self.handle_events()
                self.update(delta_time)
                self.draw()
        finally:
            # Runs even if the loop crashes, so the window always closes.
            self.shutdown()

    def handle_events(self):
        """Read everything the operating system has told us since last frame."""
        for event in pygame.event.get():
            if event.type == pygame.QUIT:  # window close button
                self.running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                self.running = False

        # Movement keys are checked as "is it held down right now?" every
        # frame. Releasing every key gives (0, 0), which stops the player.
        self.player.set_direction(*movement_from_keys(pygame.key.get_pressed()))

    def update(self, delta_time):
        """Advance the game by delta_time seconds.

        Moves the player (stopping at walls and furniture), moves every guard
        along its patrol, lets every guard look for the player, and shows the
        measured frame rate in the title bar, a quick check that the loop
        is running steadily.
        """
        self.player.update(delta_time, self.tilemap)

        # The player moves first, so each guard looks at the player's new position.
        for guard in self.guards:
            guard.update(delta_time, self.tilemap)
            guard.look_for(self.player, self.tilemap, delta_time)

        self._fps_timer += delta_time
        if self._fps_timer >= 1.0:
            self._fps_timer = 0.0
            fps = self.clock.get_fps()
            pygame.display.set_caption(f"{settings.WINDOW_TITLE} - {fps:.0f} FPS")

    def draw(self):
        """Draw one frame."""
        self.renderer.begin_frame()
        # Layers, back to front. The beams go between the floor and the
        # walls/furniture so they never appear to shine through them.
        self.renderer.draw_ground()
        self.renderer.draw_vision_cones(self.guards)
        self.renderer.draw_foreground()
        self.renderer.draw_guards(self.guards)
        self.renderer.draw_player(self.player)
        self.renderer.draw_alerts(self.guards, self.player)

        # Everything above was drawn on the hidden back buffer. flip() swaps
        # it onto the screen. This is the one place Pygame and OpenGL meet
        # at the end of each frame.
        pygame.display.flip()

    # --- Cleanup ------------------------------------------------------------

    def shutdown(self):
        """Free OpenGL resources, then close the window. Safe to call twice."""
        self.running = False
        if self._is_shut_down:
            return
        self._is_shut_down = True

        # The Renderer must free its textures and display list while the
        # OpenGL context still exists, so this comes BEFORE pygame.quit().
        self.renderer.shutdown()
        pygame.quit()
