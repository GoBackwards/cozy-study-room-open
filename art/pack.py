# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow"]
# ///
"""Packs the art that the game ships.

Run it from the repository root:

    uv run art/pack.py

The room is art/study_room.tmj, a map for Tiled. art/write_map.py writes it
from the description of the room, art/study_room.py. The room's tiles, its
animated objects and the 20 characters come from the full version of the
Modern Interiors pack, in art/source/moderninteriors-win/, but for the
pictures drawn for this room in this file (DRAWN_OBJECTS). The folder
art/source/ is not in git: the pack's license lets us use the art in the
game, but not pass the files on. So the game gets only what it shows, and
this script makes it:

    frontend/public/maps/study_room.tmj       the room, as the game loads it
    frontend/public/tilesets/study_room.png   every tile the room uses, once
    frontend/public/sprites/animated.png      the frames of the animated objects the room uses
    frontend/public/sprites/animated.json     where each object's frames lie, and how long each shows
    frontend/public/sprites/characters.png    the 20 characters, standing, walking and punching
    frontend/public/sprites/seated.png        the 20 characters, sitting
    frontend/public/sprites/actions.png       the 20 characters hitting and hurt, for a bonk
    frontend/public/sprites/signs.png         the signs over a head: "hi", a star, a moon, and the small moon beside a name

Run it again whenever art/study_room.tmj changes, and commit the eight files
together with it.
"""

import json
import math
import re
import sys
from pathlib import Path
from typing import NoReturn

from PIL import Image

ART = Path(__file__).resolve().parent
PUBLIC = ART.parent / "frontend" / "public"

SOURCE_MAP = ART / "study_room.tmj"
# The full version of the pack, as its 16-pixel part unpacks. The characters
# come from here. The room's tile sheets are named in the map itself.
FULL_PACK = ART / "source" / "moderninteriors-win"
CHARACTER_SHEETS = FULL_PACK / "2_Characters" / "Character_Generator" / "0_Premade_Characters" / "16x16"
# An animated object of the pack is a sprite sheet with its frames, and a GIF
# of the same name. Only the GIF holds how long each frame shows.
ANIMATED_SHEETS = FULL_PACK / "3_Animated_objects" / "16x16" / "spritesheets"
ANIMATED_GIFS = FULL_PACK / "3_Animated_objects" / "16x16" / "gif"
# The folder of the pack's theme sheets. This script itself reads two of them
# by name: see SHADOW_OF_THE_STILL_ONE and SHEET_OBJECTS.
INTERIORS = FULL_PACK / "1_Interiors" / "16x16"

OUT_MAP = PUBLIC / "maps" / "study_room.tmj"
OUT_SHEET = PUBLIC / "tilesets" / "study_room.png"
OUT_ANIMATED = PUBLIC / "sprites" / "animated.png"
OUT_ANIMATED_LIST = PUBLIC / "sprites" / "animated.json"
OUT_CHARACTERS = PUBLIC / "sprites" / "characters.png"
OUT_SEATED = PUBLIC / "sprites" / "seated.png"
OUT_ACTIONS = PUBLIC / "sprites" / "actions.png"
OUT_SIGNS = PUBLIC / "sprites" / "signs.png"

# What a message adds when a file of the pack is not there.
GET_THE_FULL_PACK = (
    "Unpack the full version of the Modern Interiors pack (https://limezu.itch.io/moderninteriors) into "
    "art/source/moderninteriors-win/."
)
# What a message adds when a sheet of the pack is not laid out as this script counts on.
ANOTHER_VERSION = "This is another version of the pack. Get the version that docs/DEVELOPMENT.md names."

TILE = 16
SHEET_COLUMNS = 16

# The pack paints the shadow under a piece of furniture in one flat colour.
# On the floor it was painted for, that looks like a shadow. On any other floor
# and on every rug it is a grey patch. So the game gets see-through black in
# its place: whatever lies under the shadow stays visible and only gets darker.
PAINTED_SHADOW = (167, 151, 150, 255)
SOFT_SHADOW = (0, 0, 0, 64)

# The layers that the game asks for by name (frontend/src/scenes/RoomScene.ts,
# and frontend/src/entities/animated.ts for Animated), and what each must be
# once it is packed. The three tile layers stand in the order the
# game draws them: the check of their order relies on that.
NEEDED_LAYERS = {
    "Ground": "tilelayer",
    "StructuresBelowActors": "tilelayer",
    "ForegroundAboveActors": "tilelayer",
    "Collision": "objectgroup",
    "Spawn": "objectgroup",
    "Stations": "objectgroup",
    "Animated": "objectgroup",
    "Board": "objectgroup",
}

# Only a character's feet collide: a box this big, in the map's pixels. The
# same numbers as in RoomScene.ts.
FEET_WIDTH = 10
FEET_HEIGHT = 8

# A seat is a point in the layer Stations. A character can sit down on it when
# its position is less than this far from the point, in the map's pixels. The
# same number as in RoomScene.ts.
REACH = 24
# What a seat's name may hold. The server knows a seat by its name, and asks
# for the same form (STATION_PATTERN in backend/app/rooms.py).
STATION_NAME = re.compile(r"[a-z0-9-]{1,32}")
# The activity a seat stands for. The same words as SEAT_KINDS in
# frontend/src/entities/seat.ts.
KINDS = ["table", "computer", "sofa", "bean-bag", "bench", "treadmill", "punching-bag"]
# How a character sits on a seat, or what it plays there without leaving the
# place: walk-up on a treadmill, punch-right at a punching bag. The same words
# as SEAT_POSES in frontend/src/entities/character.ts.
POSES = [
    "chair-faces-left",
    "chair-faces-right",
    "sofa-faces-left",
    "sofa-faces-right",
    "back",
    "walk-up",
    "punch-right",
]

# An animated object is a point in the layer Animated. Its name is the
# object's name in the pack, whose sprite sheet is animated_<name>.png, or that
# of a picture drawn for this room (DRAWN_OBJECTS), or of a piece of a theme
# sheet (SHEET_OBJECTS). Only letters, digits and _ : the game names the
# frames <name>-<number>, and a few of the pack's names with a space or a
# hyphen cannot be used.
OBJECT_NAME = re.compile(r"[A-Za-z0-9_]{1,64}")
# Its property plays: this word, the name of a seat, or the name of the
# whiteboard (the rectangle of the layer Board). Its property drawn: one of
# these words. The same words as in frontend/src/entities/animated.ts.
PLAYS_ALWAYS = "always"
DRAWN = ["below", "sorted", "above"]
# Animated objects that the room lays over a still tile of the same thing,
# which the map holds: the monitor that shows a page lies over the dark
# monitor, and the whiteboard with notes over the blank whiteboard. Such an
# object is shown only while it plays, and its frames are packed without their
# shadow: the tile under them has it already.
OVER_THEIR_STILL_TILE = {"control_room_facebook_scrolling", "whiteboard_notes"}
# Animated objects of one frame that are a piece of one of the pack's theme
# sheets. The pack has no whiteboard among its animated objects, but its
# hospital sheet holds the same whiteboard twice: blank, which the room hangs
# on the wall as tiles, and with notes, which the game lays over it while the
# board holds a note. For each object: the sheet in 1_Interiors/16x16/, its
# size in pixels in the version of the pack that docs/DEVELOPMENT.md names,
# the box of the picture on it (left, top, right, bottom), and the left top
# corner of the picture of the still piece on the same sheet, which the map
# must show under the object: see check_board().
SHEET_OBJECTS = {
    "whiteboard_notes": {
        "sheet": "Theme_Sorter/19_Hospital_16x16.png",
        "size": (256, 1760),
        "box": (33, 7, 62, 26),
        "still": (1, 7),
    },
}
# A picture of one frame has no turn, but the game's list wants a time above 0
# for every frame. This is the one such a frame gets, in milliseconds.
ONE_FRAME_TIME = 1000
# Pictures drawn for this room, not taken from the pack, and packed like the
# pack's animated objects. A frame is a list of rows with one letter per pixel
# (DRAWN_COLOURS; a dot is see-through), and each frame has its time in
# milliseconds. The pack has no picture of a person who reads seen from the
# side, so a person at a study table gets an open book on the table, turned
# towards them: the fold between its pages points at the reader, its lines of
# print run up and down the screen, across the reader's view as on a page one
# reads, and the blue edge of its cover lies on the reader's side. There is
# one for a reader at the table's left and one for a reader at its right. It
# lies open for four seconds, then a page turns from the reader's right to
# their left.
DRAWN_COLOURS = {
    "#": (58, 58, 80, 255),  # the pack's outline
    "w": (248, 248, 248, 255),  # a page
    "l": (149, 152, 177, 255),  # a line of print: a grey of the pack's kitchen and interiors sheets
    "g": (200, 204, 222, 255),  # a page that turns: a grey of the pack's hospital and interiors sheets
    "b": (66, 128, 221, 255),  # the cover: the blue of the pack's own book
}
DRAWN_OBJECTS = {
    # Read from the left: the reader faces right, so their right page is the
    # lower one, and the page turns upwards.
    "open_book_from_left": {
        "frames": [
            [".####.", "#lwlw#", "blwlw#", "blwlw#", "#####.", "blwlw#", "blwlw#", "#lwlw#", ".####."],
            [".####.", "#lwlw#", "blwlw#", "blwlw#", "#####.", "blwgg#", "blwgg#", "#lwgg#", ".####."],
            [".####.", "#lwgg#", "blwgg#", "blwgg#", "#####.", "blwlw#", "blwlw#", "#lwlw#", ".####."],
        ],
        "durations": [4000, 160, 160],
    },
    # Read from the right: the reader faces left, so their right page is the
    # upper one, and the page turns downwards.
    "open_book_from_right": {
        "frames": [
            [".####.", "#wlwl#", "#wlwlb", "#wlwlb", ".#####", "#wlwlb", "#wlwlb", "#wlwl#", ".####."],
            [".####.", "#ggwl#", "#ggwlb", "#ggwlb", ".#####", "#wlwlb", "#wlwlb", "#wlwl#", ".####."],
            [".####.", "#wlwl#", "#wlwlb", "#wlwlb", ".#####", "#ggwlb", "#ggwlb", "#ggwl#", ".####."],
        ],
        "durations": [4000, 160, 160],
    },
}
OPEN_BOOKS = {"open_book_from_left", "open_book_from_right"}
# Animated objects that are shown only while they play: the monitor that shows
# a page, over the dark monitor, the whiteboard's notes, over the blank
# whiteboard, and the open books on the study tables.
SHOWN_ONLY_WHILE_PLAYING = OVER_THEIR_STILL_TILE | OPEN_BOOKS
# Animated objects that start somewhere in their turn, not at its first frame,
# when someone takes their seat. Nothing has to match a book, and books that a
# welcome makes anew would otherwise all turn a page at once. Everything else
# starts at its first frame: a punching bag must swing in step with the punch.
STARTS_ANYWHERE = OPEN_BOOKS
# Animated objects whose sheet paints the shadow in another colour than
# PAINTED_SHADOW: the fish tank paints it in a tan that some of its rocks have
# too. The still copy of the same object on a theme sheet paints its shadow in
# PAINTED_SHADOW, so its spots show where the shadow is: the sheet in
# 1_Interiors/16x16/, and the left top corner of the copy on it, in pixels.
SHADOW_OF_THE_STILL_ONE = {"fishtank_orange": ("Theme_Sorter/9_Fishing_16x16.png", 0, 400)}
# A GIF frame with a time this short or shorter shows for 100 milliseconds in a
# browser. The game gets the time that a browser would show.
GIF_TOO_FAST = 10
GIF_SLOW_DOWN_TO = 100

