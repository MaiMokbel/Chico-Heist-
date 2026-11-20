"""The player character (the thief): its position and how it moves.

The Player only holds data and updates it. It does NOT draw itself; the
Renderer reads the player's fields and draws them. It does not read the
keyboard either; the Game class does that and tells the player which way to
go with set_direction().

Positions are in "map pixels": the same coordinates the map is drawn in,
where tile (x, y) starts at x * 32, y * 32.
"""

import math

from game import settings
from game.collision import move_box


class Player:
    def __init__(self, x, y):
        # (x, y) is the CENTER of the player, in map pixels.
        self.x = x
        self.y = y

        # The collision box. It is a little smaller than one tile (32 px), so
        # the player fits through doorways and between furniture.
        self.width = settings.PLAYER_SIZE
        self.height = settings.PLAYER_SIZE

        self.speed = settings.PLAYER_SPEED  # pixels per second

        # Current movement direction: a unit-length vector (length 1), or
        # (0, 0) when standing still. x grows right, y grows DOWN.
        self.direction = (0.0, 0.0)

        # The way the player last moved. Only used so the drawing can show
        # which way the thief is looking; it stays put when we stop.
        self.facing = (0.0, 1.0)

    @classmethod
    def from_tilemap(cls, tilemap, marker_id="player_start"):
        """Create a player standing in the middle of a marker from the map."""
        marker = tilemap.get_marker(marker_id)
        tile = tilemap.tile_size
        x = (marker.x + marker.width / 2) * tile
        y = (marker.y + marker.height / 2) * tile
        return cls(x, y)

    def set_direction(self, dx, dy):
        """Say which way the player wants to go: dx, dy are each -1, 0 or 1.

        The direction is normalized to length 1. Without this, going diagonally
        (1, 1) would cover 1.41 times the distance of going straight (1, 0).
        """
        length = math.hypot(dx, dy)
        if length == 0:
            self.direction = (0.0, 0.0)
        else:
            self.direction = (dx / length, dy / length)
            self.facing = self.direction

    def update(self, delta_time, tilemap):
        """Move for delta_time seconds, stopping at walls and solid furniture.

        distance = speed * time, so the player covers the same ground per
        second whether the game runs at 30 or 144 frames per second.
        """
        if self.direction == (0.0, 0.0):
            return

        distance = self.speed * delta_time
        dx = self.direction[0] * distance
        dy = self.direction[1] * distance
        self.x, self.y = move_box(
            tilemap, self.x, self.y, self.width, self.height, dx, dy
        )
