"""Tile map data and simple queries about it.

This file knows nothing about OpenGL, Pygame, or colors. It only describes
WHAT is in the world and WHERE, using integer tile coordinates (x, y):

    x grows to the right, y grows downward, (0, 0) is the top-left tile.

Because it has no drawing code, the same map can be used by the renderer
today and by collision, guard vision, pathfinding and Chico in later phases.

How the grid is built
---------------------
We do not type the grid out tile by tile. Instead the map is described by:

  * rooms      - rectangles of FLOOR (the walkable interior of each room)
  * doors      - tiles that open a gap in a wall between two rooms
  * furniture  - rectangles of tiles occupied by objects
  * markers    - named spots for future features (exit, player start, ...)

Everything that is not a room floor or a door is a WALL. So walls appear
automatically around and between rooms, and a door can never be a "decoration"
sitting on a wall: it is a real tile that replaces a wall tile.
"""

from dataclasses import dataclass

TILE_WALL = "wall"
TILE_FLOOR = "floor"
TILE_DOOR = "door"


@dataclass(frozen=True, kw_only=True)
class TileRect:
    """A rectangle measured in tiles. Base for rooms, furniture and markers."""

    x: int
    y: int
    width: int = 1
    height: int = 1

    def contains(self, tile_x, tile_y):
        """True if the tile (tile_x, tile_y) is inside this rectangle."""
        return (
            self.x <= tile_x < self.x + self.width
            and self.y <= tile_y < self.y + self.height
        )

    def covered_tiles(self):
        """Every (x, y) tile inside this rectangle."""
        return [
            (tile_x, tile_y)
            for tile_y in range(self.y, self.y + self.height)
            for tile_x in range(self.x, self.x + self.width)
        ]


@dataclass(frozen=True, kw_only=True)
class Room(TileRect):
    """A room. Its rectangle is the FLOOR area; walls surround it.

    label_tile is where the room's name is drawn (the tile it is centered
    on). It is chosen in the layout so the name does not sit under furniture.
    """

    id: str
    name: str
    label_tile: tuple[int, int]


@dataclass(frozen=True, kw_only=True)
class Door:
    """An opening in a wall that joins two rooms.

    `tiles` are the wall positions turned into door tiles (two side by side,
    so there is comfortable room to walk through later).
    """

    id: str
    rooms: tuple[str, str]
    tiles: tuple[tuple[int, int], ...]


@dataclass(frozen=True, kw_only=True)
class Furniture(TileRect):
    """A piece of furniture covering a rectangle of tiles.

    `solid` is metadata for later phases: a solid object will block walking
    (a sofa), a non-solid one will not (a rug). Nothing uses it yet except
    the is_walkable() query below.
    """

    id: str
    type: str
    room_id: str
    solid: bool = True


@dataclass(frozen=True, kw_only=True)
class Marker(TileRect):
    """A named location for future features, e.g. the mission exit."""

    id: str
    type: str
    room_id: str


class TileMap:
    """The house as data: a grid of tile types plus rooms, doors and objects."""

    def __init__(self, *, width, height, tile_size, rooms, doors,
                 furniture=(), markers=()):
        self.width = width
        self.height = height
        self.tile_size = tile_size  # pixels per tile when drawn

        self.rooms = tuple(rooms)
        self.doors = tuple(doors)
        self.furniture = tuple(furniture)
        self.markers = tuple(markers)

        self._rooms_by_id = {room.id: room for room in self.rooms}
        self._furniture_by_id = {item.id: item for item in self.furniture}
        self._markers_by_id = {marker.id: marker for marker in self.markers}

        # Lookup tables filled in by _build_grid().
        self._tiles = [[TILE_WALL] * width for _ in range(height)]
        self._room_id_by_tile = {}
        self._door_by_tile = {}
        self._furniture_by_tile = {}
        self._build_grid()

    # --- Construction -------------------------------------------------------

    def _build_grid(self):
        """Start with all walls, then carve out floors and doors."""
        for room in self.rooms:
            for tile in room.covered_tiles():
                self._require_in_bounds(tile, f"room '{room.id}'")
                tile_x, tile_y = tile
                self._tiles[tile_y][tile_x] = TILE_FLOOR
                self._room_id_by_tile[tile] = room.id

        for door in self.doors:
            for tile in door.tiles:
                self._require_in_bounds(tile, f"door '{door.id}'")
                tile_x, tile_y = tile
                self._tiles[tile_y][tile_x] = TILE_DOOR
                self._door_by_tile[tile] = door

        for item in self.furniture:
            for tile in item.covered_tiles():
                self._require_in_bounds(tile, f"furniture '{item.id}'")
                self._furniture_by_tile.setdefault(tile, []).append(item)

    def _require_in_bounds(self, tile, what):
        if not self.in_bounds(*tile):
            raise ValueError(f"{what} has tile {tile} outside the {self.width}x{self.height} map")

    # --- Size ---------------------------------------------------------------

    @property
    def pixel_width(self):
        return self.width * self.tile_size

    @property
    def pixel_height(self):
        return self.height * self.tile_size

    # --- Tile queries -------------------------------------------------------

    def in_bounds(self, tile_x, tile_y):
        return 0 <= tile_x < self.width and 0 <= tile_y < self.height

    def tile_at(self, tile_x, tile_y):
        """TILE_WALL, TILE_FLOOR or TILE_DOOR. Outside the map counts as wall."""
        if not self.in_bounds(tile_x, tile_y):
            return TILE_WALL
        return self._tiles[tile_y][tile_x]

    def room_id_at(self, tile_x, tile_y):
        """ID of the room whose floor covers this tile, or None.

        Walls and door tiles belong to no room (a door sits between two).
        """
        return self._room_id_by_tile.get((tile_x, tile_y))

    def door_at(self, tile_x, tile_y):
        """The Door covering this tile, or None."""
        return self._door_by_tile.get((tile_x, tile_y))

    def furniture_at(self, tile_x, tile_y):
        """List of furniture covering this tile (a rug can lie under a table)."""
        return list(self._furniture_by_tile.get((tile_x, tile_y), ()))

    def is_walkable(self, tile_x, tile_y):
        """True if a character could stand on this tile.

        Floors and doors are walkable unless solid furniture covers them.
        This only ANSWERS the question; actually stopping a character from
        walking into walls is collision handling, which comes in a later phase.
        """
        if self.tile_at(tile_x, tile_y) == TILE_WALL:
            return False
        return not any(item.solid for item in self.furniture_at(tile_x, tile_y))

    # --- Lookups by ID ------------------------------------------------------

    def get_room(self, room_id):
        return self._rooms_by_id[room_id]

    def get_furniture(self, furniture_id):
        return self._furniture_by_id[furniture_id]

    def get_marker(self, marker_id):
        return self._markers_by_id[marker_id]

    def furniture_in_room(self, room_id):
        return [item for item in self.furniture if item.room_id == room_id]

    def connected_rooms(self, room_id):
        """IDs of the rooms reachable from this room through a single door."""
        neighbours = set()
        for door in self.doors:
            if room_id in door.rooms:
                neighbours.update(r for r in door.rooms if r != room_id)
        return sorted(neighbours)