# What Tiled writes into an object that is not a plain rectangle.
OTHER_SHAPES = ["point", "ellipse", "polygon", "polyline", "capsule", "text", "gid", "template"]

# Tiled keeps "this tile is flipped" in the highest bits of a tile number.
FLIPPED_HORIZONTALLY = 0x80000000
FLIPPED_VERTICALLY = 0x40000000
FLIPPED_DIAGONALLY = 0x20000000
FLIP_BITS = 0xF0000000

# The characters are the full pack's ready-made ones, in the order of their
# files. A character's place in this list is its number, its look: people
# choose their character by it, the messages carry it and browsers remember
# it. So a new character goes at the end, and none is moved or taken out.
# The page and the server count on their number (LOOKS in
# frontend/src/net/protocol.ts and in backend/app/rooms.py; a test of the
# backend compares the three).
CHARACTERS = [f"Premade_Character_{number:02d}" for number in range(1, 21)]
# Every ready-made character is one sheet of this size. Its rows are 32 pixels
# high and hold frames of 16 x 32 pixels. Other rows of the sheet hold words
# and things beside the frames, so a row is always cut by its number and its
# count of frames, never as the whole width of the sheet.
CHARACTER_SHEET_SIZE = (896, 656)
FRAME_WIDTH = 16
FRAME_HEIGHT = 32
# The rows of a character's sheet that the game uses, counted from 0, and how
# many frames each holds. Standing, walking, hitting and punching: six frames
# each for right, up, left, down. Sitting: six that face right, then six that
# face left. Hurt: three for each of right, up, left, down. The pack's own
# guide picture (Spritesheet_animations_GUIDE.png) calls the rows idle, walk,
# sit, sit, hit, punch and hurt.
ROW_STANDING = 1
ROW_WALKING = 2
ROW_ON_SOFA = 4
ROW_ON_CHAIR = 5
ROW_HITTING = 13
ROW_PUNCHING = 14
ROW_HURT = 19
FRAMES_IN_ROW = {
    ROW_STANDING: 24,
    ROW_WALKING: 24,
    ROW_ON_SOFA: 12,
    ROW_ON_CHAIR: 12,
    ROW_HITTING: 24,
    ROW_PUNCHING: 24,
    ROW_HURT: 12,
}
# The hurt row holds a colour sample in the cell after its last picture, on
# each of the 20 ready-made sheets: this one colour, see-through in part, and
# nothing else. frames_of() lets that cell hold it, and counts a cell among the
# pictures that holds nothing else as no picture.
SAMPLE_AFTER_ROW = {ROW_HURT: (255, 29, 0, 85)}
# The order of the rows in characters.png. character.ts counts on it: three
# rows per character, standing, walking and punching.
STRIPS = [ROW_STANDING, ROW_WALKING, ROW_PUNCHING]
# The order of the rows in actions.png, for a bonk. character.ts counts on it:
# two rows per character, hitting (six frames for right, up, left and down,
# like a walk) and hurt (three frames for each, the rest of the row empty).
# They are a sheet of their own and not more rows of characters.png: a page
# that is still open from before would read every character in a longer
# characters.png wrongly until it is reloaded.
ACTION_STRIPS = [ROW_HITTING, ROW_HURT]

# The order of the rows in seated.png. frontend/src/entities/character.ts
# counts on it: three rows per character, sitting on a chair, sitting on a
# sofa, and sitting seen from the back. A row has 12 places of 32 x 32
# pixels: six pictures that face right, then six that face left. The row
# that is seen from the back uses only the first six.
SEATED_ROWS = ["chair", "sofa", "back"]
SEATED_PLACE = 32
SEATED_STRIP_SIZE = (12 * SEATED_PLACE, SEATED_PLACE)
# A sitting picture is 16 pixels wide, and its place in seated.png is 32. This
# is how far from the left of its place it is pasted. The numbers put the head
# where the map's seats count on it: 2 pixels beside the middle of the place on
# a chair and 3 on a sofa, on the side of the person's back.
# In a row of sitting pictures the first six face right, and the other six left.
FACING_RIGHT = range(6)
CHAIR_LEFT = {"right": 6, "left": 10}
SOFA_LEFT = {"right": 5, "left": 11}
# In the pack every sitting picture ends this many rows of pixels above the
# lower edge of its frame. seated_sheet() moves a sofa picture down by as many.
SOFA_ROWS_DOWN = 1
# The six standing pictures that face away from the viewer, and how many of
# their lowest rows of pixels are left out to make them sit.
BACK_PICTURES = range(6, 12)
BACK_CUT = 7

# The small signs of the actions: "hi", drawn for this room into the pack's
# empty speech bubble, that pops up over a character who waves; the star of
# the pack's round star sign, cut out of its bubble, that circles three times
# over the head of a character who is bonked; a round moon that pops up over
# someone who has "do not disturb" on, and a small moon that stands beside
# that person's name. They are cut from the pack's sheet of signs by their
# boxes (left, top, right, bottom).
UI_SIGNS = FULL_PACK / "4_User_Interface_Elements" / "UI_16x16.png"
UI_SIGNS_SIZE = (288, 256)
EMPTY_BUBBLE = (66, 11, 78, 25)
ROUND_STAR = (97, 113, 111, 128)
ROUND_MOON = (193, 81, 206, 96)
# The small moon is the moon in the pack's speech bubble with a moon, without
# the bubble: this part of the bubble, without the paper around the moon. The
# paper inside the moon, its craters, stays.
MOON_BUBBLE = (226, 10, 239, 25)
MOON_IN_BUBBLE = (2, 2, 11, 11)
BUBBLE_COLOURS = {(235, 225, 246, 255), (248, 248, 248, 255), (197, 183, 219, 255)}
# The empty bubble's paper, inside its box: 10 x 8 pixels of one colour.
BUBBLE_PAPER = (1, 2, 11, 10)
PAPER_COLOUR = (235, 225, 246, 255)
# The colours of the round star sign's light paper, which goes with its ring,
# and the size of the star that is left.
STAR_PAPER = {(248, 248, 248, 255), (235, 225, 246, 255)}
STAR_SIZE = (8, 8)
# "hi", one letter per pixel, in the darkest colour of the bubble's own edge.
HI = ["k...k", "k....", "kkk.k", "k.k.k", "k.k.k", "k.k.k"]
INK = (53, 53, 86, 255)
# signs.png is one row of cells of this size, one sign in each, in this order,
# at the bottom middle of its cell. frontend/src/entities/ActionSign.ts and
# DizzyStars.ts and NameTag.ts count on both.
SIGN_CELL = 16
SIGNS = ["hi", "star", "moon", "small moon"]

# How every whole PNG file ends: the name of its last chunk, and that chunk's checksum.
PNG_END = b"IEND\xaeB`\x82"


def fail(message: str) -> NoReturn:
    sys.exit(f"pack.py: {message}")


def is_hidden(thing: dict, what: str) -> bool:
    """True for a layer or an object that is hidden in Tiled. It is left out, and this says so."""
    if thing.get("visible", True):
        return False
    print(f"left out, because it is hidden in Tiled: {what}")
    return True


