# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow"]
# ///
"""Draws stand-in pictures for the game, so that it runs without the bought art.

Run it from the repository root:

    uv run art/placeholder.py

The game's real look comes from a bought art pack, which may not be passed on
(docs/DEVELOPMENT.md, section 7). This script draws everything the game shows
with plain shapes and colours of its own instead. Nothing here is taken from
the pack: no picture of it is read, and no colour of it is copied. The
pictures are free to use, under the repository's own license (MIT).

It writes the six pictures that art/pack.py would make from the pack:

    frontend/public/tilesets/study_room.png   the room's tiles
    frontend/public/sprites/animated.png      the frames of the animated objects
    frontend/public/sprites/characters.png    the 20 characters, standing, walking and punching
    frontend/public/sprites/seated.png        the 20 characters, sitting
    frontend/public/sprites/actions.png       the 20 characters hitting and hurt
    frontend/public/sprites/signs.png         "hi", a star, a moon, and the small moon beside a name

It reads, and does not change:

    frontend/public/maps/study_room.tmj       which tile number lies in which cell
    frontend/public/sprites/animated.json     the size, place and count of each object's frames
    art/study_room.py                         what stands where: the room, piece by piece

So the stand-ins have exactly the sizes and cells that the game counts on
(frontend/src/entities/character.ts, animated.ts, ActionSign.ts), and each
tile number of the map gets a picture of the piece that stands there.

art/pack.py writes the same six files from the pack, and the map and
animated.json with them. After that, this script's pictures are gone; run it
again only together with the map and the list that came with it (git restore).

Options:
    --repo PATH   the repository to read from (default: the one this file is in)
    --out PATH    where frontend/public is (default: <repo>/frontend/public)
"""

from __future__ import annotations

import argparse
import colorsys
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.dont_write_bytecode = True

T = 16
CLEAR = (0, 0, 0, 0)
INK = (38, 42, 54, 255)  # every outline
WHITE = (244, 246, 250, 255)
FLIP = Image.Transpose.FLIP_LEFT_RIGHT


# --- Small drawing helpers -------------------------------------------------
# All boxes are (left, top, right, bottom), and the right and bottom pixels
# belong to the box.


def new(width: int, height: int) -> Image.Image:
    return Image.new("RGBA", (width, height), CLEAR)


def rgb(colour: tuple) -> tuple:
    return (*colour[:3], 255) if len(colour) == 3 else colour


def fill(picture: Image.Image, left: int, top: int, right: int, bottom: int, colour: tuple) -> None:
    if right < left or bottom < top:
        return
    ImageDraw.Draw(picture).rectangle([left, top, right, bottom], fill=rgb(colour))


def box(picture: Image.Image, left: int, top: int, right: int, bottom: int, colour: tuple, edge: tuple = INK) -> None:
    ImageDraw.Draw(picture).rectangle([left, top, right, bottom], fill=rgb(colour), outline=rgb(edge))


def oval(picture: Image.Image, left: int, top: int, right: int, bottom: int, colour: tuple, edge: tuple | None = INK) -> None:
    ImageDraw.Draw(picture).ellipse([left, top, right, bottom], fill=rgb(colour), outline=rgb(edge) if edge else None)


def dot(picture: Image.Image, x: int, y: int, colour: tuple) -> None:
    if 0 <= x < picture.width and 0 <= y < picture.height:
        picture.putpixel((x, y), rgb(colour))


def shade(colour: tuple, factor: float) -> tuple:
    """The colour darker (below 1) or lighter (above 1)."""
    return tuple(max(0, min(255, round(part * factor))) for part in colour[:3])


def mirrored(picture: Image.Image) -> Image.Image:
    return picture.transpose(FLIP)


def outlined(picture: Image.Image) -> Image.Image:
    """The picture with a dark line around what it shows, inside its own frame."""
    result = picture.copy()
    source = picture.load()
    target = result.load()
    for y in range(picture.height):
        for x in range(picture.width):
            if source[x, y][3]:
                continue
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= nx < picture.width and 0 <= ny < picture.height and source[nx, ny][3]:
                    target[x, y] = INK
                    break
    return result


# --- The room's tiles --------------------------------------------------------
# ART holds one 16 x 16 picture for each tile of a sheet that art/study_room.py
# names: (sheet, column, row) -> picture. The names of the sheets and the
# numbers are only labels here: they say which piece of the room a tile
# belongs to. give() cuts a drawn piece into them.
ART: dict[tuple[str, int, int], Image.Image] = {}


def give(piece: list, picture: Image.Image) -> None:
    """Cuts the drawing of a whole piece into the tiles that the piece is made of."""
    width, height = len(piece[0]) * T, len(piece) * T
    if picture.size != (width, height):
        raise SystemExit(f"placeholder.py: a piece of {width} x {height} pixels was drawn as {picture.size}")
    for y, line in enumerate(piece):
        for x, (sheet, column, row, flipped) in enumerate(line):
            tile = picture.crop((x * T, y * T, (x + 1) * T, (y + 1) * T))
            ART.setdefault((sheet, column, row), mirrored(tile) if flipped else tile)


WOOD = (206, 166, 116)
WOOD_LINE = (178, 138, 92)
GYM_FLOOR = (158, 166, 176)
GYM_LINE = (140, 148, 160)
CREAM = (238, 224, 190)
SKIRTING = (150, 112, 78)
SLATE = (92, 102, 122)
SLATE_SKIRTING = (58, 64, 80)
SHADOW = (0, 0, 0, 40)


def wood_tile(left_shadow: bool, top_shadow: bool) -> Image.Image:
    tile = new(T, T)
    fill(tile, 0, 0, 15, 15, WOOD)
    fill(tile, 0, 7, 15, 7, WOOD_LINE)
    fill(tile, 0, 15, 15, 15, WOOD_LINE)
    fill(tile, 4, 0, 4, 6, WOOD_LINE)
    fill(tile, 11, 8, 11, 14, WOOD_LINE)
    if top_shadow:
        tile.alpha_composite(Image.new("RGBA", (T, 3), SHADOW), (0, 0))
    if left_shadow:
        tile.alpha_composite(Image.new("RGBA", (2, T), SHADOW), (0, 0))
    return tile


def gym_tile(top_shadow: bool) -> Image.Image:
    tile = new(T, T)
    fill(tile, 0, 0, 15, 15, GYM_FLOOR)
    fill(tile, 0, 15, 15, 15, GYM_LINE)
    fill(tile, 15, 0, 15, 15, GYM_LINE)
    if top_shadow:
        tile.alpha_composite(Image.new("RGBA", (T, 3), SHADOW), (0, 0))
    return tile


def wall_piece(colour: tuple, skirting: tuple, ends: bool) -> Image.Image:
    """A wall, one tile wide and two high: a white line on top, a skirting board below."""
    wall = new(T, 2 * T)
    fill(wall, 0, 0, 15, 31, colour)
    fill(wall, 0, 0, 15, 1, WHITE)
    fill(wall, 0, 2, 15, 2, shade(colour, 0.85))
    fill(wall, 0, 28, 15, 31, skirting)
    if ends:
        fill(wall, 14, 2, 15, 31, INK)
    return wall


def border_piece() -> Image.Image:
    """The room's white edge: 3 x 3 tiles, of which the left and right columns and the bottom middle are used."""
    edge = new(3 * T, 3 * T)
    band = 4
    # The left column: the band at the tile's right; the right column: at its left. Both end where
    # the bottom row's band ends: that one lies at the top of its tiles.
    fill(edge, T - band, 0, T - 1, 2 * T + band - 1, WHITE)
    fill(edge, 2 * T, 0, 2 * T + band - 1, 2 * T + band - 1, WHITE)
    fill(edge, T, 2 * T, 2 * T - 1, 2 * T + band - 1, WHITE)
    return edge


