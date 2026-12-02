"""The security guards: where they start and the routes they patrol.

This is DATA, like house_layout.py. To add or change a guard, edit GUARDS.

Waypoints are tile coordinates (x, y). A guard starts on its first waypoint
and walks straight to each next one, so consecutive waypoints need a clear
straight path between them (walls and solid furniture count as blocked). Use
(x, y, seconds) to wait a different time at one waypoint, e.g. (24, 3, 0) to
walk straight through a corner without stopping.

    guard_kitchen   loops around the kitchen
    guard_living    walks living room -> bedroom and back (ping-pong), through
                    the doorway between them
    guard_hall      walks office -> hallway and back (ping-pong), through the
                    office/hallway door; it begins deep in the office so the
                    thief, who starts in the hallway, has time to move

All three chase the thief when they see them (chases=True, Phase 9).
"""

import logging

from game.guard import Guard, GuardConfig

logger = logging.getLogger(__name__)

GUARDS = [
    GuardConfig(
        id="guard_kitchen",
        waypoints=((2, 4), (11, 4), (11, 10), (2, 10)),
        wait_time=0.8,
        chases=True,
    ),
    GuardConfig(
        id="guard_living",
        waypoints=((15, 3), (24, 3, 0), (24, 6, 0), (33, 6, 0), (33, 10)),
        ping_pong=True,
        wait_time=1.5,
        speed=70,
        vision_range=192,
        vision_angle=50,
        chases=True,
    ),
    GuardConfig(
        id="guard_hall",
        waypoints=((8, 18), (8, 14, 0), (17, 14, 0), (17, 17, 0), (22, 17, 0), (36, 17)),
        ping_pong=True,
        wait_time=1.5,
        speed=90,
        vision_angle=60,
        chases=True,
    ),
]


def build_guards(tilemap, configs=GUARDS):
    """Create a Guard for each config, reporting problems instead of hiding them.

    * A guard whose route is blocked or unreachable is still created, but it
      stands still (it never walks through obstacles) and each problem is logged.
    * A guard that cannot even be placed (no waypoints, or its first waypoint
      is inside an obstacle) or that repeats another guard's ID is skipped,
      and the reason is logged.
    """
    guards = []
    seen_ids = set()
    for config in configs:
        if config.id in seen_ids:
            logger.error("Guard '%s' skipped: another guard already uses this ID", config.id)
            continue
        try:
            guard = Guard(config, tilemap)
        except ValueError as error:
            logger.error("Guard skipped: %s", error)
            continue
        seen_ids.add(config.id)
        for problem in guard.route_problems:
            logger.warning("Guard '%s' will not patrol: %s", guard.id, problem)
        guards.append(guard)
    return guards
