"""Loot and the mission objective: plain game data and rules, no OpenGL.

A Mission knows which loot exists, which has been collected, how much value
is needed to finish, and whether the mission is complete. It knows nothing
about where the player is: game/interaction.py decides WHEN something may be
collected or used and then tells the Mission what happened.

Positions of loot and hiding spots are tile coordinates (x, y), like the rest
of the map data. This file also holds the checks that keep that data honest
(find_loot_problems, find_hiding_spot_problems), in the same spirit as
guard.find_route_problems.
"""

import math
from collections import deque
from dataclasses import dataclass

from game import settings

MISSION_ACTIVE = "active"
MISSION_COMPLETE = "complete"
MISSION_CAUGHT = "caught"        # a guard caught the thief: game over (Phase 7)

# What Mission.try_exit() can answer.
EXIT_COMPLETE = "complete"
EXIT_INSUFFICIENT = "insufficient"
EXIT_ALREADY_COMPLETE = "already_complete"
EXIT_CAUGHT = "caught"

LOOT_NAMES = {
    "cash": "cash stack",
    "watch": "gold watch",
    "gem": "gem",
    "gold_bar": "gold bar",
}


@dataclass(frozen=True, kw_only=True)
class LootItem:
    """One collectible. (x, y) is the tile it sits on; `value` is its worth."""

    id: str
    type: str
    x: int
    y: int
    value: int

    @property
    def name(self):
        return LOOT_NAMES.get(self.type, self.type)


@dataclass(frozen=True, kw_only=True)
class HidingSpot:
    """A place to hide: the tile the thief crouches on beside a piece of furniture.

    `furniture_id` must name a SOLID piece of furniture that the tile touches.
    The furniture is what gives cover: it blocks the guards' line of sight
    exactly as it does for everything else (see vision.py).
    """

    id: str
    furniture_id: str
    x: int
    y: int


class Mission:
    def __init__(self, loot, hiding_spots, required_value):
        self.loot = tuple(loot)
        self.hiding_spots = tuple(hiding_spots)
        self.required_value = required_value
        self.state = MISSION_ACTIVE
        self._collected = []  # LootItems in the order they were picked up

    # --- Readouts -----------------------------------------------------------

    @property
    def is_complete(self):
        return self.state == MISSION_COMPLETE

    @property
    def is_caught(self):
        return self.state == MISSION_CAUGHT

    @property
    def is_over(self):
        """True once the game has ended either way (escaped or caught)."""
        return self.state != MISSION_ACTIVE

    @property
    def collected_items(self):
        return list(self._collected)

    @property
    def collected_count(self):
        return len(self._collected)

    @property
    def collected_value(self):
        return sum(item.value for item in self._collected)

    @property
    def total_count(self):
        return len(self.loot)

    @property
    def total_value(self):
        return sum(item.value for item in self.loot)

    @property
    def remaining_loot(self):
        """Loot still lying around (not yet collected), in the original order."""
        taken = {item.id for item in self._collected}
        return [item for item in self.loot if item.id not in taken]

    @property
    def requirement_met(self):
        return self.collected_value >= self.required_value

    @property
    def shortfall(self):
        """How much more value is needed (0 once the requirement is met)."""
        return max(0, self.required_value - self.collected_value)

    @property
    def progress(self):
        """Fraction of the required value collected, from 0.0 to 1.0."""
        if self.required_value <= 0:
            return 1.0
        return min(1.0, self.collected_value / self.required_value)

    def get_item(self, item_id):
        for item in self.loot:
            if item.id == item_id:
                return item
        raise KeyError(item_id)

    def get_spot(self, spot_id):
        for spot in self.hiding_spots:
            if spot.id == spot_id:
                return spot
        raise KeyError(spot_id)

    # --- Changes ------------------------------------------------------------

    def collect(self, item_id):
        """Pick up an item. Returns True if it was collected just now.

        An item can only be collected once, unknown IDs do nothing, and
        nothing can be collected after the mission is over (complete or caught).
        """
        if self.is_over:
            return False
        item = next((item for item in self.remaining_loot if item.id == item_id), None)
        if item is None:
            return False
        self._collected.append(item)
        return True

    def try_exit(self):
        """The thief tries to leave. Completes the mission if enough loot was taken."""
        if self.is_complete:
            return EXIT_ALREADY_COMPLETE
        if self.is_caught:
            return EXIT_CAUGHT
        if not self.requirement_met:
            return EXIT_INSUFFICIENT
        self.state = MISSION_COMPLETE
        return EXIT_COMPLETE

    def mark_caught(self):
        """A guard caught the thief. Returns True if this ended the game just now."""
        if self.is_over:
            return False
        self.state = MISSION_CAUGHT
        return True


# --- Checking the data -----------------------------------------------------------

def reachable_tiles(tilemap, start_tile):
    """Every tile a character can walk to from start_tile (stepping edge to edge)."""
    seen = {start_tile}
    queue = deque([start_tile])
    while queue:
        x, y = queue.popleft()
        for step in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            tile = (x + step[0], y + step[1])
            if tile not in seen and tilemap.is_walkable(*tile):
                seen.add(tile)
                queue.append(tile)
    return seen


def find_loot_problems(tilemap, item, reachable):
    """Why an item could not work as placed. Empty list = fine.

    `reachable` is the set from reachable_tiles(): the item must have a tile
    the thief can actually stand on within collecting range.
    """
    problems = []
    if item.value <= 0:
        problems.append("its value must be above zero")
    if tilemap.room_id_at(item.x, item.y) is None:
        problems.append(f"tile ({item.x}, {item.y}) is not inside a room")
        return problems

    tile = tilemap.tile_size
    center_x, center_y = (item.x + 0.5) * tile, (item.y + 0.5) * tile
    reach = math.ceil(settings.INTERACT_RANGE / tile) + 1
    can_reach = any(
        (x, y) in reachable
        and math.hypot((x + 0.5) * tile - center_x, (y + 0.5) * tile - center_y)
        <= settings.INTERACT_RANGE
        for x in range(item.x - reach, item.x + reach + 1)
        for y in range(item.y - reach, item.y + reach + 1)
    )
    if not can_reach:
        problems.append("the thief cannot get close enough to collect it")
    return problems


def find_hiding_spot_problems(tilemap, spot, reachable):
    """Why a hiding spot could not work as placed. Empty list = fine."""
    try:
        furniture = tilemap.get_furniture(spot.furniture_id)
    except KeyError:
        return [f"there is no furniture called '{spot.furniture_id}'"]

    problems = []
    if not furniture.solid:
        problems.append(f"'{furniture.id}' is not solid, so it gives no cover")
    if not tilemap.is_walkable(spot.x, spot.y):
        problems.append(f"tile ({spot.x}, {spot.y}) is blocked, so nobody can stand there")
    elif (spot.x, spot.y) not in reachable:
        problems.append(f"tile ({spot.x}, {spot.y}) cannot be reached from the start")
    if tilemap.room_id_at(spot.x, spot.y) != furniture.room_id:
        problems.append(f"tile ({spot.x}, {spot.y}) is not in the same room as '{furniture.id}'")
    touches = any(abs(spot.x - x) + abs(spot.y - y) == 1 for x, y in furniture.covered_tiles())
    if not touches:
        problems.append(f"tile ({spot.x}, {spot.y}) does not touch '{furniture.id}'")
    return problems
