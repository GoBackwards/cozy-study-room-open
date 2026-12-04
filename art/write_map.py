# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow"]
# ///
"""Writes the room's map for Tiled from the description of the room.

Run it from the repository root, and then pack the room:

    uv run art/write_map.py
    uv run art/pack.py

art/study_room.py describes the room piece by piece. This script writes
art/study_room.tmj from it: the three groups of tile layers, the solid
rectangles, the place for newcomers, the seats, the animated objects and the
floor from which the whiteboard is read. A still piece that an animated
object of the room replaces is left out. It needs the art pack in
art/source/moderninteriors-win/, because a tile's number in the map depends
on the size of its sheet. It stops at a sheet that does not have the size
that the description was written for.

The map is written in the layout that Tiled's own writer uses, so that a save
in Tiled changes little. The script will not write over a map that was
changed after it wrote it, for example in Tiled: see MARK below.
"""

import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import NoReturn

from PIL import Image

ART = Path(__file__).resolve().parent
DESCRIPTION = ART / "study_room.py"
OUT_MAP = ART / "study_room.tmj"
# Where the pack lies, as seen from the map file.
PACK = "source/moderninteriors-win/"

GET_THE_FULL_PACK = (
    "Unpack the full version of the Modern Interiors pack (https://limezu.itch.io/moderninteriors) into "
    "art/source/moderninteriors-win/."
)

# Tiled keeps "this tile is flipped left to right" in the highest bit of a tile number.
FLIPPED_HORIZONTALLY = 0x80000000

# The script signs the map: a custom property of this name holds a checksum of
# the map's text. A map whose text no longer fits its checksum was changed
# after the script wrote it. Writing over it would throw that change away, so
# the script stops, unless it is told to go on.
MARK = "write_map.py"
OVERWRITE = "--overwrite"
SIGNATURE = re.compile(r'("name":"write_map\.py",\s*"type":"string",\s*"value":")([0-9a-f]{64})(")')
NOT_SIGNED = "0" * 64


def fail(message: str) -> NoReturn:
    sys.exit(f"write_map.py: {message}")


def load_description():
    """The description, loaded by its path: this also works when Python does not look into this folder."""
    if not DESCRIPTION.is_file():
        fail(f"{DESCRIPTION} is missing.")
    # No __pycache__ folder beside the description.
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("study_room", DESCRIPTION)
    room = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(room)
    return room


def layer_names(room) -> dict[str, list[str]]:
    """How the layers of each group are named in Tiled, lowest first."""
    return {
        room.GROUND: ["floor and walls", "rugs and mats"],
        room.BELOW: ["furniture", "on the furniture"],
        room.ABOVE: ["over people"],
    }


def kept_tiles(room) -> list[tuple]:
    """The tiles that go into the map: all but those of a piece that an animated object of the room replaces."""
    return [entry for entry in room.tiles if entry[7] not in room.replaced]


def tile_sets(room) -> tuple[list[dict], dict[str, tuple[int, int, int]], dict[str, Image.Image]]:
    """One tile set for every sheet that the room uses, in the description's order.

    Returns the tile sets as Tiled stores them, for every sheet its first tile
    number with its columns and rows, and the sheets' pictures.
    """
    used = {entry[3] for entry in kept_tiles(room)}
    unknown = sorted(used - set(room.SHEETS))
    if unknown:
        fail(f"the description uses a sheet that SHEETS does not name: {', '.join(unknown)}.")
    no_size = sorted(used - set(room.SHEET_SIZES))
    if no_size:
        fail(f"the description uses a sheet whose size SHEET_SIZES does not give: {', '.join(no_size)}.")

    tilesets, places, pictures = [], {}, {}
    first = 1
    for name, inside_pack in room.SHEETS.items():
        if name not in used:
            continue
        path = ART / PACK / inside_pack
        if not path.is_file():
            fail(f"{path} is missing. {GET_THE_FULL_PACK}")
        picture = Image.open(path).convert("RGBA")
        written_for = tuple(room.SHEET_SIZES[name])
        if picture.size != written_for:
            # A place on the sheet can hold another picture then. pack.py would not
            # notice: the map would get the size that the sheet has now.
            fail(
                f"{path.name} is {picture.width} x {picture.height} pixels, but {DESCRIPTION.name} was written "
                f"for a sheet of {written_for[0]} x {written_for[1]}. This is another version of the pack. Get "
                "the version that docs/DEVELOPMENT.md names, or check every tile that the description takes "
                "from this sheet and write the new size into SHEET_SIZES."
            )
        if picture.width % room.T or picture.height % room.T:
            fail(f"{path.name} is {picture.width} x {picture.height} pixels, which is not whole tiles.")
        columns, rows = picture.width // room.T, picture.height // room.T
        places[name] = (first, columns, rows)
        pictures[name] = picture
        tilesets.append(
            {
                "columns": columns,
                "firstgid": first,
                "image": PACK + inside_pack,
                "imageheight": picture.height,
                "imagewidth": picture.width,
                "margin": 0,
                "name": name,
                "spacing": 0,
                "tilecount": columns * rows,
                "tileheight": room.T,
                "tilewidth": room.T,
            }
        )
        first += columns * rows
    return tilesets, places, pictures


