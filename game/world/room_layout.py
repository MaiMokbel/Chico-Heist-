"""Random room layouts for generated levels. Pure data, no drawing.

Gemini is bad at exact geometry, so OUR code makes the rooms and doors and Gemini
only fills them in (kinds, furniture, loot, guards, ...):

    rooms, connections = random_layout(random.Random(5))
    print(ascii_map(rooms, connections))

The playable area (generated_level.ROOM_MIN/MAX x/y) is cut into 2-3 rows, and
every row into columns, at random positions. There is always exactly 1 wall tile
between neighbouring rooms and the rooms fill the whole area, so a layout always
passes level_validator's room and door checks.
"""

import random

from game.world import generated_level as gen

MIN_ROOM_WIDTH = 5           # big enough for furniture, a path and a patrol
MIN_ROOM_HEIGHT = 4
MAX_COLUMNS = 6              # (38 + 1) // (5 + 1): 6 rooms of width 5 fill a row
EXTRA_CONNECTIONS = (1, 2)   # loops on top of the spanning tree


def _split(rng, length, parts, minimum):
    """Cut `length` tiles into `parts` sizes >= minimum, with 1 wall tile between them."""
    extra = length - (parts - 1) - parts * minimum
    weights = [rng.uniform(0.4, 1.6) for _ in range(parts)]
    sizes = [minimum + int(extra * weight / sum(weights)) for weight in weights]
    for _ in range(length - (parts - 1) - sum(sizes)):      # hand out what rounding left over
        sizes[rng.randrange(parts)] += 1
    return sizes


def _row_columns(rng, room_count, rows):
    """How many rooms go in each row (each 1..MAX_COLUMNS, together room_count)."""
    columns = [room_count // rows] * rows
    for index in rng.sample(range(rows), room_count % rows):
        columns[index] += 1
    return columns


def random_layout(rng=None, room_count=None):
    """(rooms, connections). rooms: [{"id", "x", "y", "width", "height"}] with ids r1, r2, ...;
    connections: [[id, id], ...] = a random spanning tree plus 1-2 extra doors."""
    rng = rng or random.Random()
    if room_count is None:
        room_count = rng.randint(gen.MIN_ROOMS, gen.MAX_ROOMS)
    room_count = max(gen.MIN_ROOMS, min(gen.MAX_ROOMS, room_count))
    rows = 2 if room_count < 6 else rng.choice((2, 3))

    width = gen.ROOM_MAX_X - gen.ROOM_MIN_X + 1
    height = gen.ROOM_MAX_Y - gen.ROOM_MIN_Y + 1
    rooms, y = [], gen.ROOM_MIN_Y
    for row_height, columns in zip(_split(rng, height, rows, MIN_ROOM_HEIGHT),
                                   _row_columns(rng, room_count, rows)):
        x = gen.ROOM_MIN_X
        for room_width in _split(rng, width, columns, MIN_ROOM_WIDTH):
            rooms.append({"id": f"r{len(rooms) + 1}", "x": x, "y": y,
                          "width": room_width, "height": row_height})
            x += room_width + 1
        y += row_height + 1
    return rooms, _random_connections(rng, rooms)


def _random_connections(rng, rooms):
    """A random spanning tree over the pairs that can get a door, plus 1-2 extra pairs."""
    pairs = [(a["id"], b["id"]) for i, a in enumerate(rooms) for b in rooms[i + 1:]
             if gen.door_tiles(gen.room_rect(a), gen.room_rect(b)) is not None]
    rng.shuffle(pairs)
    group = {room["id"]: room["id"] for room in rooms}

    def root(room_id):
        while group[room_id] != room_id:
            room_id = group[room_id]
        return room_id

    tree, spare = [], []
    for a, b in pairs:                                   # Kruskal with random order
        if root(a) != root(b):
            group[root(a)] = root(b)
            tree.append([a, b])
        else:
            spare.append([a, b])
    return tree + spare[:rng.randint(*EXTRA_CONNECTIONS)]


def ascii_map(rooms, connections, furniture=None):
    """The map as text: '#' wall, '.' floor, 'D' door, 'F' solid furniture, '~' rug.
    Column numbers are printed above (tens, then ones), row numbers on the left."""
    grid = [["#"] * gen.MAP_WIDTH for _ in range(gen.MAP_HEIGHT)]

    def put(x, y, char):
        if 0 <= x < gen.MAP_WIDTH and 0 <= y < gen.MAP_HEIGHT:
            grid[y][x] = char

    rects = {room["id"]: gen.room_rect(room) for room in rooms}
    for x, y, width, height in rects.values():
        for tile_y in range(y, y + height):
            for tile_x in range(x, x + width):
                put(tile_x, tile_y, ".")
    for a, b in connections:
        for tile in gen.door_tiles(rects[a], rects[b]) or ():
            put(*tile, "D")
    pieces = [item for item in furniture or () if isinstance(item, dict)]
    pieces.sort(key=lambda item: item.get("type") not in gen.NON_SOLID_FURNITURE)  # rugs first
    for item in pieces:
        try:
            x, y = item["x"], item["y"]
            width, height = item.get("width", 1), item.get("height", 1)
            char = "~" if item.get("type") in gen.NON_SOLID_FURNITURE else "F"
            for tile_y in range(y, y + height):
                for tile_x in range(x, x + width):
                    put(tile_x, tile_y, char)
        except (KeyError, TypeError):
            continue                                     # a malformed piece is just not drawn

    lines = ["   " + "".join(str(x // 10) for x in range(gen.MAP_WIDTH)),
             "   " + "".join(str(x % 10) for x in range(gen.MAP_WIDTH))]
    lines += [f"{y:2d} " + "".join(row) for y, row in enumerate(grid)]
    return "\n".join(lines)
