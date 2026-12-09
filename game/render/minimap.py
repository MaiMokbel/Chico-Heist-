"""The minimap's geometry: where it sits on screen. Pure math, NO OpenGL, so it can be tested.

The minimap is a small picture of the whole map in the top-right corner, shown with
"Camera: Follow" (Renderer.draw_minimap draws it). Coordinates:
  * screen pixels: (0, 0) is the window's TOP-left, y grows downward (like Pygame)
  * OpenGL viewport pixels: (0, 0) is the window's BOTTOM-left, y grows upward
  * map pixels: (0, 0) is the map's top-left corner
"""

from game import settings


def minimap_rect(window_width, window_height, map_width, map_height):
    """(x, y, width, height) of the minimap in screen pixels, whole numbers.

    MINIMAP_WIDTH wide, as tall as the map's shape needs, MINIMAP_MARGIN from the right
    edge and MINIMAP_TOP from the top (below the "HIDING" panel and the message banner).
    """
    width = settings.MINIMAP_WIDTH
    height = round(width * map_height / map_width)
    x = window_width - settings.MINIMAP_MARGIN - width
    y = settings.MINIMAP_TOP
    return x, y, width, height


def map_to_minimap(map_x, map_y, rect, map_width, map_height):
    """A map pixel -> the screen pixel where the minimap shows it."""
    x, y, width, height = rect
    return x + map_x * width / map_width, y + map_y * height / map_height


def viewport_y(screen_y, height, window_height):
    """OpenGL's glViewport/glScissor count y from the BOTTOM of the window; our screen y
    counts from the top. A box from screen_y down `height` pixels starts this far up."""
    return window_height - screen_y - height