def window() -> Image.Image:
    p = new(32, 32)
    box(p, 3, 5, 28, 25, (156, 208, 238))
    box(p, 4, 6, 27, 24, (156, 208, 238), WHITE)
    fill(p, 15, 6, 16, 24, WHITE)
    fill(p, 5, 14, 26, 15, WHITE)
    fill(p, 7, 8, 9, 8, WHITE)
    fill(p, 19, 9, 22, 9, WHITE)
    fill(p, 2, 26, 29, 27, (206, 210, 218))
    return p


def desk() -> Image.Image:
    p = new(32, 32)
    box(p, 0, 1, 30, 15, (188, 150, 110))
    box(p, 0, 15, 30, 20, (150, 114, 80))
    fill(p, 19, 5, 27, 11, (236, 236, 228))  # a sheet of paper on its right half
    fill(p, 20, 7, 25, 7, (150, 156, 170))
    fill(p, 20, 9, 24, 9, (150, 156, 170))
    return p


def monitor(lit: int | None) -> Image.Image:
    """A monitor with its keyboard, 16 x 32. lit: None for dark, or the step of the page that scrolls."""
    p = new(16, 32)
    box(p, 1, 4, 14, 15, (70, 76, 92))
    fill(p, 6, 16, 9, 17, (110, 116, 130))
    fill(p, 4, 18, 11, 18, INK)
    box(p, 2, 21, 13, 25, (176, 182, 194))
    fill(p, 4, 23, 11, 23, (120, 126, 140))
    if lit is None:
        fill(p, 3, 6, 12, 13, (46, 52, 66))
        dot(p, 4, 7, (96, 104, 124))
    else:
        fill(p, 3, 6, 12, 13, (232, 240, 252))
        fill(p, 3, 6, 12, 6, (66, 110, 220))
        for line in range(4):
            y = 7 + (line * 3 + 12 - lit) % 7
            fill(p, 4, y, 6 + (line * 5 + 3) % 6, y, (120, 132, 160) if line % 2 else (236, 150, 80))
    return p


def office_chair() -> Image.Image:
    p = new(16, 32)
    box(p, 2, 3, 13, 17, (62, 110, 196))
    fill(p, 4, 5, 11, 6, (96, 142, 224))
    fill(p, 7, 18, 8, 19, (90, 96, 110))
    fill(p, 3, 20, 12, 20, (60, 64, 78))
    fill(p, 3, 21, 4, 21, INK)
    fill(p, 11, 21, 12, 21, INK)
    return p


def glass_door() -> Image.Image:
    p = new(32, 32)
    box(p, 2, 2, 29, 31, (196, 200, 208))
    box(p, 4, 4, 15, 31, (178, 222, 240))
    box(p, 16, 4, 27, 31, (178, 222, 240))
    fill(p, 6, 7, 8, 12, WHITE)
    fill(p, 19, 7, 21, 12, WHITE)
    fill(p, 13, 17, 13, 21, INK)
    fill(p, 18, 17, 18, 21, INK)
    return p


# The whiteboard's own picture: 29 x 19 pixels, 1 pixel right of and 7 below
# the corner of its 2 x 2 tiles. The board with notes lies over it, pixel on
# pixel (animated.json: whiteboard_notes).
BOARD_AT = (1, 7)
BOARD_SIZE = (29, 19)


def board_picture(notes: bool) -> Image.Image:
    p = new(*BOARD_SIZE)
    box(p, 0, 0, 28, 16, (250, 250, 250), (130, 136, 150))
    fill(p, 2, 17, 26, 18, (130, 136, 150))
    fill(p, 5, 17, 8, 17, (220, 70, 70))
    fill(p, 11, 17, 14, 17, (60, 110, 210))
    if notes:
        fill(p, 3, 3, 9, 8, (250, 216, 90))
        fill(p, 12, 2, 18, 7, (140, 210, 150))
        fill(p, 20, 4, 25, 9, (246, 160, 180))
        fill(p, 7, 10, 13, 14, (150, 196, 244))
        for left, top in ((4, 5), (13, 4), (21, 6), (8, 12)):
            fill(p, left, top, left + 3, top, INK)
        fill(p, 16, 11, 24, 11, (60, 110, 210))
        fill(p, 16, 13, 22, 13, (60, 110, 210))
    return p


def whiteboard() -> Image.Image:
    p = new(32, 32)
    p.paste(board_picture(False), BOARD_AT)
    return p


def wall_plant() -> Image.Image:
    p = new(16, 48)
    oval(p, 2, 6, 13, 22, (74, 160, 96))
    oval(p, 3, 16, 12, 34, (56, 136, 80))
    fill(p, 7, 10, 8, 33, (40, 104, 62))
    box(p, 4, 33, 11, 41, (196, 120, 80))
    return p


SOFA = (104, 132, 190)
SOFA_DARK = (76, 100, 156)


def sofa_faces_right() -> Image.Image:
    """Seen from above, its back at the left: 2 x 4 tiles. Its seat is rows 15 to 53."""
    p = new(32, 64)
    box(p, 1, 6, 22, 63, SOFA)
    box(p, 1, 6, 8, 63, SOFA_DARK)
    box(p, 1, 6, 22, 14, SOFA_DARK)
    box(p, 1, 54, 22, 63, SOFA_DARK)
    return p


def sofa_from_behind() -> Image.Image:
    p = new(48, 32)
    box(p, 0, 1, 47, 26, SOFA_DARK)
    fill(p, 2, 3, 45, 5, SOFA)
    fill(p, 23, 3, 24, 25, shade(SOFA_DARK, 0.8))
    fill(p, 1, 22, 46, 25, shade(SOFA_DARK, 0.8))
    return p


def cushion(colour: tuple) -> Image.Image:
    p = new(16, 32)
    box(p, 5, 9, 14, 22, colour)
    fill(p, 7, 11, 12, 12, shade(colour, 1.2))
    return p


def magazines() -> Image.Image:
    p = new(16, 32)
    box(p, 2, 9, 11, 17, (226, 96, 96))
    box(p, 4, 11, 13, 19, (96, 170, 226))
    fill(p, 6, 13, 11, 13, WHITE)
    return p


def mirror() -> Image.Image:
    p = new(48, 32)
    box(p, 1, 3, 46, 28, (204, 228, 238), (150, 156, 170))
    for left in range(4, 44, 8):  # glints that repeat with the tile, so the short mirror fits too
        dot(p, left, 8, WHITE)
        dot(p, left + 1, 7, WHITE)
        dot(p, left + 2, 6, WHITE)
    return p


def treadmill(step: int) -> Image.Image:
    """32 x 48: the person stands on the belt, seen from the back. step: how far the belt has run."""
    p = new(32, 48)
    box(p, 6, 9, 25, 43, (60, 64, 78))
    fill(p, 8, 11, 23, 41, (44, 48, 60))
    for y in range(11, 42):
        if (y + step) % 6 == 0:
            fill(p, 9, y, 22, y, (112, 118, 134))
    box(p, 6, 1, 25, 9, (150, 156, 170))
    box(p, 11, 3, 20, 7, (90, 220, 150) if step % 2 == 0 else (70, 196, 130))
    fill(p, 5, 9, 5, 30, (190, 196, 206))
    fill(p, 26, 9, 26, 30, (190, 196, 206))
    return p


def bracket() -> Image.Image:
    p = new(16, 16)
    fill(p, 2, 9, 9, 10, (70, 76, 92))
    fill(p, 2, 9, 3, 14, (70, 76, 92))
    fill(p, 7, 11, 8, 15, (150, 156, 170))
    return p