class SourceTiles:
    """Cuts single tiles out of the sheets that the Tiled map names."""

    def __init__(self, tilesets: list[dict], folder: Path) -> None:
        self.sheets = []
        for tileset in tilesets:
            if "source" in tileset:
                fail(
                    f"tileset {tileset['source']} is kept in its own file. In Tiled, select it in "
                    "the Tilesets panel and press the Embed Tileset button below it."
                )
            if "image" not in tileset:
                fail(f"tileset {tileset['name']} is a collection of single pictures, which this script does not handle.")
            if tileset.get("margin", 0) != 0 or tileset.get("spacing", 0) != 0:
                fail(f"tileset {tileset['name']} has a margin or spacing, which this script does not handle.")
            if (tileset["tilewidth"], tileset["tileheight"]) != (TILE, TILE):
                fail(
                    f"tileset {tileset['name']} is cut into {tileset['tilewidth']} x {tileset['tileheight']} "
                    f"tiles. This script handles {TILE} x {TILE} only."
                )
            path = folder / tileset["image"]
            if not path.is_file():
                fail(f"{path} is missing. {GET_THE_FULL_PACK}")
            image = Image.open(path).convert("RGBA")
            # A tile number is a place on the sheet. On a sheet of another
            # size, the same number can be another picture.
            drawn_with = (tileset.get("imagewidth", image.width), tileset.get("imageheight", image.height))
            if image.size != drawn_with:
                fail(
                    f"{path.name} is {image.width} x {image.height} pixels, but the room was drawn with a sheet "
                    f"of {drawn_with[0]} x {drawn_with[1]}. This is another version of the pack. Get the version "
                    "that docs/DEVELOPMENT.md names. To use another version, check every tile that "
                    "art/study_room.py takes from this sheet, write the new size into SHEET_SIZES there, "
                    "and run art/write_map.py."
                )
            soften_shadows(image)
            self.sheets.append((tileset["firstgid"], image, image.width // TILE, image.height // TILE))
        # The sheet with the highest first number comes first, so the first
        # sheet that starts at or below a tile number is the one it is on.
        self.sheets.sort(key=lambda sheet: sheet[0], reverse=True)

    def tile(self, number: int) -> Image.Image | None:
        """The picture of one tile, or None for an empty cell."""
        gid = number & ~FLIP_BITS
        if gid == 0:
            return None

        for first, image, columns, rows in self.sheets:
            if gid >= first:
                index = gid - first
                if index >= columns * rows:
                    fail(f"tile number {gid} is past the end of its tile sheet.")
                left = (index % columns) * TILE
                top = (index // columns) * TILE
                tile = image.crop((left, top, left + TILE, top + TILE))
                break
        else:
            fail(f"tile number {gid} is on none of the map's tile sheets.")

        # The order Tiled applies them in.
        if number & FLIPPED_DIAGONALLY:
            tile = tile.transpose(Image.Transpose.TRANSPOSE)
        if number & FLIPPED_HORIZONTALLY:
            tile = tile.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if number & FLIPPED_VERTICALLY:
            tile = tile.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        return tile


def soften_shadows(sheet: Image.Image) -> None:
    """Turns the painted shadows of a tile sheet into see-through ones, in place."""
    pixels = sheet.load()
    for y in range(sheet.height):
        for x in range(sheet.width):
            if pixels[x, y] == PAINTED_SHADOW:
                pixels[x, y] = SOFT_SHADOW


def draw_over(picture: Image.Image, tile: Image.Image, shaded: list[bool]) -> None:
    """Draws a tile over what its cell shows so far.

    shaded remembers the spots of the cell where the topmost thing drawn is a
    shadow. A second shadow on such a spot is left out. In the pack's flat
    colour, two shadows on one spot look like one; see-through black drawn
    twice would get darker.

    This changes the tile it is given. SourceTiles.tile() cuts a new one for
    every cell, so the sheet itself stays as it is.
    """
    pixels = tile.load()
    for y in range(TILE):
        for x in range(TILE):
            spot = y * TILE + x
            if pixels[x, y] == SOFT_SHADOW:
                if shaded[spot]:
                    pixels[x, y] = (0, 0, 0, 0)
                shaded[spot] = True
            elif pixels[x, y][3] > 0:
                shaded[spot] = False
    picture.alpha_composite(tile)


class PackedSheet:
    """Collects the tiles the game needs. Each different picture is kept once."""

    def __init__(self) -> None:
        self.tiles: list[Image.Image] = []
        self.numbers: dict[bytes, int] = {}

    def number_of(self, tile: Image.Image) -> int:
        """The number the game finds this tile under. 0 means: nothing is drawn."""
        if tile.getchannel("A").getbbox() is None:
            return 0
        pixels = tile.tobytes()
        if pixels not in self.numbers:
            self.tiles.append(tile)
            # Tiled counts tiles from 1.
            self.numbers[pixels] = len(self.tiles)
        return self.numbers[pixels]

    def image(self) -> Image.Image:
        rows = -(-len(self.tiles) // SHEET_COLUMNS)  # rounded up
        sheet = Image.new("RGBA", (SHEET_COLUMNS * TILE, rows * TILE))
        for index, tile in enumerate(self.tiles):
            sheet.paste(tile, ((index % SHEET_COLUMNS) * TILE, (index // SHEET_COLUMNS) * TILE))
        return sheet


def tile_layers_in(layer: dict) -> list[dict]:
    """The visible tile layers of a layer or a group of layers, lowest first."""
    if is_hidden(layer, f"layer {layer['name']}"):
        return []
    if (
        layer.get("opacity", 1) != 1
        or layer.get("offsetx", 0) != 0
        or layer.get("offsety", 0) != 0
        or layer.get("parallaxx", 1) != 1
        or layer.get("parallaxy", 1) != 1
        or layer.get("tintcolor")
        or layer.get("mode", "normal") != "normal"
    ):
        fail(
            f"layer {layer['name']} is partly see-through, shifted, tinted or blended, or it has a parallax "
            "factor. The game would not show that. In Tiled, set its Opacity to 1, both Offsets to 0 and both "
            "Parallax Factors to 1, clear its Tint Color and set its Blend Mode to Normal."
        )
    if layer["type"] == "group":
        return [inner for child in layer["layers"] for inner in tile_layers_in(child)]
    if layer["type"] == "objectgroup":
        fail(f"object layer {layer['name']} is inside a group. Move it to the top level of the map.")
    if layer["type"] != "tilelayer":
        fail(
            f"layer {layer['name']} is neither tiles nor a group nor objects (an image layer, for example). "
            "The game would not show it: hide it or delete it."
        )
    if not isinstance(layer.get("data"), list):
        fail(
            f"layer {layer['name']} is not stored as CSV. In Tiled: Map > Map Properties, set Tile Layer "
            "Format (called Layer Data Format since Tiled 1.12) to CSV."
        )
    return [layer]


def called(thing: dict) -> str:
    """How a message names an object: by its name, or else by its number, and by its place."""
    name = f"'{thing['name']}'" if thing.get("name") else f"object {thing['id']}"
    return f"{name} at ({thing['x']:g}, {thing['y']:g})"


def rectangles_in(layer: dict) -> list[dict]:
    """The rectangles of the Collision, the Spawn or the Board layer, with only what the game reads.

    The game takes plain rectangles and stops at any other shape, without a
    word on the page. Stopping here says which object it is.
    """
    rectangles = []
    for thing in layer.get("objects", []):
        what = f"{called(thing)} in layer {layer['name']}"
        if is_hidden(thing, what):
            continue
        if any(thing.get(key) for key in OTHER_SHAPES) or thing.get("rotation", 0) != 0:
            fail(
                f"{what} is not a plain rectangle. The game takes only rectangles that are not rotated: "
                "draw it again with Tiled's Insert Rectangle tool."
            )
        if thing.get("width", 0) <= 0 or thing.get("height", 0) <= 0:
            fail(
                f"{what} has no size. Give it a width and a height in art/study_room.py, or take it out "
                "there. (In Tiled, one click with the rectangle tool leaves such an object: delete it, or "
                "drag it to its size.)"
            )
        rectangles.append(
            {
                "id": thing["id"],
                "name": thing.get("name", ""),
                # Where Tiled shows it: a layer can be shifted as a whole.
                "x": thing["x"] + layer.get("offsetx", 0),
                "y": thing["y"] + layer.get("offsety", 0),
                "width": thing["width"],
                "height": thing["height"],
            }
        )
    return rectangles


def stations_in(layer: dict) -> list[dict]:
    """The seats of the Stations layer, with only what the game reads."""
    stations = []
    for thing in layer.get("objects", []):
        what = f"{called(thing)} in layer {layer['name']}"
        if is_hidden(thing, what):
            continue
        if not thing.get("point"):
            fail(f"{what} is not a point. A seat is a point: draw it with Tiled's Insert Point tool.")
        name = thing.get("name", "")
        if not STATION_NAME.fullmatch(name):
            fail(
                f"{what} needs a name of 1 to 32 characters out of a to z, 0 to 9 and '-', "
                "for example left-table-1. The server knows a seat by its name."
            )
        properties = thing.get("properties")
        given = {entry.get("name"): entry.get("value") for entry in properties} if isinstance(properties, list) else {}
        for key, allowed in (("kind", KINDS), ("pose", POSES)):
            if given.get(key) not in allowed:
                fail(
                    f"{what} needs the custom property {key} with one of these values: {', '.join(allowed)}. "
                    "Give the seat one of them in art/study_room.py. (In Tiled: select the point, and add it "
                    "under Custom Properties as a string.)"
                )
        stations.append(
            {
                "id": thing["id"],
                "name": name,
                "point": True,
                # Where Tiled shows it: a layer can be shifted as a whole.
                "x": thing["x"] + layer.get("offsetx", 0),
                "y": thing["y"] + layer.get("offsety", 0),
                "properties": {"kind": given["kind"], "pose": given["pose"]},
            }
        )
    return stations


def animated_in(layer: dict) -> list[dict]:
    """The animated objects of the Animated layer, with only what the game reads."""
    things = []
    for thing in layer.get("objects", []):
        what = f"{called(thing)} in layer {layer['name']}"
        if is_hidden(thing, what):
            continue
        if not thing.get("point"):
            fail(
                f"{what} is not a point. An animated object is a point at the left top corner of its frame: "
                "give it with animate() in art/study_room.py."
            )
        name = thing.get("name", "")
        if not OBJECT_NAME.fullmatch(name):
            fail(
                f"{what} needs the name of an animated object of the pack, for example fishtank_orange: the "
                "name of its sprite sheet, without animated_ and .png. Or that of a picture drawn for this room "
                "(DRAWN_OBJECTS in pack.py), or of a piece of a theme sheet (SHEET_OBJECTS there). It may hold only "
                "letters, digits and _, at most 64: an object whose name has a space or a hyphen cannot be used."
            )
        properties = thing.get("properties")
        given = {entry.get("name"): entry.get("value") for entry in properties} if isinstance(properties, list) else {}
        if given.get("drawn") not in DRAWN:
            fail(f"{what} needs the custom property drawn with one of these values: {', '.join(DRAWN)}.")
        if not isinstance(given.get("plays"), str) or not given["plays"]:
            fail(
                f"{what} needs the custom property plays: {PLAYS_ALWAYS}, the name of a seat in layer Stations, or "
                "the name of the whiteboard in layer Board."
            )
        # Where Tiled shows it: a layer can be shifted as a whole.
        x = thing["x"] + layer.get("offsetx", 0)
        y = thing["y"] + layer.get("offsety", 0)
        if x != round(x) or y != round(y):
            fail(
                f"the animated object '{name}' at ({x:g}, {y:g}) in layer {layer['name']} does not lie on whole "
                "pixels. Give it whole numbers in art/study_room.py. (In Tiled: set the layer's Offsets to whole "
                "pixels, switch on View > Snapping > Snap to Pixels and move the point, or type whole numbers "
                "into its X and Y.)"
            )
        things.append(
            {
                "id": thing["id"],
                "name": name,
                "point": True,
                "x": round(x),
                "y": round(y),
                "properties": {"plays": given["plays"], "drawn": given["drawn"]},
            }
        )
    return things


def drawn_frames(name: str) -> dict:
    """The frames of a picture drawn for this room (DRAWN_OBJECTS), and how long each shows."""
    drawn = DRAWN_OBJECTS[name]
    rows, times = drawn.get("frames"), drawn.get("durations")
    if not rows or not rows[0] or not rows[0][0]:
        fail(f"the drawn object {name} needs frames of at least one row of letters.")
    height, width = len(rows[0]), len(rows[0][0])
    # Whole milliseconds above 0: True, a fraction or Infinity would not do in the game.
    if not isinstance(times, list) or len(times) != len(rows) or any(type(time) is not int or time <= 0 for time in times):
        fail(f"the drawn object {name} needs one time in whole milliseconds above 0 for each of its {len(rows)} frames.")
    frames = []
    for number, frame in enumerate(rows):
        if len(frame) != height or any(len(row) != width for row in frame):
            fail(
                f"frame {number} of the drawn object {name} is not {width} x {height} letters, the size of its "
                "first frame."
            )
        picture = Image.new("RGBA", (width, height))
        for y, row in enumerate(frame):
            for x, letter in enumerate(row):
                if letter == ".":
                    continue
                if letter not in DRAWN_COLOURS:
                    fail(f"frame {number} of the drawn object {name} holds the letter {letter!r}, which DRAWN_COLOURS lacks.")
                picture.putpixel((x, y), DRAWN_COLOURS[letter])
        if picture.getchannel("A").getbbox() is None:
            fail(f"frame {number} of the drawn object {name} holds no pixel: only dots.")
        frames.append(picture)
    return {"frames": frames, "durations": list(times), "width": width, "height": height}


def whole_picture(sheet: Image.Image, box: tuple[int, int, int, int]) -> Image.Image | None:
    """The picture in a box of a sheet, or None when the box does not hold exactly one whole picture.

    That is: a pixel on each of the box's edges, and none in the ring of
    pixels around it. A sheet that is laid out in another way would give a
    wrong picture without a word.
    """
    left, top, right, bottom = box
    picture = sheet.crop(box)
    ring = sheet.crop((left - 1, top - 1, right + 1, bottom + 1))
    ring.paste((0, 0, 0, 0), (1, 1, ring.width - 1, ring.height - 1))
    if picture.getchannel("A").getbbox() != (0, 0, picture.width, picture.height) or ring.getchannel("A").getbbox():
        return None
    return picture


def sheet_frames(name: str) -> dict:
    """The one frame of an object that is a piece of a theme sheet (SHEET_OBJECTS).

    Beside the frame it gives "over": what the still piece of the same sheet
    shows at the frame's place, in the frame's size. The map must show exactly
    that under the object (check_board).
    """
    piece = SHEET_OBJECTS[name]
    path = INTERIORS / piece["sheet"]
    if not path.is_file():
        fail(f"{path} is missing. {GET_THE_FULL_PACK}")
    sheet = Image.open(path).convert("RGBA")
    # On a sheet of another size, the same place can hold another picture.
    if sheet.size != piece["size"]:
        fail(
            f"{path.name} is {sheet.width} x {sheet.height} pixels, not {piece['size'][0]} x {piece['size'][1]}. "
            f"{ANOTHER_VERSION}"
        )
    picture = whole_picture(sheet, piece["box"])
    if picture is None:
        fail(
            f"the piece {name} at {piece['box']} of {path.name} is not where this script looks for it. "
            f"{ANOTHER_VERSION}"
        )
    left, top = piece["still"]
    over = sheet.crop((left, top, left + picture.width, top + picture.height))
    # As the map shows it: SourceTiles softens the shadows of every sheet.
    soften_shadows(over)
    return {
        "frames": [picture],
        "durations": [ONE_FRAME_TIME],
        "width": picture.width,
        "height": picture.height,
        "over": over,
    }


def object_frames(name: str) -> dict:
    """The frames of an animated object of the pack, and how long each shows.

    The frames come from the object's sprite sheet. Their size and their times
    come from the GIF of the same name: the sheet holds no times. A picture
    drawn for this room comes from DRAWN_OBJECTS instead, and a piece of a
    theme sheet from SHEET_OBJECTS.
    """
    if name in SHEET_OBJECTS:
        if name in DRAWN_OBJECTS or (ANIMATED_SHEETS / f"animated_{name}.png").is_file():
            fail(
                f"{name} is both a piece of a theme sheet (SHEET_OBJECTS) and a picture drawn for this room "
                "(DRAWN_OBJECTS) or an animated object of the pack. Give the piece another name."
            )
        piece = sheet_frames(name)
        # A piece of a theme sheet gets the same shadows as an object of the pack.
        for frame in piece["frames"]:
            drop_shadows(frame) if name in OVER_THEIR_STILL_TILE else soften_shadows(frame)
        return piece
    if name in DRAWN_OBJECTS:
        if (ANIMATED_SHEETS / f"animated_{name}.png").is_file():
            fail(
                f"{name} is both a picture drawn for this room (DRAWN_OBJECTS) and an animated object of the pack. "
                "Give the drawn one another name."
            )
        drawn = drawn_frames(name)
        # A drawn picture gets the same shadows as one of the pack.
        for frame in drawn["frames"]:
            drop_shadows(frame) if name in OVER_THEIR_STILL_TILE else soften_shadows(frame)
        return drawn
    sheet_path = ANIMATED_SHEETS / f"animated_{name}.png"
    gif_path = ANIMATED_GIFS / f"animated_{name}.gif"
    for path in (sheet_path, gif_path):
        if not path.is_file():
            fail(
                f"the pack has no animated object {name} as a sprite sheet with its GIF: {path} is missing. "
                f"An animated object is named after a sprite sheet in {ANIMATED_SHEETS.relative_to(ART)}, "
                "without animated_ and .png, after a picture drawn for this room (DRAWN_OBJECTS in pack.py) or "
                f"after a piece of a theme sheet (SHEET_OBJECTS there). If the pack is not there: {GET_THE_FULL_PACK}"
            )
    with Image.open(gif_path) as gif:
        width, height = gif.size
        durations = []
        for index in range(getattr(gif, "n_frames", 1)):
            gif.seek(index)
            duration = int(gif.info.get("duration", 0))
            durations.append(GIF_SLOW_DOWN_TO if duration <= GIF_TOO_FAST else duration)

    sheet = Image.open(sheet_path).convert("RGBA")
    if sheet.width % width or sheet.height % height:
        fail(
            f"{sheet_path.name} is {sheet.width} x {sheet.height} pixels, which is no number of whole frames of "
            f"{width} x {height}, the size of {gif_path.name}. {ANOTHER_VERSION}"
        )
    frames = [
        sheet.crop((column * width, row * height, (column + 1) * width, (row + 1) * height))
        for row in range(sheet.height // height)
        for column in range(sheet.width // width)
    ]
    # As many frames as the GIF has, and nothing after them: a sheet that is
    # laid out in another way would play wrong pictures without a word.
    drawn = [frame.getchannel("A").getbbox() is not None for frame in frames]
    count = len(durations)
    if len(frames) < count or not all(drawn[:count]) or any(drawn[count:]):
        fail(
            f"{sheet_path.name} does not hold exactly {count} frames of {width} x {height} pixels, as many as "
            f"{gif_path.name} has. For a few objects of the pack the sheet and the GIF differ, for example "
            "fridge_grey: choose another object. If an object that the room already uses stops here, this is "
            "another version of the pack: get the version that docs/DEVELOPMENT.md names."
        )
    frames = frames[:count]
    if name in SHADOW_OF_THE_STILL_ONE:
        paint_shadow_as_the_still_one(name, frames)
    for frame in frames:
        if name in OVER_THEIR_STILL_TILE:
            drop_shadows(frame)
        else:
            soften_shadows(frame)
    return {"frames": frames, "durations": durations, "width": width, "height": height}


def paint_shadow_as_the_still_one(name: str, frames: list[Image.Image]) -> None:
    """Paints PAINTED_SHADOW, in place, where the still copy of the object has its shadow.

    The spots must hold one colour in every frame: a shadow that moves, or
    another picture at that place on the theme sheet, means another version
    of the pack.
    """
    inside, left, top = SHADOW_OF_THE_STILL_ONE[name]
    path = INTERIORS / inside
    if not path.is_file():
        fail(f"{path} is missing. {GET_THE_FULL_PACK}")
    width, height = frames[0].size
    still = Image.open(path).convert("RGBA").crop((left, top, left + width, top + height)).load()
    spots = [(x, y) for y in range(height) for x in range(width) if still[x, y] == PAINTED_SHADOW]
    colours = {frame.getpixel(spot) for frame in frames for spot in spots}
    if not spots or len(colours) != 1:
        fail(
            f"the still {name} on {inside} has no shadow at ({left}, {top}), or the animated {name} paints "
            f"its shadow in more than one colour there. {ANOTHER_VERSION}"
        )
    for frame in frames:
        for spot in spots:
            frame.putpixel(spot, PAINTED_SHADOW)


def drop_shadows(picture: Image.Image) -> None:
    """Takes the painted shadow out of a picture, in place."""
    pixels = picture.load()
    for y in range(picture.height):
        for x in range(picture.width):
            if pixels[x, y] == PAINTED_SHADOW:
                pixels[x, y] = (0, 0, 0, 0)


def check_animated(
    things: list[dict], stations: list[dict], board: str, frames: dict[str, dict], room_width: int, room_height: int
) -> None:
    """Stops at animated objects that would play for nothing or lie outside the room. board: the whiteboard's name."""
    seats = {station["name"] for station in stations}
    for thing in things:
        plays = thing["properties"]["plays"]
        if plays != PLAYS_ALWAYS and plays != board and plays not in seats:
            fail(
                f"the animated object {called(thing)} plays for {plays}, which is neither a seat of layer Stations "
                f"nor the whiteboard of layer Board. Give it {PLAYS_ALWAYS}, the name of a seat, or the name of "
                "the whiteboard."
            )
        width, height = frames[thing["name"]]["width"], frames[thing["name"]]["height"]
        if thing["x"] < 0 or thing["y"] < 0 or thing["x"] + width > room_width or thing["y"] + height > room_height:
            fail(
                f"the frame of the animated object {called(thing)}, {width} x {height} pixels from its point, "
                "does not lie wholly inside the map."
            )


def animated_sheet(objects: dict[str, dict]) -> tuple[Image.Image, str]:
    """One picture with a row of frames for every animated object, and the list that says where each row lies.

    The list holds, for every object: the row's top, the size of a frame, how
    long each frame shows in milliseconds, whether the object is hidden while
    it does not play (SHOWN_ONLY_WHILE_PLAYING), and whether it starts
    somewhere in its turn (STARTS_ANYWHERE).
    """
    width = max((len(frames["frames"]) * frames["width"] for frames in objects.values()), default=1)
    height = max(sum(frames["height"] for frames in objects.values()), 1)
    sheet = Image.new("RGBA", (width, height))
    rows = {}
    top = 0
    for name, frames in objects.items():
        for index, frame in enumerate(frames["frames"]):
            sheet.paste(frame, (index * frames["width"], top))
        rows[name] = {
            "top": top,
            "width": frames["width"],
            "height": frames["height"],
            "durations": frames["durations"],
            "hiddenAtRest": name in SHOWN_ONLY_WHILE_PLAYING,
            "startsAnywhere": name in STARTS_ANYWHERE,
        }
        top += frames["height"]
    # One object per line, so that a diff shows which one changed.
    lines = [f" {json.dumps(name)}: {json.dumps(row)}" for name, row in rows.items()]
    return sheet, "{\n" + ",\n".join(lines) + "\n}\n"


# Where a person who sits is drawn, around the seat's point: a sitting picture
# is 16 pixels wide and stands up to 2 pixels beside the middle, and it ends at
# the point; a picture seen from the back ends 7 pixels above it. A box of
# this size around the point holds every one of them.
SITTER_HALF_WIDTH = 10
SITTER_HEIGHT = 32


def check_seat_covers(stations: list[dict], foreground: list[int], width: int) -> None:
    """Stops at a seat whose person the foreground would cover wrongly.

    The game draws each row of ForegroundAboveActors as a character whose feet
    stand on the row's lower edge (sortForeground in RoomScene.ts). So a row
    covers a person who sits when the seat's point lies on or above the row's
    lower edge. A seat with the pose back needs such a row: the back of the
    chair or of the sofa is drawn over the body. No other seat may have one:
    furniture that someone sits on stands in StructuresBelowActors as a whole.
    """
    for station in stations:
        x, y = station["x"], station["y"]
        columns = range(max(0, (x - SITTER_HALF_WIDTH) // TILE), min(width, (x + SITTER_HALF_WIDTH - 1) // TILE + 1))
        rows = range(max(0, (y - SITTER_HEIGHT) // TILE), (y - 1) // TILE + 1)
        drawn = {row for row in rows for column in columns if foreground[row * width + column]}
        covering = sorted(row for row in drawn if (row + 1) * TILE >= y)
        if station["properties"]["pose"] == "back" and not covering:
            fail(
                f"the seat {called(station)} has the pose back, but no row of ForegroundAboveActors is drawn over "
                "the person who sits there. A row covers a person who sits only when the seat's point lies on or "
                "above the row's lower edge: put the back of the chair into that group, or move the point up."
            )
        if station["properties"]["pose"] != "back" and covering:
            fail(
                f"row {covering[0]} of ForegroundAboveActors would be drawn over the person who sits on the seat "
                f"{called(station)}: the seat's point lies on or above the row's lower edge, y {(covering[0] + 1) * TILE}. "
                "Put furniture that someone sits on into StructuresBelowActors as a whole, or move the point lower."
            )


def feet_free(x: float, y: float, solids: list[dict], room_width: int, room_height: int) -> bool:
    """True when a character can stand at (x, y): that is the bottom middle of its feet."""
    left, top = x - FEET_WIDTH / 2, y - FEET_HEIGHT
    if left < 0 or top < 0 or left + FEET_WIDTH > room_width or y > room_height:
        return False
    return not any(
        left < solid["x"] + solid["width"]
        and solid["x"] < left + FEET_WIDTH
        and top < solid["y"] + solid["height"]
        and solid["y"] < y
        for solid in solids
    )


def check_stations(stations: list[dict], solids: list[dict], room_width: int, room_height: int) -> None:
    """Stops at seats that nobody could take."""
    names = [station["name"] for station in stations]
    for name in names:
        if names.count(name) > 1:
            fail(f"{names.count(name)} seats in layer Stations are named {name}. Every seat needs a name of its own.")

    def offered(x: float, y: float, among: list[int]) -> int:
        """The number of the seat that the game offers to a character at (x, y) while nobody sits.

        That is the nearest one, and of two that are equally near the one
        that comes first in the layer. A seat that someone has is not
        offered, so then the next one is.
        """
        return min(
            among,
            key=lambda number: ((x - stations[number]["x"]) ** 2 + (y - stations[number]["y"]) ** 2, number),
        )

    for station in stations:
        x, y = station["x"], station["y"]
        if not (0 <= x <= room_width and 0 <= y <= room_height):
            fail(f"the seat {called(station)} lies outside the map.")
        # The checks below look at whole pixels only. That is exact for a
        # point on a whole pixel, as long as the Collision rectangles lie on
        # whole pixels too.
        if x != round(x) or y != round(y):
            fail(
                f"the seat {called(station)} does not lie on whole pixels. Give it whole numbers in "
                "art/study_room.py. (In Tiled: switch on View > Snapping > Snap to Pixels and move the point, "
                "or type whole numbers into its X and Y.)"
            )

    steps = range(-REACH, REACH + 1)
    for number, station in enumerate(stations):
        x, y = station["x"], station["y"]
        free = [
            (x + dx, y + dy)
            for dx in steps
            for dy in steps
            if dx * dx + dy * dy < REACH * REACH and feet_free(x + dx, y + dy, solids, room_width, room_height)
        ]
        if not free:
            fail(
                f"nobody can get to the seat {called(station)}: less than {REACH} pixels from its point there "
                "is no free place for a character's feet. Move the point nearer to the floor beside the furniture."
            )

        # While nobody sits, a seat can be taken only from a free place where
        # the game offers it. Only a seat less than twice the reach away can
        # be nearer to such a place than this one.
        near = [
            other
            for other in range(len(stations))
            if (stations[other]["x"] - x) ** 2 + (stations[other]["y"] - y) ** 2 < (2 * REACH) ** 2
        ]
        if not any(offered(*place, near) == number for place in free):
            first = sorted({offered(*place, near) for place in free})
            fail(
                f"the seat {called(station)} can be taken only while someone sits on another seat: at every free "
                f"place less than {REACH} pixels from its point the game offers another seat first "
                f"({', '.join(stations[other]['name'] for other in first)}), because that one is nearer, or as near "
                "and earlier in the layer. Move one of the points."
            )


def check_rectangles(solids: list[dict], spawns: list[dict], room_width: int, room_height: int) -> None:
    """Stops at solid rectangles or a Spawn rectangle that would go wrong in the game."""
    if not solids:
        fail("layer Collision holds no rectangle.")
    if len(spawns) != 1:
        why = "The game reads only the first one." if spawns else "The game does not start without one."
        fail(f"layer Spawn must hold one rectangle, and it holds {len(spawns)}. {why}")

    # The same sum as createPlayer() in RoomScene.ts: the whole feet box must
    # fit into the rectangle, on whole pixels.
    spawn = spawns[0]
    if (
        math.ceil(spawn["x"]) + FEET_WIDTH > math.floor(spawn["x"] + spawn["width"])
        or math.ceil(spawn["y"]) + FEET_HEIGHT > math.floor(spawn["y"] + spawn["height"])
    ):
        fail(
            f"the Spawn rectangle is too small. A character's feet, {FEET_WIDTH} x {FEET_HEIGHT} pixels, "
            "must fit into it on whole pixels."
        )
    if (
        spawn["x"] < 0
        or spawn["y"] < 0
        or spawn["x"] + spawn["width"] > room_width
        or spawn["y"] + spawn["height"] > room_height
    ):
        fail(
            "the Spawn rectangle is not wholly inside the map. The game moves a character that starts "
            "outside to the edge of the map, into the wall there: draw the rectangle inside the map."
        )
    for solid in solids:
        if (
            spawn["x"] < solid["x"] + solid["width"]
            and solid["x"] < spawn["x"] + spawn["width"]
            and spawn["y"] < solid["y"] + solid["height"]
            and solid["y"] < spawn["y"] + spawn["height"]
        ):
            fail(
                f"the Spawn rectangle lies over {called(solid)} of layer Collision. A character that starts "
                "inside something solid can walk through it: keep the Spawn rectangle clear of all of them."
            )

    def feet_fit(left: float, top: float) -> bool:
        """True when a character's feet can stand in the box that begins at (left, top)."""
        # At the top and bottom edge the box may be up to 2 pixels outside
        # the map: the game stops a character at the edge before it looks at
        # the rectangles, and they can then push it that far over the edge.
        # A step in the rectangles can push it 1 pixel further: that is the
        # rare case named above the loop below, which this check does not see.
        # At the left and right edge it may be less than 1 pixel outside: the
        # two sides can be a fraction of a pixel apart, and the feet then fit
        # beside the one that is further from the edge. On a map without
        # fractions of a pixel this is the map's edge itself.
        if left <= -1 or left + FEET_WIDTH >= room_width + 1 or top < -2 or top + FEET_HEIGHT > room_height + 2:
            return False
        # A character that is pushed with two keys slips into a place that is
        # too small for it: about 1 pixel sideways, up to 2 pixels up or
        # down. So a rectangle keeps the feet out only when it covers some of
        # the box's middle: 2 pixels in from every side. Sideways that is 1
        # pixel more than needed: a stack 8 to 9 pixels from a wall is
        # refused, although nobody gets beside it.
        return not any(
            solid["x"] < left + FEET_WIDTH - 2
            and left + 2 < solid["x"] + solid["width"]
            and solid["y"] < top + FEET_HEIGHT - 2
            and top + 2 < solid["y"] + solid["height"]
            for solid in solids
        )

    def edges_touched(solid: dict) -> set[str]:
        """The edges of the map that a rectangle touches or crosses."""
        touches = {
            "left": solid["x"] <= 0,
            "top": solid["y"] <= 0,
            "right": solid["x"] + solid["width"] >= room_width,
            "bottom": solid["y"] + solid["height"] >= room_height,
        }
        return {edge for edge, touched in touches.items() if touched}

    # Two rectangles, one above the other, that share a left or right side.
    # The game's physics looks at one rectangle at a time: a character that
    # walks along such a side with two keys held is stopped where the two
    # meet, as if it had hit the end of one of them. "One above the other"
    # means closer than a character's feet are tall, and "share" means less
    # than 2 pixels apart. Both limits are on the safe side: with sides 1.5
    # pixels apart nobody is stopped, and through a gap of 7 pixels a
    # character with two keys held slips, although its feet are 8 pixels
    # tall.
    #
    # A side counts only if feet can stand beside the place where the two
    # meet: right above the lower rectangle, or right below the upper one.
    # Nobody walks along a side that lies against a wall, against another
    # piece of furniture or at the edge of the map. The check does not see
    # one rare case: in a passage as low as the feet, a step of 1 to 3 pixels
    # can lift a character into a place that counts as closed here.
    for index, one in enumerate(solids):
        for other in solids[index + 1 :]:
            lower_begins = max(one["y"], other["y"])
            upper_ends = min(one["y"] + one["height"], other["y"] + other["height"])
            if lower_begins - upper_ends >= FEET_HEIGHT:
                continue
            right_of_one = one["x"] + one["width"]
            right_of_other = other["x"] + other["width"]
            beside_left = min(one["x"], other["x"]) - FEET_WIDTH
            beside_right = max(right_of_one, right_of_other)
            tops = (lower_begins - FEET_HEIGHT, upper_ends)
            sides = []
            if abs(one["x"] - other["x"]) < 2 and any(feet_fit(beside_left, top) for top in tops):
                sides.append("left")
            if abs(right_of_one - right_of_other) < 2 and any(feet_fit(beside_right, top) for top in tops):
                sides.append("right")
            if sides:
                # Outer walls that no longer stand at the map's edge: one of
                # the two is at least half as long as the map, and no edge of
                # the map is touched by both.
                long = any(
                    solid["width"] >= room_width / 2 or solid["height"] >= room_height / 2 for solid in (one, other)
                )
                walls = (
                    " If these two are the room's outer walls, they no longer stand at the edge of the map: "
                    "was the map made larger, or the layer Collision moved?"
                    if long and not edges_touched(one) & edges_touched(other)
                    else ""
                )
                fail(
                    f"{called(one)} and {called(other)} of layer Collision stand one above the other and "
                    f"share their {' and '.join(sides)} side{'s' if len(sides) > 1 else ''}. A character that "
                    "walks along such a side with two keys held would be stopped where they meet. Make them "
                    "one rectangle, or cut the shape into rectangles that stand side by side." + walls
                )


def layer_picture(layer: dict, tiles: list[Image.Image]) -> Image.Image:
    """What a packed tile layer shows, as one picture."""
    width, height = layer["width"], layer["height"]
    picture = Image.new("RGBA", (width * TILE, height * TILE))
    for cell, number in enumerate(layer["data"]):
        if number:
            picture.paste(tiles[number - 1], ((cell % width) * TILE, (cell // width) * TILE))
    return picture


def same_picture(one: Image.Image, other: Image.Image) -> bool:
    """True when two pictures show the same. A see-through pixel is the same whatever colour it holds."""
    if one.size != other.size:
        return False
    nothing = Image.new("RGBA", one.size)
    return Image.alpha_composite(nothing, one).tobytes() == Image.alpha_composite(nothing, other).tobytes()


def check_board(
    boards: list[dict],
    things: list[dict],
    stations: list[dict],
    solids: list[dict],
    frames: dict[str, dict],
    below: Image.Image,
    room_width: int,
    room_height: int,
) -> str:
    """Stops at a whiteboard that nobody could read, or whose notes would not lie on it. Returns the board's name.

    The layer Board holds one rectangle: the floor from which the board is
    read. The board's own picture is the frame of the one animated object
    that plays for it, the board with notes: the game shows it over the blank
    board while the board holds a note, puts the hint "R" over it and takes a
    click on it. below: what StructuresBelowActors shows, as one picture.
    """
    if len(boards) != 1:
        fail(
            f"layer Board must hold one rectangle, and it holds {len(boards)}. The room has one whiteboard, and the "
            "rectangle is the floor from which it is read: board = (...) in art/study_room.py."
        )
    board = boards[0]
    name = board["name"]
    what = f"the whiteboard's rectangle {called(board)} in layer Board"
    # The checks below look at whole pixels only, as those of the seats do.
    if any(board[key] != round(board[key]) for key in ("x", "y", "width", "height")):
        fail(
            f"{what} does not lie on whole pixels. Give it whole numbers in art/study_room.py. (In Tiled: switch "
            "on View > Snapping > Snap to Pixels and draw it again, or type whole numbers into its X, Y, Width and "
            "Height.)"
        )
    left, top = round(board["x"]), round(board["y"])
    right, bottom = left + round(board["width"]), top + round(board["height"])
    if left < 0 or top < 0 or right > room_width or bottom > room_height:
        fail(f"{what} is not wholly inside the map.")
    # An animated object plays for a seat or for the board by the one word
    # plays, so the board's name must be no seat's and not "always".
    if not STATION_NAME.fullmatch(name) or name == PLAYS_ALWAYS or any(station["name"] == name for station in stations):
        fail(
            f"{what} needs a name of 1 to 32 characters out of a to z, 0 to 9 and '-', for example board, that no "
            f"seat in layer Stations has and that is not {PLAYS_ALWAYS}: an animated object plays for a seat or for "
            "the whiteboard by that name."
        )
    # The game counts a position on the rectangle's edge as inside it.
    if not any(
        feet_free(x, y, solids, room_width, room_height) for x in range(left, right + 1) for y in range(top, bottom + 1)
    ):
        fail(
            f"nobody can read the whiteboard: {what} holds no free place for a character's feet. Lay it over the "
            "floor in front of the board."
        )

    notes = [thing for thing in things if thing["properties"]["plays"] == name]
    if len(notes) != 1:
        fail(
            f"exactly one object of layer Animated must play for the whiteboard '{name}', and {len(notes)} do. It "
            "is the picture of the board with notes: the game shows it while the board holds a note, and puts the "
            f'hint over it. Give it with animate(..., plays="{name}") in art/study_room.py.'
        )
    note = notes[0]
    width, height = frames[note["name"]]["width"], frames[note["name"]]["height"]
    frame = f"the frame of the whiteboard's notes {called(note)}, {width} x {height} pixels from its point,"
    walls = [
        solid
        for solid in solids
        if solid["x"] <= note["x"]
        and note["x"] + width <= solid["x"] + solid["width"]
        and solid["y"] <= note["y"]
        and note["y"] + height <= solid["y"] + solid["height"]
    ]
    if not walls:
        fail(
            f"{frame} does not lie wholly inside one rectangle of layer Collision. The board hangs where nobody "
            "can stand: it is drawn below the characters, so someone behind it would be drawn over it."
        )
    if not (left <= note["x"] + width / 2 <= right) or all(solid["y"] + solid["height"] != top for solid in walls):
        fail(
            f"{what} does not lie right below the board: the middle of {frame} must lie above the rectangle, and "
            "the rectangle must begin where the Collision rectangle that holds the frame ends."
        )
    # A point that is 1 pixel off, or another version of the pack, shows here.
    over = frames[note["name"]].get("over")
    shown = below.crop((note["x"], note["y"], note["x"] + width, note["y"] + height))
    if over is not None and not same_picture(shown, over):
        fail(
            f"under {frame} the map does not show the blank whiteboard. What StructuresBelowActors shows there must "
            "be the still piece of the same sheet, pixel for pixel (SHEET_OBJECTS): put the blank board there in "
            "art/study_room.py, and the point on the corner of its picture. If both are right, this is another "
            "version of the pack: get the version that docs/DEVELOPMENT.md names."
        )
    return name


def pack_room() -> str:
    if not SOURCE_MAP.is_file():
        fail(f"{SOURCE_MAP} is missing. art/write_map.py writes it.")
    try:
        room = json.loads(SOURCE_MAP.read_text(encoding="utf-8"))
    except ValueError as error:  # not JSON, or not UTF-8
        fail(
            f"{SOURCE_MAP} is not JSON ({error}). If a merge left git's conflict marks in it, merge "
            "art/study_room.py and run art/write_map.py --overwrite."
        )
    if not isinstance(room, dict) or room.get("type") != "map":
        fail(f"{SOURCE_MAP} is not a map that Tiled saved.")
    width, height = room["width"], room["height"]
    if room["orientation"] != "orthogonal" or room.get("infinite"):
        fail(
            "the map must be orthogonal and must not be infinite. In Tiled: Map > Map Properties, "
            "set Orientation to Orthogonal and switch Infinite off."
        )
    if (room["tilewidth"], room["tileheight"]) != (TILE, TILE):
        fail(f"the map must use {TILE} x {TILE} tiles.")

    source = SourceTiles(room["tilesets"], SOURCE_MAP.parent)
    packed = PackedSheet()
    layers = []
    # For every cell, through all the layers: see draw_over().
    shaded = [[False] * (TILE * TILE) for _ in range(width * height)]

    for layer in room["layers"]:
        if is_hidden(layer, f"layer {layer['name']}"):
            continue  # a hidden layer is a note to yourself

        if layer["type"] == "objectgroup":
            if NEEDED_LAYERS.get(layer["name"]) == "objectgroup":
                read = {"Stations": stations_in, "Animated": animated_in}.get(layer["name"], rectangles_in)
                layers.append(
                    {
                        "type": "objectgroup",
                        "name": layer["name"],
                        "x": 0,
                        "y": 0,
                        "opacity": 1,
                        "visible": True,
                        "objects": read(layer),
                    }
                )
            else:
                # One that the game does not read: it is copied as it is,
                # without its hidden objects.
                kept = [
                    thing
                    for thing in layer.get("objects", [])
                    if not is_hidden(thing, f"{called(thing)} in layer {layer['name']}")
                ]
                layers.append({**layer, "objects": kept})
            continue

        # Everything else becomes one tile layer. Where several layers of a
        # group put a tile into the same cell, the tiles are drawn over each
        # other into one new tile.
        stack = tile_layers_in(layer)
        data = []
        for cell in range(width * height):
            picture = Image.new("RGBA", (TILE, TILE))
            for tile_layer in stack:
                tile = source.tile(tile_layer["data"][cell])
                if tile is not None:
                    draw_over(picture, tile, shaded[cell])
            data.append(packed.number_of(picture))

        layers.append(
            {
                "type": "tilelayer",
                "name": layer["name"],
                "width": width,
                "height": height,
                "x": 0,
                "y": 0,
                "opacity": 1,
                "visible": True,
                "data": data,
            }
        )

    for number, layer in enumerate(layers, start=1):
        layer["id"] = number

    # Before anything is written: the game stops at a map without these, and
    # neither tsc nor the build would notice.
    names = [layer["name"] for layer in layers]
    kinds = {layer["name"]: layer["type"] for layer in layers}
    for name, kind in NEEDED_LAYERS.items():
        if names.count(name) > 1:
            fail(
                f"{names.count(name)} visible layers are named {name}. The game finds only the first one: "
                "merge them, or rename or hide the others."
            )
        if name not in kinds:
            what = "object layer" if kind == "objectgroup" else "group of tile layers"
            fail(
                f"the game needs a visible {what} named {name} at the top level of the map. "
                "If it is hidden in Tiled, show it."
            )
        if kinds[name] != kind and kind == "objectgroup":
            fail(f"layer {name} must be an object layer, not tiles.")
        if kinds[name] != kind:
            fail(f"layer {name} must hold tiles (a group of tile layers), not objects.")
    for name in sorted(set(kinds) - set(NEEDED_LAYERS)):
        if kinds[name] == "tilelayer":
            fail(f"the game does not draw layer {name}. Move it into one of the three groups, or hide it.")
    order = [layer["name"] for layer in layers if layer["type"] == "tilelayer"]
    if order != [name for name, kind in NEEDED_LAYERS.items() if kind == "tilelayer"]:
        fail(
            "the game draws Ground first, then StructuresBelowActors, then ForegroundAboveActors. "
            "Put them in that order in Tiled, with Ground lowest in the Layers panel."
        )
    objects = {layer["name"]: layer["objects"] for layer in layers if layer["type"] == "objectgroup"}
    check_rectangles(objects["Collision"], objects["Spawn"], width * TILE, height * TILE)
    check_stations(objects["Stations"], objects["Collision"], width * TILE, height * TILE)
    foreground = next(layer["data"] for layer in layers if layer["name"] == "ForegroundAboveActors")
    check_seat_covers(objects["Stations"], foreground, width)
    if not packed.tiles:
        fail("the room holds no tile.")
    # Every object the map uses, once, in the order the map first uses them.
    animated = {name: object_frames(name) for name in dict.fromkeys(thing["name"] for thing in objects["Animated"])}
    below = next(layer for layer in layers if layer["name"] == "StructuresBelowActors")
    board = check_board(
        objects["Board"],
        objects["Animated"],
        objects["Stations"],
        objects["Collision"],
        animated,
        layer_picture(below, packed.tiles),
        width * TILE,
        height * TILE,
    )
    check_animated(objects["Animated"], objects["Stations"], board, animated, width * TILE, height * TILE)

    sheet = packed.image()
    save_png(sheet, OUT_SHEET)
    animated_picture, animated_list = animated_sheet(animated)
    save_png(animated_picture, OUT_ANIMATED)
    # Left alone when it already says this, as save_png() does with a picture.
    if not (OUT_ANIMATED_LIST.is_file() and OUT_ANIMATED_LIST.read_text(encoding="utf-8") == animated_list):
        OUT_ANIMATED_LIST.write_text(animated_list, encoding="utf-8", newline="\n")

    packed_room = {
        "type": "map",
        "version": "1.10",
        "orientation": "orthogonal",
        "renderorder": "right-down",
        "infinite": False,
        "compressionlevel": -1,
        "width": width,
        "height": height,
        "tilewidth": TILE,
        "tileheight": TILE,
        "nextlayerid": len(layers) + 1,
        "nextobjectid": room.get("nextobjectid", 1),
        "layers": layers,
        "tilesets": [
            {
                "firstgid": 1,
                "name": "study-room",
                # As seen from the map file.
                "image": "../tilesets/" + OUT_SHEET.name,
                "imagewidth": sheet.width,
                "imageheight": sheet.height,
                "tilewidth": TILE,
                "tileheight": TILE,
                "tilecount": (sheet.width // TILE) * (sheet.height // TILE),
                "columns": SHEET_COLUMNS,
                "margin": 0,
                "spacing": 0,
            }
        ],
    }
    OUT_MAP.parent.mkdir(parents=True, exist_ok=True)
    OUT_MAP.write_text(to_json(packed_room, width), encoding="utf-8", newline="\n")

    tile_layers = sum(1 for layer in layers if layer["type"] == "tilelayer")
    return (
        f"{width} x {height} tiles, {tile_layers} tile layers, {len(packed.tiles)} different tiles, "
        f"{len(objects['Animated'])} animated objects of {len(animated)} sorts"
    )


def save_png(image: Image.Image, path: Path) -> None:
    """Writes the picture, unless the file already shows exactly this picture.

    The bytes of a PNG depend on the version of Pillow that writes it. Leaving
    an unchanged picture alone keeps it out of the next commit.
    """
    # A file that lost its last bytes can still open here as the same
    # picture, and a browser can then show it without its last row of pixels.
    if path.is_file() and path.read_bytes().endswith(PNG_END):
        try:
            with Image.open(path) as old:
                if old.mode == image.mode and old.size == image.size and old.tobytes() == image.tobytes():
                    return
        except Exception:
            pass  # whatever goes wrong while the old file is read, it is written again
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, optimize=True)


def to_json(room: dict, width: int) -> str:
    """The map as text, with one row of the room, or one rectangle, seat or animated object, per line.

    A diff then shows which rows, rectangles, seats and animated objects changed. Tiles are
    numbered in the order the room first uses them, so a picture that is new
    to the room also changes the numbers in the rows after it.
    """
    lines_of = {}
    for layer in room["layers"]:
        if layer["type"] == "tilelayer":
            key = "data"
            data = layer["data"]
            lines = [", ".join(str(n) for n in data[start : start + width]) for start in range(0, len(data), width)]
        elif layer["name"] in NEEDED_LAYERS:
            key = "objects"
            lines = [json.dumps(thing) for thing in layer["objects"]]
        else:
            continue
        marker = f"@lines of layer {layer['id']}@"
        lines_of[f'"{marker}"'] = "[\n    " + ",\n    ".join(lines) + "\n   ]"
        layer[key] = marker

    text = json.dumps(room, indent=1)
    for marker, lines in lines_of.items():
        text = text.replace(marker, lines)
    return text + "\n"


def character_sheet(name: str) -> Image.Image:
    """The sheet of one of the pack's ready-made characters."""
    path = CHARACTER_SHEETS / f"{name}.png"
    if not path.is_file():
        fail(f"{path} is missing. {GET_THE_FULL_PACK}")
    sheet = Image.open(path).convert("RGBA")
    if sheet.size != CHARACTER_SHEET_SIZE:
        fail(
            f"{path.name} is {sheet.width} x {sheet.height} pixels, not {CHARACTER_SHEET_SIZE[0]} x "
            f"{CHARACTER_SHEET_SIZE[1]}. {ANOTHER_VERSION}"
        )
    return sheet


def frames_of(sheet: Image.Image, name: str, row: int) -> list[Image.Image]:
    """The frames of one row of a character's sheet, each 16 x 32 pixels."""
    count = FRAMES_IN_ROW[row]
    top = row * FRAME_HEIGHT
    # One frame more than the row holds: it must be empty.
    frames = [
        sheet.crop((number * FRAME_WIDTH, top, (number + 1) * FRAME_WIDTH, top + FRAME_HEIGHT))
        for number in range(count + 1)
    ]
    # A row that is laid out in another way would fill the game with wrong
    # pictures without a word. The check counts frames. It does not know what
    # they show, so two rows that changed places would get past it.
    sample = SAMPLE_AFTER_ROW.get(row)

    def only_the_sample(frame: Image.Image) -> bool:
        # Every colour of a cell fits into this many: getcolors() gives None
        # for a cell with more colours than its argument.
        colours = frame.getcolors(FRAME_WIDTH * FRAME_HEIGHT)
        return all(colour == sample or colour[3] == 0 for _, colour in colours)

    drawn = [
        frame.getchannel("A").getbbox() is not None and not (sample and only_the_sample(frame)) for frame in frames
    ]
    empty_after = only_the_sample(frames[count]) if sample else not drawn[count]
    if not all(drawn[:count]) or not empty_after:
        fail(f"row {row} of {name}.png does not hold exactly {count} frames. {ANOTHER_VERSION}")
    return frames[:count]


def sitting_frames(sheet: Image.Image, name: str, row: int) -> list[Image.Image]:
    """The frames of a row of sitting pictures. Each must end where the map's seats count on it."""
    frames = frames_of(sheet, name, row)
    ends = FRAME_HEIGHT - SOFA_ROWS_DOWN
    if any(frame.getchannel("A").getbbox()[3] != ends for frame in frames):
        fail(
            f"a picture in row {row} of {name}.png does not end {SOFA_ROWS_DOWN} pixel row(s) above the lower "
            f"edge of its frame. {ANOTHER_VERSION}"
        )
    return frames


def in_a_row(frames: list[Image.Image]) -> Image.Image:
    """The frames side by side, as one strip."""
    strip = Image.new("RGBA", (len(frames) * FRAME_WIDTH, FRAME_HEIGHT))
    for number, frame in enumerate(frames):
        strip.paste(frame, (number * FRAME_WIDTH, 0))
    return strip


def stacked(rows: list[Image.Image]) -> Image.Image:
    """The rows one below the other, as one sheet."""
    sheet = Image.new("RGBA", (rows[0].width, rows[0].height * len(rows)))
    for number, row in enumerate(rows):
        sheet.paste(row, (0, number * row.height))
    return sheet


def characters_sheet(sheets: list[tuple[str, Image.Image]]) -> Image.Image:
    """One sheet with a row of standing, a row of walking and a row of punching frames per character."""
    return stacked([in_a_row(frames_of(sheet, name, row)) for name, sheet in sheets for row in STRIPS])


def actions_sheet(sheets: list[tuple[str, Image.Image]]) -> Image.Image:
    """One sheet with a row of hitting and a row of hurt frames per character, for a bonk.

    The hurt row is half as long; stacked() leaves the rest of its row empty.
    """
    return stacked([in_a_row(frames_of(sheet, name, row)) for name, sheet in sheets for row in ACTION_STRIPS])


def seated_sheet(sheets: list[tuple[str, Image.Image]]) -> Image.Image:
    """One sheet of sitting pictures: the rows of SEATED_ROWS for every character."""
    rows = []
    for name, sheet in sheets:
        chair = Image.new("RGBA", SEATED_STRIP_SIZE)
        for place, frame in enumerate(sitting_frames(sheet, name, ROW_ON_CHAIR)):
            facing = "right" if place in FACING_RIGHT else "left"
            chair.paste(frame, (place * SEATED_PLACE + CHAIR_LEFT[facing], 0))
        rows.append(chair)

        # Moved down, a sofa picture ends at the lower edge of its place, and
        # a chair picture 1 row of pixels above it. One point in the map then
        # serves for the picture, the name above it and what is drawn in front
        # of what.
        sofa = Image.new("RGBA", SEATED_STRIP_SIZE)
        for place, frame in enumerate(sitting_frames(sheet, name, ROW_ON_SOFA)):
            facing = "right" if place in FACING_RIGHT else "left"
            sofa.paste(frame, (place * SEATED_PLACE + SOFA_LEFT[facing], SOFA_ROWS_DOWN))
        rows.append(sofa)

        # The pack has no sitting picture that is seen from the back. The
        # standing one that faces away is, and without its lowest rows of
        # pixels it looks like sitting: the map draws the back of the chair or
        # of the sofa over what is left of the body.
        standing = frames_of(sheet, name, ROW_STANDING)
        back = Image.new("RGBA", SEATED_STRIP_SIZE)
        for place, picture in enumerate(BACK_PICTURES):
            kept = standing[picture].crop((0, 0, FRAME_WIDTH, FRAME_HEIGHT - BACK_CUT))
            back.paste(kept, (place * SEATED_PLACE + (SEATED_PLACE - FRAME_WIDTH) // 2, 0))
        rows.append(back)
    return stacked(rows)


def cut_sign(sheet: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    """One sign of the pack's sheet of signs, by its box.

    The box must hold the whole picture and nothing else: see whole_picture().
    """
    picture = whole_picture(sheet, box)
    if picture is None:
        fail(f"the sign at {box} of {UI_SIGNS.name} is not where this script looks for it. {ANOTHER_VERSION}")
    return picture


def bare_star(sign: Image.Image) -> Image.Image:
    """The star of the pack's round star sign, without the sign's ring and paper.

    The ring is every pixel next to the transparent outside or on the cut's
    edge, and the paper the light pixels that can be reached from the ring.
    The star is the one piece left at the middle, with its own dark outline,
    and it must be STAR_SIZE.
    """
    width, height = sign.size
    pixels = sign.load()

    def inside(x: int, y: int) -> bool:
        return 0 <= x < width and 0 <= y < height

    def near(x: int, y: int) -> list[tuple[int, int]]:
        return [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]

    drawn = {(x, y) for x in range(width) for y in range(height) if pixels[x, y][3]}
    ring = {(x, y) for (x, y) in drawn if any(not inside(*p) or p not in drawn for p in near(x, y))}
    paper: set[tuple[int, int]] = set()
    edge = list(ring)
    while edge:
        x, y = edge.pop()
        for p in near(x, y):
            if p in drawn and p not in ring and p not in paper and pixels[p] in STAR_PAPER:
                paper.add(p)
                edge.append(p)
    star_pixels: set[tuple[int, int]] = set()
    edge = [(width // 2, height // 2)]
    while edge:
        p = edge.pop()
        if p in star_pixels or p not in drawn or p in ring or p in paper:
            continue
        star_pixels.add(p)
        edge += near(*p)
    star = Image.new("RGBA", sign.size)
    for p in star_pixels:
        star.putpixel(p, pixels[p])
    box = star.getchannel("A").getbbox()
    if box is None or (box[2] - box[0], box[3] - box[1]) != STAR_SIZE:
        fail(f"the star in the round sign of {UI_SIGNS.name} is not where this script looks for it. {ANOTHER_VERSION}")
    return star.crop(box)


def small_moon(bubble: Image.Image) -> Image.Image:
    """The moon of the pack's speech bubble with a moon, without the bubble.

    The bubble's paper and edge go where they reach the outside of the moon;
    inside it they are the moon's craters and stay. What is left must be the
    whole square that was cut: a round moon that touches every edge.
    """
    moon = bubble.crop(MOON_IN_BUBBLE)
    width, height = moon.size
    pixels = moon.load()
    outside: set[tuple[int, int]] = set()
    edge = [(x, y) for x in range(width) for y in (0, height - 1)] + [(x, y) for y in range(height) for x in (0, width - 1)]
    while edge:
        x, y = edge.pop()
        if (x, y) in outside or not (0 <= x < width and 0 <= y < height):
            continue
        if pixels[x, y][3] and pixels[x, y] not in BUBBLE_COLOURS:
            continue
        outside.add((x, y))
        edge += [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    for x, y in outside:
        pixels[x, y] = (0, 0, 0, 0)
    if moon.getchannel("A").getbbox() != (0, 0, width, height):
        fail(f"the moon in the speech bubble of {UI_SIGNS.name} is not where this script looks for it. {ANOTHER_VERSION}")
    return moon


def signs_sheet() -> Image.Image:
    """One row of the signs of SIGNS, each at the bottom middle of its cell."""
    if not UI_SIGNS.is_file():
        fail(f"{UI_SIGNS} is missing. {GET_THE_FULL_PACK}")
    sheet = Image.open(UI_SIGNS).convert("RGBA")
    if sheet.size != UI_SIGNS_SIZE:
        fail(
            f"{UI_SIGNS.name} is {sheet.width} x {sheet.height} pixels, not {UI_SIGNS_SIZE[0]} x "
            f"{UI_SIGNS_SIZE[1]}. {ANOTHER_VERSION}"
        )

    # The letters go on the bubble's paper, which must be bare.
    hi = cut_sign(sheet, EMPTY_BUBBLE)
    paper = hi.crop(BUBBLE_PAPER)
    if paper.getcolors() != [(paper.width * paper.height, PAPER_COLOUR)]:
        fail(f"the empty speech bubble of {UI_SIGNS.name} has no bare paper where this script draws. {ANOTHER_VERSION}")
    left = BUBBLE_PAPER[0] + (paper.width - len(HI[0])) // 2
    top = BUBBLE_PAPER[1] + (paper.height - len(HI)) // 2
    for y, row in enumerate(HI):
        for x, letter in enumerate(row):
            if letter == "k":
                hi.putpixel((left + x, top + y), INK)

    pictures = {
        "hi": hi,
        "star": bare_star(cut_sign(sheet, ROUND_STAR)),
        "moon": cut_sign(sheet, ROUND_MOON),
        "small moon": small_moon(cut_sign(sheet, MOON_BUBBLE)),
    }
    row = Image.new("RGBA", (len(SIGNS) * SIGN_CELL, SIGN_CELL))
    for number, name in enumerate(SIGNS):
        picture = pictures[name]
        row.paste(picture, (number * SIGN_CELL + (SIGN_CELL - picture.width) // 2, SIGN_CELL - picture.height))
    return row


if __name__ == "__main__":
    # A name that this console cannot show must not stop the script.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    # The characters and the signs are read first, so that every stop comes
    # before the first file is written.
    sheets = [(name, character_sheet(name)) for name in CHARACTERS]
    characters = characters_sheet(sheets)
    seated = seated_sheet(sheets)
    actions = actions_sheet(sheets)
    signs = signs_sheet()
    print(f"{OUT_MAP.name}, {OUT_SHEET.name}, {OUT_ANIMATED.name} and {OUT_ANIMATED_LIST.name}: {pack_room()}")
    save_png(characters, OUT_CHARACTERS)
    print(f"{OUT_CHARACTERS.name}: {len(CHARACTERS)} characters, {len(STRIPS)} rows each")
    save_png(seated, OUT_SEATED)
    print(f"{OUT_SEATED.name}: {len(CHARACTERS)} characters, {len(SEATED_ROWS)} rows each")
    save_png(actions, OUT_ACTIONS)
    print(f"{OUT_ACTIONS.name}: {len(CHARACTERS)} characters, {len(ACTION_STRIPS)} rows each")
    save_png(signs, OUT_SIGNS)
    print(f"{OUT_SIGNS.name}: {len(SIGNS)} signs, {', '.join(SIGNS)}")
