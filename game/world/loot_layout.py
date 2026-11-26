"""The mission data: loot, hiding spots, and how much loot is needed.

This is DATA, like house_layout.py and guard_layout.py. Positions are tile
coordinates (x, y), (0, 0) being the top-left tile.

Loot sits on furniture where that makes sense (a watch on the console table,
gold in the safe). The thief cannot stand ON solid furniture, so he collects
from a tile beside it, as long as he is within INTERACT_RANGE.

A hiding spot is a free tile touching a solid piece of furniture, chosen so
that furniture screens it from most of the room:

    hide_coat_rack    hallway, the dead-end corner beside the coat rack
    hide_office_table office, the nook between the meeting table and the safe
    hide_bed          bedroom, the narrow gap between the bed and the east wall
    hide_armchair     living room, the pocket behind the west armchair

Hiding does not make the thief invisible. A guard with a clear line of sight
to the spot can still see him; only the furniture can block that view.
"""

import logging

from game.mission import (
    HidingSpot,
    LootItem,
    Mission,
    find_hiding_spot_problems,
    find_loot_problems,
    reachable_tiles,
)

logger = logging.getLogger(__name__)

# The minimum loot value needed before the exit will let the thief leave.
# The loot below is worth 1650 in total.
REQUIRED_LOOT_VALUE = 800

LOOT = [
    LootItem(id="kitchen_cash", type="cash", x=8, y=2, value=100),         # kitchen counter
    LootItem(id="living_watch", type="watch", x=19, y=5, value=150),       # living-room coffee table
    LootItem(id="living_gem", type="gem", x=15, y=1, value=250),           # living-room bookshelf
    LootItem(id="bedroom_gem", type="gem", x=33, y=1, value=300),          # bedside table
    LootItem(id="bedroom_cash", type="cash", x=38, y=8, value=150),        # dresser
    LootItem(id="office_gold", type="gold_bar", x=2, y=19, value=400),     # the safe
    LootItem(id="office_cash", type="cash", x=12, y=15, value=200),        # desk
    LootItem(id="hallway_watch", type="watch", x=29, y=13, value=100),     # console table
]

HIDING_SPOTS = [
    HidingSpot(id="hide_coat_rack", furniture_id="hallway_coat_rack", x=20, y=13),
    HidingSpot(id="hide_office_table", furniture_id="office_table", x=2, y=18),
    HidingSpot(id="hide_bed", furniture_id="bed_01", x=38, y=3),
    HidingSpot(id="hide_armchair", furniture_id="living_armchair_01", x=14, y=10),
]


def build_mission(tilemap, loot=LOOT, hiding_spots=HIDING_SPOTS,
                  required_value=REQUIRED_LOOT_VALUE):
    """Create the Mission, reporting problems instead of hiding them.

    Loot or hiding spots that cannot work (duplicate ID, outside a room,
    unreachable, ...) are skipped and the reason is logged. A required value
    larger than all the loot together is also logged, because the mission
    could then never be completed.
    """
    start = tilemap.get_marker("player_start")
    reachable = reachable_tiles(tilemap, (start.x, start.y))

    good_loot, seen_ids = [], set()
    for item in loot:
        problems = ["its ID is already used"] if item.id in seen_ids else \
            find_loot_problems(tilemap, item, reachable)
        if problems:
            logger.error("Loot '%s' skipped: %s", item.id, "; ".join(problems))
            continue
        seen_ids.add(item.id)
        good_loot.append(item)

    good_spots, seen_spot_ids = [], set()
    for spot in hiding_spots:
        problems = ["its ID is already used"] if spot.id in seen_spot_ids else \
            find_hiding_spot_problems(tilemap, spot, reachable)
        if problems:
            logger.error("Hiding spot '%s' skipped: %s", spot.id, "; ".join(problems))
            continue
        seen_spot_ids.add(spot.id)
        good_spots.append(spot)

    mission = Mission(good_loot, good_spots, required_value)
    if required_value > mission.total_value:
        logger.warning("The mission needs %s loot but only %s exists, so it can never "
                       "be completed", required_value, mission.total_value)
    return mission