def punching_bag(gold: bool, swing: int) -> Image.Image:
    """32 x 32: the bag hangs in the left half and swings to the right by `swing` pixels at its foot."""
    p = new(32, 32)
    colour = (196, 62, 62)
    for y in range(0, 6):
        dot(p, 7 + (swing * y) // 28, y, (150, 156, 170))
        dot(p, 8 + (swing * y) // 28, y, (150, 156, 170))
    for y in range(6, 29):
        lean = (swing * y) // 28
        fill(p, 2 + lean, y, 12 + lean, y, colour)
        dot(p, 2 + lean, y, INK)
        dot(p, 12 + lean, y, INK)
        if gold and y in (12, 13, 14):
            fill(p, 3 + lean, y, 11 + lean, y, (240, 200, 70))
        if not gold and y in (10, 22):
            fill(p, 3 + lean, y, 11 + lean, y, shade(colour, 0.75))
    fill(p, 2, 6, 12, 6, INK)
    lean = swing
    fill(p, 2 + lean, 28, 12 + lean, 28, INK)
    return p


def mat(colour: tuple) -> Image.Image:
    p = new(32, 16)
    box(p, 0, 1, 31, 14, colour, shade(colour, 0.75))
    fill(p, 15, 2, 16, 13, shade(colour, 0.88))
    return p


def bench() -> Image.Image:
    p = new(16, 48)
    box(p, 1, 7, 14, 37, (70, 76, 92))
    box(p, 3, 9, 12, 35, (214, 84, 84))
    fill(p, 3, 22, 12, 22, (170, 60, 60))
    return p


def rack() -> Image.Image:
    p = new(32, 32)
    box(p, 1, 2, 30, 27, (120, 126, 140))
    fill(p, 3, 4, 28, 13, (70, 76, 92))
    fill(p, 3, 16, 28, 25, (70, 76, 92))
    for index, colour in enumerate(((226, 96, 96), (96, 170, 226), (240, 200, 70), (120, 200, 130))):
        box(p, 4 + index * 6, 7, 8 + index * 6, 12, colour)
        box(p, 4 + index * 6, 19, 8 + index * 6, 24, colour)
    return p


def dumbbell(colour: tuple) -> Image.Image:
    p = new(16, 16)
    box(p, 1, 3, 5, 10, colour)
    box(p, 10, 3, 14, 10, colour)
    fill(p, 6, 6, 9, 7, (150, 156, 170))
    return p


def kettlebell() -> Image.Image:
    p = new(16, 16)
    box(p, 5, 2, 10, 6, CLEAR)
    oval(p, 3, 5, 12, 14, (70, 76, 92))
    fill(p, 6, 9, 9, 10, (240, 200, 70))
    return p


def ball() -> Image.Image:
    p = new(32, 32)
    oval(p, 7, 7, 25, 25, (120, 200, 190))
    fill(p, 11, 11, 13, 12, WHITE)
    return p


def bean_bag() -> Image.Image:
    p = new(32, 32)
    oval(p, 6, 6, 25, 25, (236, 150, 80))
    oval(p, 10, 9, 21, 18, (246, 180, 120), None)
    return p


def coffee_machine() -> Image.Image:
    p = new(16, 32)
    box(p, 2, 4, 13, 24, (150, 60, 60))
    box(p, 4, 6, 11, 11, (60, 64, 78))
    fill(p, 5, 15, 10, 21, (40, 44, 56))
    fill(p, 6, 19, 9, 21, WHITE)
    dot(p, 12, 8, (90, 220, 150))
    return p


def mug() -> Image.Image:
    p = new(16, 16)
    box(p, 5, 3, 10, 9, WHITE)
    fill(p, 11, 5, 12, 5, INK)
    fill(p, 12, 6, 12, 7, INK)
    fill(p, 11, 8, 12, 8, INK)
    fill(p, 6, 4, 9, 4, (120, 80, 50))
    return p


def small_plant() -> Image.Image:
    p = new(16, 32)
    oval(p, 2, 4, 13, 20, (86, 176, 104))
    fill(p, 7, 8, 8, 20, (40, 104, 62))
    box(p, 4, 20, 11, 29, (196, 120, 80))
    return p


def floor_lamp() -> Image.Image:
    p = new(16, 48)
    box(p, 3, 4, 12, 14, (250, 224, 130))
    fill(p, 7, 15, 8, 40, (90, 96, 110))
    box(p, 4, 41, 11, 44, (90, 96, 110))
    return p


def lamp_light() -> Image.Image:
    p = new(48, 32)
    ImageDraw.Draw(p).ellipse([2, 2, 45, 29], fill=(255, 240, 150, 70))
    return p


def big_plant(leaf: tuple, pot: tuple) -> Image.Image:
    p = new(32, 48)
    oval(p, 4, 4, 27, 30, leaf)
    oval(p, 8, 8, 17, 18, shade(leaf, 1.2), None)
    oval(p, 15, 16, 24, 26, shade(leaf, 0.8), None)
    box(p, 9, 30, 22, 46, pot)
    fill(p, 9, 30, 22, 32, shade(pot, 0.8))
    return p


def book_case(left: int, right: int, colours: tuple) -> Image.Image:
    p = new(32, 48)
    box(p, left, 4, right, 47, (150, 112, 78))
    for shelf in range(3):
        top = 7 + shelf * 13
        fill(p, left + 2, top, right - 2, top + 9, (96, 70, 48))
        x = left + 3
        index = shelf
        while x + 2 <= right - 3:
            wide = 2 + (index % 2)
            tall = 7 + (index % 3)
            fill(p, x, top + 10 - tall, min(x + wide - 1, right - 3), top + 9, colours[index % len(colours)])
            x += wide + 1
            index += 1
    return p


def chair_faces_right() -> Image.Image:
    """A chair seen from the side, its back at the left. The person's picture ends at row 22."""
    p = new(16, 32)
    wood = (170, 124, 84)
    box(p, 1, 5, 3, 25, wood)
    box(p, 1, 15, 13, 19, wood)
    box(p, 11, 19, 13, 25, wood)
    return p


def blue_rug() -> Image.Image:
    p = new(64, 48)
    box(p, 1, 1, 62, 46, (86, 124, 200), (58, 90, 160))
    box(p, 5, 5, 58, 42, (86, 124, 200), (150, 186, 240))
    return p


def light_rug_part(part: str) -> Image.Image:
    p = new(16, 32)
    colour, edge = (236, 226, 206), (206, 190, 160)
    fill(p, 0, 2, 15, 29, colour)
    fill(p, 0, 2, 15, 2, edge)
    fill(p, 0, 29, 15, 29, edge)
    fill(p, 0, 6, 15, 6, edge)
    fill(p, 0, 25, 15, 25, edge)
    if part == "left":
        fill(p, 0, 0, 1, 31, CLEAR)
        fill(p, 2, 2, 2, 29, edge)
        for y in range(3, 29, 2):
            dot(p, 1, y, edge)
    if part == "right":
        fill(p, 14, 0, 15, 31, CLEAR)
        fill(p, 13, 2, 13, 29, edge)
        for y in range(3, 29, 2):
            dot(p, 14, y, edge)
    return p


def low_table_part(part: str) -> Image.Image:
    """The low white table: its ends are 6 pixels wide, and it lies in rows 6 to 25."""
    p = new(16, 32)
    left, right = {"left": (10, 15), "middle": (0, 15), "right": (0, 5)}[part]
    fill(p, left, 6, right, 21, (246, 246, 246))
    fill(p, left, 22, right, 25, (200, 204, 214))
    fill(p, left, 6, right, 6, INK)
    fill(p, left, 25, right, 25, INK)
    if part == "left":
        fill(p, left, 6, left, 25, INK)
    if part == "right":
        fill(p, right, 6, right, 25, INK)
    return p


def counter_part(part: str) -> Image.Image:
    p = new(16, 32)
    fill(p, 0, 0, 15, 17, (240, 240, 236))
    fill(p, 0, 18, 15, 28, (190, 196, 206))
    fill(p, 0, 0, 15, 0, INK)
    fill(p, 0, 28, 15, 28, INK)
    fill(p, 0, 17, 15, 17, (150, 156, 170))
    if part == "left":
        fill(p, 0, 0, 0, 28, INK)
    if part == "right":
        fill(p, 15, 0, 15, 28, INK)
    if part == "drawer":
        box(p, 3, 20, 12, 26, (190, 196, 206), (150, 156, 170))
        fill(p, 6, 23, 9, 23, INK)
    if part == "middle":
        fill(p, 15, 19, 15, 27, (150, 156, 170))
    return p


def long_table() -> Image.Image:
    """The high table, 22 pixels wide across the middle of its two tiles, rows 1 to 70 of its five."""
    p = new(32, 80)
    box(p, 5, 1, 26, 64, (224, 190, 140))
    box(p, 5, 64, 26, 70, (180, 142, 98))
    fill(p, 7, 3, 24, 3, (240, 212, 168))
    return p


def register_tiles(room) -> None:
    """Draws every still piece of the room, and files its tiles under the names art/study_room.py uses."""
    block = room.block
    floors = new(32, 32)
    floors.paste(wood_tile(True, True), (0, 0))
    floors.paste(wood_tile(False, True), (16, 0))
    floors.paste(wood_tile(True, False), (0, 16))
    floors.paste(wood_tile(False, False), (16, 16))
    give(block("floors", room.WOOD[0], room.WOOD[1], 2, 2), floors)
    gym = new(16, 32)
    gym.paste(gym_tile(True), (0, 0))
    gym.paste(gym_tile(False), (0, 16))
    give(block("floors", room.GREY[0] + 1, room.GREY[1], 1, 2), gym)

    cream = new(32, 32)
    cream.paste(wall_piece(CREAM, SKIRTING, False), (0, 0))
    cream.paste(wall_piece(CREAM, SKIRTING, True), (16, 0))
    give(block("walls", 1, room.CREAM, 2, 2), cream)
    give(block("walls", 1, room.DARK, 1, 2), wall_piece(SLATE, SLATE_SKIRTING, False))
    give(block("borders", 6, 6, 3, 3), border_piece())

    give(room.WINDOW, window())
    give(room.SERVER, server(0))
    give(room.DESK, desk())
    give(room.MONITOR_DARK, monitor(None))
    give(room.OFFICE_CHAIR, office_chair())
    give(room.GLASS_DOOR, glass_door())
    give(room.WHITEBOARD, whiteboard())
    give(room.STOVE, stove(0))
    give(room.TELEVISION, television(0))
    give(room.WALL_PLANT, wall_plant())
    give(room.SOFA_FACES_RIGHT, sofa_faces_right())
    give(room.SOFA_FACES_LEFT, mirrored(sofa_faces_right()))
    give(room.SOFA_FROM_BEHIND, sofa_from_behind())
    give(room.CUSHION_YELLOW, cushion((244, 204, 84)))
    give(room.CUSHION_BLUE, mirrored(cushion((120, 190, 236))))
    give(room.MAGAZINES, magazines())
    give(room.MIRROR, mirror())
    give(room.TREADMILL, treadmill(0))
    give(room.BRACKET, bracket())
    give(room.BAG_PLAIN, punching_bag(False, 0).crop((0, 0, 16, 32)))
    give(room.BAG_GOLD, punching_bag(True, 0).crop((0, 0, 16, 32)))
    give(room.MAT_SAND, mat((222, 200, 150)))
    give(room.MAT_GREEN, mat((140, 200, 150)))
    give(room.BENCH, bench())
    give(room.RACK, rack())
    give(room.KETTLEBELL, kettlebell())
    give(room.DUMBBELL_BLUE, dumbbell((96, 150, 226)))
    give(room.DUMBBELL_RED, dumbbell((226, 96, 96)))
    give(room.BALL, ball())
    give(room.BEAN_BAG, bean_bag())
    give(room.COFFEE_MACHINE, coffee_machine())
    give(room.MUG, mug())
    give(room.SMALL_PLANT, small_plant())
    give(room.BIG_PLANT, big_plant((70, 156, 92), (196, 120, 80)))
    give(room.CORNER_PLANT, big_plant((110, 180, 90), (120, 126, 140)))
    give(room.FLOOR_LAMP, floor_lamp())
    give(room.LAMP_LIGHT, lamp_light())
    books = ((226, 96, 96), (96, 150, 226), (240, 200, 70), (120, 200, 130), (236, 236, 228), (170, 120, 200))
    give(room.BOOK_CASE_A, book_case(2, 31, books))
    give(room.BOOK_CASE_B, book_case(0, 28, books[3:] + books[:3]))
    give(room.CHAIR_FACES_RIGHT, chair_faces_right())
    give(room.CHAIR_FACES_LEFT, mirrored(chair_faces_right()))
    give(room.BLUE_RUG, blue_rug())

    def in_a_row(parts: list[Image.Image]) -> Image.Image:
        row = new(len(parts) * T, parts[0].height)
        for index, part in enumerate(parts):
            row.paste(part, (index * T, 0))
        return row

    give(room.light_rug(3), in_a_row([light_rug_part(part) for part in ("left", "middle", "right")]))
    give(room.low_table(3), in_a_row([low_table_part(part) for part in ("left", "middle", "right")]))
    give(room.counter(4), in_a_row([counter_part(part) for part in ("left", "middle", "drawer", "right")]))
    give(room.long_table(2), long_table())


def unknown_tile(sheet: str, column: int, row: int) -> Image.Image:
    """For a tile that this script has no drawing of: a plain block, so that the piece still shows."""
    hue = (sum(sheet.encode()) * 37 + column * 11 + row * 17) % 360 / 360
    colour = tuple(round(part * 255) for part in colorsys.hsv_to_rgb(hue, 0.35, 0.8))
    tile = new(T, T)
    box(tile, 0, 0, 15, 15, colour)
    return tile


def tile_sheet(room, packed: dict) -> Image.Image:
    """The sheet of the room's tiles: for each tile number of the map, the piece that stands in its cell.

    The map names its tiles by number only. What a number shows is found
    through art/study_room.py: the tiles that the room puts into a cell of a
    layer, drawn over each other as art/pack.py does it.
    """
    tileset = packed["tilesets"][0]
    sheet = new(tileset["imagewidth"], tileset["imageheight"])
    columns = tileset["columns"]
    width = packed["width"]

    in_cell: dict[tuple[str, int, int], list] = {}
    for group, column, row, source, source_column, source_row, flipped, piece in room.tiles:
        if piece in room.replaced:
            continue  # an animated object shows this piece: the map does not hold its tiles
        in_cell.setdefault((group, column, row), []).append((source, source_column, source_row, flipped))

    drawn: dict[int, list] = {}
    unknown: set = set()
    differ: list = []
    for layer in packed["layers"]:
        if layer["type"] != "tilelayer":
            continue
        for cell, number in enumerate(layer["data"]):
            if not number:
                continue
            stack = in_cell.get((layer["name"], cell % width, cell // width), [])
            if number in drawn:
                if drawn[number] != stack:
                    differ.append(f"{layer['name']} ({cell % width}, {cell // width})")
                continue
            drawn[number] = stack
            tile = new(T, T)
            if not stack:
                unknown.add((layer["name"], cell % width, cell // width))
                tile = unknown_tile(layer["name"], 0, 0)
            for source, source_column, source_row, flipped in stack:
                part = ART.get((source, source_column, source_row))
                if part is None:
                    unknown.add((source, source_column, source_row))
                    part = unknown_tile(source, source_column, source_row)
                tile.alpha_composite(mirrored(part) if flipped else part)
            index = number - tileset["firstgid"]
            if not 0 <= index < tileset["tilecount"]:
                raise SystemExit(f"placeholder.py: tile number {number} of the map is past the end of its tile sheet")
            sheet.paste(tile, ((index % columns) * T, (index // columns) * T))
    for name in sorted(unknown, key=str):
        print(f"placeholder.py: no drawing for {name}: a plain block stands in")
    print(
        f"study_room.png: {len(drawn)} tiles drawn for the map's tile numbers"
    )
    if differ:
        # In the pack's art two cells can show the same picture although other tiles lie in them, and
        # the map then has one number for both. Here both show what the first of them holds.
        print(
            f"study_room.png: {len(differ)} cells share a tile number with an earlier cell that holds other "
            f"pieces, and show that cell's picture: {', '.join(differ)}"
        )
    return sheet


# --- The animated objects ----------------------------------------------------
# Each function gives the picture of one frame; `step` counts the frames from 0.


def server(step: int) -> Image.Image:
    p = new(16, 48)
    box(p, 1, 4, 14, 46, (70, 76, 92))
    for unit in range(6):
        top = 7 + unit * 6
        fill(p, 3, top, 12, top + 3, (46, 52, 66))
        on = (unit + step) % 3 == 0
        dot(p, 4, top + 1, (90, 220, 150) if on else (40, 110, 76))
        dot(p, 6, top + 1, (240, 200, 70) if (unit + step) % 3 == 1 else (120, 100, 40))
        fill(p, 8, top + 2, 11, top + 2, (110, 116, 130))
    return p


def stove(step: int) -> Image.Image:
    p = new(32, 48)
    box(p, 11, 0, 20, 10, (216, 218, 224))
    box(p, 2, 9, 29, 47, (236, 238, 242))
    fill(p, 3, 43, 28, 46, (196, 200, 210))
    box(p, 7, 20, 24, 40, (52, 44, 48))
    flames = ((10, 8), (15, 12), (20, 7))
    for index, (x, tall) in enumerate(flames):
        tall += ((step + index) % 3) * 2 - 2
        fill(p, x - 2, 39 - tall, x + 2, 39, (240, 120, 50))
        fill(p, x - 1, 39 - tall + 3, x + 1, 39, (250, 210, 80))
    fill(p, 8, 39, 23, 39, (120, 70, 40))
    return p


def television(step: int) -> Image.Image:
    p = new(48, 32)
    box(p, 1, 2, 46, 27, (46, 50, 62))
    skies = ((140, 200, 240), (250, 214, 150), (170, 220, 190), (200, 190, 240))
    fill(p, 3, 4, 44, 25, skies[(step // 6) % 4])
    oval(p, 6 + step, 6, 13 + step, 13, (250, 230, 110), None)  # something that crosses the screen
    fill(p, 28, 10, 35, 17, (240, 200, 170))  # a head and shoulders
    fill(p, 28, 9, 35, 10, (80, 56, 40))
    fill(p, 25, 18, 38, 21, (70, 90, 150))
    fill(p, 3, 22, 44, 25, (36, 44, 80))
    for x in range(4, 44):
        if (x + step * 2) % 8 < 5:
            dot(p, x, 23, WHITE)
            dot(p, x, 24, WHITE)
    fill(p, 20, 28, 27, 29, (90, 96, 110))
    fill(p, 14, 30, 33, 31, (60, 64, 78))
    return p


def coffee(step: int) -> Image.Image:
    p = new(16, 32)
    box(p, 4, 24, 10, 30, WHITE)
    fill(p, 5, 25, 9, 25, (120, 80, 50))
    fill(p, 11, 26, 12, 26, INK)
    fill(p, 12, 27, 12, 28, INK)
    fill(p, 11, 29, 12, 29, INK)
    steam = (236, 240, 248, 190)
    for y in range(22, 9, -1):
        phase = (y + step) % 6
        if phase < 4:
            dot(p, 6 + (1 if phase in (1, 2) else 0), y, steam)
        if (y + step + 3) % 6 < 3 and y < 20:
            dot(p, 9 - (1 if (y + step) % 6 == 1 else 0), y, steam)
    return p


def fish_tank(step: int) -> Image.Image:
    p = new(32, 32)
    box(p, 2, 6, 29, 28, (120, 196, 232))
    fill(p, 3, 7, 28, 8, (200, 232, 246))
    fill(p, 3, 25, 28, 27, (222, 200, 150))
    fill(p, 6, 19, 7, 24, (70, 156, 92))
    fill(p, 24, 16, 25, 24, (70, 156, 92))
    fill(p, 2, 29, 29, 30, (70, 76, 92))
    # Two fish that swim to and fro, and bubbles that rise.
    path = (0, 2, 4, 6, 8, 6, 4, 2)
    for left, top, back in ((8 + path[step % 8], 12, step % 8 >= 4), (20 - path[(step + 3) % 8], 18, (step + 3) % 8 < 4)):
        fill(p, left, top, left + 4, top + 2, (244, 140, 50))
        tail = left + 5 if back else left - 1
        dot(p, tail, top, (244, 140, 50))
        dot(p, tail, top + 2, (244, 140, 50))
        dot(p, left + (1 if back else 3), top + 1, INK)
    for index in range(3):
        y = 23 - (step * 2 + index * 5) % 14
        dot(p, 14 + index * 2, y, WHITE)
    return p


def cat(step: int) -> Image.Image:
    """48 x 16. The cat shows in columns 7 to 34 and in the upper 15 rows, in every frame."""
    p = new(48, 16)
    fur, dark = (236, 170, 90), (190, 120, 60)
    oval(p, 13, 5, 31, 14, fur)
    fill(p, 18, 7, 19, 12, dark)
    fill(p, 23, 7, 24, 12, dark)
    oval(p, 7, 3, 16, 12, fur)
    twitch = 1 if step == 9 else 0
    fill(p, 8, 2 - twitch, 9, 3, fur)
    fill(p, 14, 2, 15, 3, fur)
    dot(p, 8, 1 - twitch, INK)
    dot(p, 15, 1, INK)
    if step not in (5, 6):  # it blinks
        dot(p, 10, 7, INK)
        dot(p, 13, 7, INK)
    dot(p, 11, 9, (230, 110, 120))
    wag = (0, 1, 2, 3, 2, 1, 0, -1, -2, -1, 0, 0)[step % 12]
    fill(p, 31, 9, 32, 10, fur)
    fill(p, 33, 8 - wag // 2, 34, 9 - wag // 2, fur)
    dot(p, 34, 7 - wag, dark)
    dot(p, 34, 6 - wag if 6 - wag >= 0 else 0, dark)
    return p


def open_book(from_left: bool, step: int) -> Image.Image:
    """6 x 9: an open book on a study table, its fold towards the reader. In steps 1 and 2 a page turns."""
    p = new(6, 9)
    page, line, turning, cover = (250, 250, 244), (150, 156, 170), (206, 210, 222), (196, 80, 96)
    box(p, 0, 0, 5, 8, page)
    fill(p, 0, 4, 5, 4, INK)
    for y in (1, 2, 3, 5, 6, 7):
        dot(p, 2, y, line)
        dot(p, 4, y, line)
    fill(p, 0, 1, 0, 3, cover)
    fill(p, 0, 5, 0, 7, cover)
    if step == 1:
        fill(p, 3, 5, 4, 7, turning)
    if step == 2:
        fill(p, 3, 1, 4, 3, turning)
    return p if from_left else p.transpose(Image.Transpose.ROTATE_180)


def notes_on_the_board(step: int) -> Image.Image:
    return board_picture(True)


ANIMATED = {
    "control_room_server": server,
    "control_room_facebook_scrolling": monitor,
    "whiteboard_notes": notes_on_the_board,
    "chimney_white": stove,
    "TV_reportage": television,
    "coffee": coffee,
    "tapis_roulant": treadmill,
    # The bag starts to give in the first tenth of a second, as the fist lands.
    "punching_bag_left": lambda step: punching_bag(False, (0, 3, 6, 4, 2, 1)[step % 6]),
    "punching_bag_left_3": lambda step: punching_bag(True, (0, 3, 6, 4, 2, 1)[step % 6]),
    "fishtank_orange": fish_tank,
    "cat": cat,
    "open_book_from_left": lambda step: open_book(True, step),
    "open_book_from_right": lambda step: open_book(False, step),
}


def animated_sheet(rows: dict) -> Image.Image:
    """One row of frames for every object of animated.json, each row where the list says."""
    width = max(len(row["durations"]) * row["width"] for row in rows.values())
    height = max(row["top"] + row["height"] for row in rows.values())
    sheet = new(width, height)
    for name, row in rows.items():
        size = (row["width"], row["height"])
        for step in range(len(row["durations"])):
            draw = ANIMATED.get(name)
            if draw is None:
                frame = new(*size)
                box(frame, 0, 0, size[0] - 1, size[1] - 1, (200, 190, 240) if step % 2 else (170, 160, 220))
            else:
                frame = draw(step)
            if frame.size != size:
                raise SystemExit(f"placeholder.py: a frame of {name} is {frame.size}, and animated.json says {size}")
            sheet.paste(frame, (step * row["width"], row["top"]))
        if name not in ANIMATED:
            print(f"placeholder.py: no drawing for the animated object {name}: a plain block stands in")
    print(f"animated.png: {len(rows)} sorts of animated objects, {sheet.width} x {sheet.height} pixels")
    return sheet


# --- The characters ----------------------------------------------------------
# A frame is 16 x 32 pixels. A character stands on the frame's last row, and
# the frame's upper six rows stay empty in the standing pictures: the name
# form cuts them off (portraitOf in character.ts).
LOOKS = 20
FRAME = (16, 32)
FACINGS = ("right", "up", "left", "down")  # the order of a row's four groups of six frames
SKINS = ((252, 220, 180), (236, 190, 136), (196, 140, 86), (138, 90, 54))
HAIRS = ((70, 46, 34), (30, 30, 38), (216, 174, 74), (164, 78, 44), (140, 140, 152))
TROUSERS = ((62, 74, 120), (96, 98, 106), (124, 88, 58), (50, 52, 64))
SHOE = (46, 44, 52)
HURT_RED = (236, 70, 70)


def look_of(number: int) -> dict:
    """What tells one character from another: shirt, hair, how the hair is worn, skin and trousers."""
    hue = ((number * 7) % LOOKS) / LOOKS
    bright = 0.92 if number % 2 == 0 else 0.72
    shirt = tuple(round(part * 255) for part in colorsys.hsv_to_rgb(hue, 0.62, bright))
    other = tuple(round(part * 255) for part in colorsys.hsv_to_rgb((hue + 0.5) % 1, 0.55, 0.9))
    return {
        "shirt": shirt,
        "other": other,  # a cap, a hair band, a stripe: the shirt's opposite colour
        "hair": HAIRS[number % len(HAIRS)],
        "style": ("short", "long", "cap", "band")[number % 4],
        "skin": SKINS[(number // 4 + number) % len(SKINS)],
        "trousers": TROUSERS[(number // 2) % len(TROUSERS)],
        "stripe": number % 3 == 0,
    }


def front_or_back(look: dict, front: bool, *, lifts=(0, 0), drop=0, arms=(0, 0), raised=0, fist=None, out=False,
                  eyes=True) -> Image.Image:
    """A character that faces the viewer, or away.

    lifts: how far each foot is off the ground. drop: the body 1 pixel lower.
    arms: each arm swung by so many pixels. raised: the right arm up by so
    many pixels. fist: the size of a fist that comes at the viewer. out: both
    arms spread, for a flinch.
    """
    p = new(*FRAME)
    skin, shirt, hair, trousers = look["skin"], look["shirt"], look["hair"], look["trousers"]
    for left, lift in ((5, lifts[0]), (8, lifts[1])):
        fill(p, left, 25, left + 2, 30 - lift, trousers)
        fill(p, left, 31 - lift, left + 2, 31 - lift, SHOE)
    y = drop
    fill(p, 4, 17 + y, 11, 24 + y, shirt)
    if look["stripe"]:
        fill(p, 4, 20 + y, 11, 21 + y, look["other"])
    # The arms.
    if out:
        fill(p, 1, 18 + y, 3, 19 + y, shirt)
        fill(p, 12, 18 + y, 14, 19 + y, shirt)
        fill(p, 1, 18 + y, 1, 19 + y, skin)
        fill(p, 14, 18 + y, 14, 19 + y, skin)
    else:
        fill(p, 3, 17 + y + arms[0], 3, 22 + y + arms[0], shade(shirt, 0.85))
        dot(p, 3, 23 + y + arms[0], skin)
        if raised:
            fill(p, 12, 17 + y - raised, 12, 19 + y, shade(shirt, 0.85))
            fill(p, 12, 15 + y - raised, 12, 16 + y - raised, skin)
        elif fist is None:
            fill(p, 12, 17 + y + arms[1], 12, 22 + y + arms[1], shade(shirt, 0.85))
            dot(p, 12, 23 + y + arms[1], skin)
    # The head.
    fill(p, 4, 8 + y, 11, 16 + y, skin)
    cover = look["other"] if look["style"] == "cap" else hair
    if front:
        fill(p, 4, 7 + y, 11, 9 + y, cover)
        if look["style"] == "long":
            fill(p, 4, 10 + y, 4, 17 + y, hair)
            fill(p, 11, 10 + y, 11, 17 + y, hair)
        elif look["style"] == "cap":
            fill(p, 3, 10 + y, 12, 10 + y, cover)
        elif look["style"] == "band":
            fill(p, 4, 9 + y, 11, 9 + y, look["other"])
            dot(p, 4, 10 + y, hair)
            dot(p, 11, 10 + y, hair)
        else:
            dot(p, 4, 10 + y, hair)
            dot(p, 11, 10 + y, hair)
        if eyes:
            dot(p, 6, 12 + y, INK)
            dot(p, 9, 12 + y, INK)
        else:
            fill(p, 5, 12 + y, 6, 12 + y, shade(skin, 0.7))
            fill(p, 9, 12 + y, 10, 12 + y, shade(skin, 0.7))
        fill(p, 7, 15 + y, 8, 15 + y, shade(skin, 0.75))
    else:
        fill(p, 4, 7 + y, 11, 14 + y, hair)
        if look["style"] == "long":
            fill(p, 4, 15 + y, 11, 18 + y, hair)
        elif look["style"] == "cap":
            fill(p, 4, 7 + y, 11, 10 + y, cover)
        elif look["style"] == "band":
            fill(p, 4, 9 + y, 11, 9 + y, look["other"])
    if fist is not None and front:
        fill(p, 7 - fist, 19 + y - fist, 8 + fist, 20 + y + fist, INK)
        fill(p, 7 - fist + (1 if fist else 0), 19 + y - fist + (1 if fist else 0), 8 + fist - (1 if fist else 0),
             20 + y + fist - (1 if fist else 0), skin)
    return p


def side_head(p: Image.Image, look: dict, y: int, eyes: bool) -> None:
    """The head of a character that faces right."""
    skin, hair = look["skin"], look["hair"]
    fill(p, 4, 8 + y, 11, 16 + y, skin)
    cover = look["other"] if look["style"] == "cap" else hair
    fill(p, 4, 7 + y, 11, 9 + y, cover)
    fill(p, 4, 10 + y, 6, 14 + y, hair)
    if look["style"] == "long":
        fill(p, 4, 15 + y, 6, 18 + y, hair)
    elif look["style"] == "cap":
        fill(p, 11, 10 + y, 13, 10 + y, cover)
    elif look["style"] == "band":
        fill(p, 4, 9 + y, 11, 9 + y, look["other"])
    if eyes:
        dot(p, 10, 12 + y, INK)
    else:
        fill(p, 9, 12 + y, 10, 12 + y, shade(skin, 0.7))
    dot(p, 11, 15 + y, shade(skin, 0.75))


def side_arm(p: Image.Image, look: dict, y: int, arm: tuple) -> None:
    """The arm of a character that faces right. arm: ("down", swing), ("forward", reach, lower),
    ("up",), ("slant",) or ("back",)."""
    skin, sleeve = look["skin"], shade(look["shirt"], 0.85)
    kind = arm[0]
    if kind == "down":
        left = 7 + arm[1]
        fill(p, left, 17 + y, left + 1, 22 + y, sleeve)
        fill(p, left, 23 + y, left + 1, 23 + y, skin)
    elif kind == "forward":
        tip = min(15, 10 + arm[1])
        top = 19 + y + arm[2]
        fill(p, 8, top, tip - 2, top + 1, sleeve)
        fill(p, tip - 1, top - 1, tip, top + 2, skin)
    elif kind == "up":
        fill(p, 9, 6 + y, 10, 18 + y, sleeve)
        fill(p, 9, 3 + y, 10, 5 + y, skin)
    elif kind == "slant":
        for index in range(6):
            fill(p, 8 + index, 18 + y - index, 9 + index, 19 + y - index, sleeve)
        fill(p, 13, 11 + y, 14, 13 + y, skin)
    elif kind == "back":
        fill(p, 3, 17 + y, 5, 18 + y, sleeve)
        fill(p, 2, 16 + y, 2, 18 + y, skin)


def from_the_side(look: dict, *, stride=0, drop=0, arm=("down", 0), eyes=True) -> Image.Image:
    """A character that faces right. stride: how far apart the feet are, front foot first when above 0."""
    p = new(*FRAME)
    shirt, trousers = look["shirt"], look["trousers"]
    back_leg, front_leg = 6 - stride, 8 + stride
    fill(p, back_leg, 25, back_leg + 1, 30, shade(trousers, 0.8))
    fill(p, back_leg, 31, back_leg + 2, 31, SHOE)
    fill(p, front_leg, 25, front_leg + 1, 30, trousers)
    fill(p, front_leg, 31, front_leg + 2, 31, SHOE)
    y = drop
    fill(p, 5, 17 + y, 10, 24 + y, shirt)
    if look["stripe"]:
        fill(p, 5, 20 + y, 10, 21 + y, look["other"])
    side_head(p, look, y, eyes)
    side_arm(p, look, y, arm)
    return p


def sitting(look: dict, step: int) -> Image.Image:
    """A character that sits and faces right, 16 x 32. The picture ends 1 row above the frame's lower edge."""
    p = new(*FRAME)
    shirt, trousers, skin = look["shirt"], look["trousers"], look["skin"]
    fill(p, 5, 17, 9, 24, shirt)
    if look["stripe"]:
        fill(p, 5, 20, 9, 21, look["other"])
    fill(p, 6, 23, 12, 25, trousers)
    fill(p, 11, 26, 12, 28, trousers)
    fill(p, 11, 29, 13, 29, SHOE)
    side_head(p, look, 0, eyes=step != 3)
    # A hand on the lap, which moves a little.
    sleeve = shade(shirt, 0.85)
    lift = 1 if step in (4, 5) else 0
    fill(p, 7, 17, 8, 20, sleeve)
    fill(p, 8, 21 - lift, 10, 22 - lift, sleeve)
    fill(p, 11, 21 - lift, 11, 22 - lift, skin)
    return p


def facing(picture_of_right, front, back, way: str) -> Image.Image:
    if way == "right":
        return picture_of_right()
    if way == "left":
        return mirrored(picture_of_right())
    return front() if way == "down" else back()


def standing(look: dict, way: str, step: int) -> Image.Image:
    """Six frames: the character breathes, and blinks in the fifth."""
    low = 1 if step >= 3 else 0
    eyes = step != 4
    return facing(
        lambda: from_the_side(look, arm=("down", 0), eyes=eyes) if not low else breathe(from_the_side(look, eyes=eyes)),
        lambda: front_or_back(look, True, arms=(low, low), eyes=eyes),
        lambda: front_or_back(look, False, arms=(low, low)),
        way,
    )


def breathe(picture: Image.Image) -> Image.Image:
    """The side view with its hand 1 pixel lower."""
    hand = picture.crop((7, 23, 9, 24))
    picture.paste(hand, (7, 24))
    return picture


def walking(look: dict, way: str, step: int) -> Image.Image:
    stride = (0, 1, 2, 0, -1, -2)[step]
    lifts = ((0, 0), (1, 0), (2, 0), (0, 0), (0, 1), (0, 2))[step]
    swing = (0, 1, 1, 0, -1, -1)[step]
    drop = 1 if step in (0, 3) else 0
    return facing(
        lambda: from_the_side(look, stride=stride, drop=drop, arm=("down", -swing)),
        lambda: front_or_back(look, True, lifts=lifts, drop=drop, arms=(swing, -swing)),
        lambda: front_or_back(look, False, lifts=lifts, drop=drop, arms=(swing, -swing)),
        way,
    )


def punching(look: dict, way: str, step: int) -> Image.Image:
    """Six frames: the fist goes out and comes back. To the right it ends at the frame's edge."""
    reach = (1, 3, 5, 5, 3, 1)[step]
    return facing(
        lambda: from_the_side(look, stride=1, arm=("forward", reach, 0)),
        lambda: front_or_back(look, True, fist=reach // 2),
        lambda: front_or_back(look, False, raised=reach),
        way,
    )


def spark(picture: Image.Image, x: int, y: int) -> None:
    for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (2, 2), (-2, -2), (2, -2), (-2, 2)):
        dot(picture, x + dx, y + dy, (252, 226, 90))


def hitting(look: dict, way: str, step: int) -> Image.Image:
    """Six frames of a bonk: the arm goes up, comes down in front, and something flashes where it lands."""

    def right() -> Image.Image:
        arm = (("slant",), ("up",), ("slant",), ("forward", 5, -2), ("forward", 5, 1), ("forward", 2, 1))[step]
        p = from_the_side(look, stride=1 if step >= 3 else 0, arm=arm)
        if step == 3:
            spark(p, 13, 14)
        return p

    def front() -> Image.Image:
        if step < 3:
            return front_or_back(look, True, raised=(3, 6, 6)[step])
        p = front_or_back(look, True, fist=(2, 2, 1)[step - 3])
        if step == 3:
            spark(p, 12, 16)
        return p

    def back() -> Image.Image:
        p = front_or_back(look, False, raised=(3, 7, 7, 4, 2, 1)[step])
        if step == 3:
            spark(p, 12, 9)
        return p

    return facing(right, front, back, way)


def hurt(look: dict, way: str, step: int) -> Image.Image:
    """Three frames of a flinch: the arms fly out, the eyes shut, the character turns red and jumps back."""
    red = (0.0, 0.45, 0.2)[step]
    if way in ("right", "left"):
        p = from_the_side(look, drop=1 if step else 0, arm=("back",), eyes=False)
        moved = new(*FRAME)
        moved.paste(p, (-(0, 2, 1)[step], 0))
        p = moved if way == "right" else mirrored(moved)
    else:
        p = front_or_back(look, way == "down", drop=1 if step else 0, out=True, eyes=False)
        moved = new(*FRAME)
        moved.paste(p, ((0, 1, -1)[step], 0))
        p = moved
    pixels = p.load()
    for y in range(p.height):
        for x in range(p.width):
            r, g, b, a = pixels[x, y]
            if a:
                pixels[x, y] = (
                    round(r + (HURT_RED[0] - r) * red),
                    round(g + (HURT_RED[1] - g) * red),
                    round(b + (HURT_RED[2] - b) * red),
                    a,
                )
    return p


def strip(look: dict, pose, frames_per_facing: int) -> Image.Image:
    """A row of 24 places: `frames_per_facing` pictures for each of right, up, left and down, one after the other."""
    row = new(24 * FRAME[0], FRAME[1])
    place = 0
    for way in FACINGS:
        for step in range(frames_per_facing):
            row.paste(outlined(pose(look, way, step)), (place * FRAME[0], 0))
            place += 1
    return row


def stacked(rows: list[Image.Image]) -> Image.Image:
    sheet = new(rows[0].width, rows[0].height * len(rows))
    for number, row in enumerate(rows):
        sheet.paste(row, (0, number * row.height))
    return sheet


def characters_sheet() -> Image.Image:
    """Three rows per character: standing, walking, punching."""
    looks = [look_of(number) for number in range(LOOKS)]
    return stacked([strip(look, pose, 6) for look in looks for pose in (standing, walking, punching)])


def actions_sheet() -> Image.Image:
    """Two rows per character: hitting, and hurt (three frames for each way, the rest of the row empty)."""
    looks = [look_of(number) for number in range(LOOKS)]
    return stacked([strip(look, pose, count) for look in looks for pose, count in ((hitting, 6), (hurt, 3))])


# Where a sitting picture of 16 pixels stands in its place of 32, as the map's
# seats count on it: the head 2 pixels beside the middle on a chair and 3 on a
# sofa, on the side of the person's back. A sofa picture stands 1 pixel lower.
PLACE = 32
CHAIR_LEFT = {"right": 6, "left": 10}
SOFA_LEFT = {"right": 5, "left": 11}
BACK_CUT = 7  # a person seen from the back, sitting: the standing one without its lowest rows


def seated_sheet() -> Image.Image:
    """Three rows of twelve places per character: on a chair, on a sofa, seen from the back (six places)."""
    rows = []
    for number in range(LOOKS):
        look = look_of(number)
        chair, sofa, back = new(12 * PLACE, PLACE), new(12 * PLACE, PLACE), new(12 * PLACE, PLACE)
        for place in range(12):
            way = "right" if place < 6 else "left"
            picture = outlined(sitting(look, place % 6))
            if way == "left":
                picture = mirrored(picture)
            chair.paste(picture, (place * PLACE + CHAIR_LEFT[way], 0))
            sofa.paste(picture, (place * PLACE + SOFA_LEFT[way], 1))
        for place in range(6):
            whole = outlined(standing(look, "up", place))
            back.paste(whole.crop((0, 0, FRAME[0], FRAME[1] - BACK_CUT)), (place * PLACE + (PLACE - FRAME[0]) // 2, 0))
        rows += [chair, sofa, back]
    return stacked(rows)


# --- The signs ---------------------------------------------------------------
# One row of four cells of 16 x 16, each sign at the bottom middle of its
# cell: "hi" (14 rows tall), a star (8 x 8), a moon (15 rows tall) and the
# small moon beside a name (9 x 9, 3 pixels from the cell's left edge).
SIGN_COLOURS = {
    "#": INK,
    "w": WHITE,
    "y": (250, 214, 80, 255),
    "o": (232, 160, 50, 255),
    "n": (58, 70, 130, 255),
    ".": CLEAR,
}
SIGNS = [
    [  # "hi" in a speech bubble
        ".##########.",
        "#wwwwwwwwww#",
        "#wwwwwwwwww#",
        "#w#wwwww#ww#",
        "#w#wwwwwwww#",
        "#w###www#ww#",
        "#w#ww#ww#ww#",
        "#w#ww#ww#ww#",
        "#w#ww#ww#ww#",
        "#wwwwwwwwww#",
        ".####ww####.",
        "....#ww#....",
        ".....#w#....",
        "......##....",
    ],
    [  # a star
        "...##...",
        "..#yy#..",
        "###yy###",
        "#yyyyyy#",
        ".#yyyy#.",
        ".#yyyy#.",
        "#yy##yy#",
        "###..###",
    ],
    [  # a moon on a round night sky
        "....#####....",
        "..##nnnnn##..",
        ".#nnnnnnnnn#.",
        ".#nnnyyynnn#.",
        "#nnnyyynnnnn#",
        "#nnyyynnnnnn#",
        "#nnyyynnnnnn#",
        "#nnyyynnnnnn#",
        "#nnyyynnnnnn#",
        "#nnyyyynnnyn#",
        "#nnnyyyyyyyn#",
        ".#nnnyyyyyn#.",
        ".#nnnnnnnnn#.",
        "..##nnnnn##..",
        "....#####....",
    ],
    [  # the small moon
        "..#####..",
        ".#yyy##..",
        "#yyy#....",
        "#yy#.....",
        "#yy#.....",
        "#yy#....#",
        "#yyy#..##",
        ".#yyy###.",
        "..#####..",
    ],
]
SIGN_CELL = 16


def signs_sheet() -> Image.Image:
    row = new(len(SIGNS) * SIGN_CELL, SIGN_CELL)
    for number, sign in enumerate(SIGNS):
        width, height = len(sign[0]), len(sign)
        left = number * SIGN_CELL + (SIGN_CELL - width) // 2
        for y, line in enumerate(sign):
            if len(line) != width:
                raise SystemExit(f"placeholder.py: sign {number} has rows of different lengths")
            for x, letter in enumerate(line):
                row.putpixel((left + x, SIGN_CELL - height + y), SIGN_COLOURS[letter])
    return row


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Draws stand-in pictures for the game, without the bought art.")
    parser.add_argument("--repo", type=Path, default=here.parent, help="the repository to read from")
    parser.add_argument("--out", type=Path, default=None, help="where frontend/public is")
    args = parser.parse_args()
    repo = args.repo.resolve()
    out = (args.out or repo / "frontend" / "public").resolve()

    sys.path.insert(0, str(repo / "art"))
    import study_room as room  # the room, piece by piece: it holds no art

    packed = json.loads((repo / "frontend" / "public" / "maps" / "study_room.tmj").read_text(encoding="utf-8"))
    rows = json.loads((repo / "frontend" / "public" / "sprites" / "animated.json").read_text(encoding="utf-8"))

    register_tiles(room)
    pictures = {
        "tilesets/study_room.png": tile_sheet(room, packed),
        "sprites/animated.png": animated_sheet(rows),
        "sprites/characters.png": characters_sheet(),
        "sprites/seated.png": seated_sheet(),
        "sprites/actions.png": actions_sheet(),
        "sprites/signs.png": signs_sheet(),
    }
    for name, picture in pictures.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        picture.save(path, optimize=True)
        print(f"wrote {path.as_posix()}: {picture.width} x {picture.height}")


if __name__ == "__main__":
    main()