def tile_layers(room, places: dict, pictures: dict) -> dict[str, list[list[int]]]:
    """For every group its layers, lowest first, each a list of tile numbers.

    A tile goes into the lowest layer of its group that lies above every tile
    already in its cell. So the order of the description is the drawing order.
    """
    cells = room.COLUMNS * room.ROWS
    stacks: dict[str, list[list[int]]] = {group: [] for group in layer_names(room)}
    for group, column, row, name, sheet_column, sheet_row, flipped, _ in kept_tiles(room):
        if group not in stacks:
            fail(f"the description puts a tile into the group {group}, which the map does not have.")
        if not (0 <= column < room.COLUMNS and 0 <= row < room.ROWS):
            fail(f"a tile of the sheet {name} lies outside the map, at column {column}, row {row}.")
        first, columns, rows = places[name]
        if not (0 <= sheet_column < columns and 0 <= sheet_row < rows):
            fail(f"the sheet {name} has no tile at column {sheet_column}, row {sheet_row}.")
        left, top = sheet_column * room.T, sheet_row * room.T
        if pictures[name].crop((left, top, left + room.T, top + room.T)).getchannel("A").getbbox() is None:
            # The game would draw nothing there, without a word.
            fail(
                f"the tile at column {sheet_column}, row {sheet_row} of the sheet {name} is empty. "
                f"The description puts it at column {column}, row {row} of the room."
            )
        number = first + sheet_row * columns + sheet_column
        if flipped:
            number |= FLIPPED_HORIZONTALLY
        cell = row * room.COLUMNS + column
        layers = stacks[group]
        level = max((index + 1 for index, layer in enumerate(layers) if layer[cell]), default=0)
        if level == len(layers):
            layers.append([0] * cells)
        layers[level][cell] = number
    return stacks


def build(room) -> dict:
    """The whole map, as Tiled stores it."""
    tilesets, places, pictures = tile_sets(room)
    stacks = tile_layers(room, places, pictures)

    layer_ids = iter(range(1, 1000))
    groups = []
    for group, names in layer_names(room).items():
        if not stacks[group]:
            fail(f"the description puts no tile into the group {group}.")
        inner = []
        for index, data in enumerate(stacks[group]):
            inner.append(
                {
                    "data": data,
                    "height": room.ROWS,
                    "id": next(layer_ids),
                    # More layers than names: the last name goes on with a number.
                    "name": names[index] if index < len(names) else f"{names[-1]} {index - len(names) + 2}",
                    "opacity": 1,
                    "type": "tilelayer",
                    "visible": True,
                    "width": room.COLUMNS,
                    "x": 0,
                    "y": 0,
                }
            )
        groups.append({"layers": inner, "name": group, "opacity": 1, "type": "group", "visible": True, "x": 0, "y": 0})
    for group in groups:
        group["id"] = next(layer_ids)

    object_ids = iter(range(1, 10000))

    def rectangle(name, x, y, width, height):
        return {
            "height": height,
            "id": next(object_ids),
            "name": name,
            "rotation": 0,
            "type": "",
            "visible": True,
            "width": width,
            "x": x,
            "y": y,
        }

    def point(name, x, y, **properties):
        """A point with custom properties, all strings. Tiled writes them sorted by name."""
        return {
            "height": 0,
            "id": next(object_ids),
            "name": name,
            "point": True,
            "properties": [
                {"name": key, "type": "string", "value": properties[key]} for key in sorted(properties)
            ],
            "rotation": 0,
            "type": "",
            "visible": True,
            "width": 0,
            "x": x,
            "y": y,
        }

    def seat(name, kind, pose, x, y):
        return point(name, x, y, kind=kind, pose=pose)

    def animated(name, x, y, plays, drawn):
        return point(name, x, y, plays=plays, drawn=drawn)

    def object_layer(name, objects):
        return {
            "draworder": "topdown",
            "id": next(layer_ids),
            "name": name,
            "objects": objects,
            "opacity": 1,
            "type": "objectgroup",
            "visible": True,
            "x": 0,
            "y": 0,
        }

    layers = groups + [
        object_layer("Collision", [rectangle(*solid) for solid in room.solids]),
        object_layer("Spawn", [rectangle("spawn", *room.spawn)]),
        object_layer("Stations", [seat(*entry) for entry in room.seats]),
        object_layer("Animated", [animated(*entry) for entry in room.animated]),
        object_layer("Board", [rectangle(*room.board)]),
    ]
    return {
        "compressionlevel": -1,
        "height": room.ROWS,
        "infinite": False,
        "layers": layers,
        "nextlayerid": next(layer_ids),
        "nextobjectid": next(object_ids),
        "orientation": "orthogonal",
        "properties": [{"name": MARK, "type": "string", "value": NOT_SIGNED}],
        "renderorder": "right-down",
        "tiledversion": "1.11.2",
        "tileheight": room.T,
        "tilesets": tilesets,
        "tilewidth": room.T,
        "type": "map",
        "version": "1.10",
        "width": room.COLUMNS,
    }


# --- The text, laid out as Tiled lays it out ---------------------------------
def scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("/", "\\/")
    return str(value)


def text_of(value, depth: int, key_indent: int, row_length: int) -> str:
    """depth: how deep the value lies in objects. key_indent: the indent of the key that holds it."""
    if isinstance(value, dict):
        indent = " " * (8 * depth)
        inner = ",\n".join(
            f"{indent} {scalar(key)}:{text_of(value[key], depth, len(indent) + 1, row_length)}" for key in sorted(value)
        )
        return "{\n" + inner + "\n" + indent + "}" if depth else "{" + inner + "\n}"
    if isinstance(value, list):
        if value and isinstance(value[0], dict):
            indent = " " * (8 * (depth + 1))
            text = "[\n"
            for index, item in enumerate(value):
                if index:
                    # Tiled breaks every list after as many entries as the map is wide.
                    text += (",\n" + " " * (key_indent + 3) + "\n") if index % row_length == 0 else ", \n"
                text += indent + text_of(item, depth + 1, 0, row_length)
            return text + "]"
        if not value:
            return "[]"
        # Tile numbers: one row of the room per line.
        rows = [", ".join(str(n) for n in value[start : start + row_length]) for start in range(0, len(value), row_length)]
        return "[" + (",\n" + " " * (key_indent + 3)).join(rows) + "]"
    return scalar(value)


# --- The signature ------------------------------------------------------------
def checksum(text: str) -> str:
    """The checksum of a map's text, taken with the place of the checksum itself blanked."""
    blanked = SIGNATURE.sub(lambda found: found.group(1) + NOT_SIGNED + found.group(3), text)
    return hashlib.sha256(blanked.encode("utf-8")).hexdigest()


def signed(text: str) -> str:
    return SIGNATURE.sub(lambda found: found.group(1) + checksum(text) + found.group(3), text)


def changed_by_hand(text: str) -> bool:
    """True for a map that this script did not write, or that was changed after it wrote it."""
    found = SIGNATURE.search(text)
    return found is None or found.group(2) != checksum(text)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    unknown = [word for word in sys.argv[1:] if word != OVERWRITE]
    if unknown:
        fail(f"unknown word on the command line: {' '.join(unknown)}. The only one is {OVERWRITE}.")

    room = load_description()
    text = signed(text_of(build(room), 0, 0, room.COLUMNS))

    if OUT_MAP.is_file():
        old = OUT_MAP.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")
        if old == text:
            print(f"{OUT_MAP.name} is already what the description says. Nothing was written.")
            sys.exit(0)
        if changed_by_hand(old) and OVERWRITE not in sys.argv:
            fail(
                f"{OUT_MAP} was not written by this script, or it was changed after this script wrote it, "
                "for example in Tiled. Writing it anew would throw that change away. Bring the change into "
                f"{DESCRIPTION.name} first, or look at it with git diff. Then run this script with {OVERWRITE}."
            )

    OUT_MAP.write_text(text, encoding="utf-8", newline="\n")
    layers = sum(1 for layer in json.loads(text)["layers"] if layer["type"] == "group" for _ in layer["layers"])
    print(
        f"{OUT_MAP.name}: {room.COLUMNS} x {room.ROWS} tiles, {len(kept_tiles(room))} tiles in {layers} tile layers, "
        f"{len(room.solids)} solid rectangles, {len(room.seats)} seats, {len(room.animated)} animated objects"
    )
