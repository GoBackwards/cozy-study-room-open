"""The messages that the browser and the server send each other.

frontend/src/net/protocol.ts describes the same messages, and the two files
must always match.

This file checks SHAPE only: a JSON object, a known type, fields of the right
JSON kind. How long a name may be, or that a position must be finite, are
rules, and rules live in rooms.py. That way every check has exactly one home.
"""

from typing import Annotated, Literal, Union, get_args

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

# What can go wrong, as the "code" of an error message...
BAD_MESSAGE = "bad_message"
ROOM_FULL = "room_full"

# ...and the code the server then closes the socket with. WebSocket leaves the
# codes 4000 to 4999 to applications.
CLOSE_CODES = {BAD_MESSAGE: 4000, ROOM_FULL: 4001}


# --- Browser to server -------------------------------------------------------


class BrowserMessage(BaseModel):
    # Strict: a number must arrive as a JSON number and a string as a JSON
    # string. Without it pydantic would quietly turn "12" into 12.0 and true
    # into 1.0. A JSON integer such as 320 is still accepted where a float is
    # expected.
    model_config = ConfigDict(strict=True)


class Join(BrowserMessage):
    type: Literal["join"]
    name: str
    x: float
    y: float
    # The page's secret: it makes one when it loads, and sends it with every
    # join. A page from before the token sends none.
    token: str | None = None
    # Whether the player has "do not disturb" on. In the join, so that it is
    # never off for a moment after a reconnect, a reload or a restart of the
    # server. A page from before it sends none.
    dnd: bool = False
    # Which of the characters the player chose: a whole number, which
    # rooms.py checks. None, or no field at all, when the name decides: the
    # person did not choose, or the page is from before the choice.
    look: int | None = None


class Move(BrowserMessage):
    type: Literal["move"]
    x: float
    y: float


class Ping(BrowserMessage):
    type: Literal["ping"]


class Sit(BrowserMessage):
    type: Literal["sit"]
    station: str


class Stand(BrowserMessage):
    type: Literal["stand"]
    x: float
    y: float


class SetStatus(BrowserMessage):
    type: Literal["set_status"]
    status: str


class Act(BrowserMessage):
    """A bonk or a wave. kind says which, target at whom: a player id, or None
    for a wave at the whole room. The field must be there, also when it is null."""

    type: Literal["act"]
    kind: str
    target: str | None


class SetDnd(BrowserMessage):
    """Switches "do not disturb" on or off: then nobody can bonk or wave at the player, and it cannot either."""

    type: Literal["set_dnd"]
    dnd: bool


class Leave(BrowserMessage):
    """The page is going away: closed, reloaded, or left for another page."""

    type: Literal["leave"]


class PostNote(BrowserMessage):
    """A note for the room's board. The server cleans the text as it cleans a status text."""

    type: Literal["post_note"]
    text: str


class EraseNote(BrowserMessage):
    """Takes a note off the room's board: any note, not only the sender's own. id is the note's id, as the server told it."""

    type: Literal["erase_note"]
    id: str


# Every message a browser may send. "type" tells pydantic which of the shapes
# the other fields must fit.
_BROWSER_MESSAGES = (Join, Move, Ping, Sit, Stand, SetStatus, Act, SetDnd, Leave, PostNote, EraseNote)
_browser_message = TypeAdapter(
    Annotated[Union[_BROWSER_MESSAGES], Field(discriminator="type")]
)

# The types a joined browser may send, as welcome lists them in "accepts":
# every one but join. A page sends a message that is newer than this list
# (act, set_dnd, post_note and erase_note so far) only when the server it talks to lists it, so a new page never
# ends with bad_message on an old server. Made from the shapes above, so a new
# message cannot be left out.
ACCEPTS = [
    get_args(message.model_fields["type"].annotation)[0]
    for message in _BROWSER_MESSAGES
    if message is not Join
]


def parse(text: str) -> BrowserMessage | None:
    """Read one text frame. Returns None for anything that is not a valid message."""
    try:
        return _browser_message.validate_json(text)
    except ValidationError:
        return None


# --- Server to browser -------------------------------------------------------
#
# Plain dicts, ready to be sent as JSON. A player is a dict in the wire shape,
# built by Rooms.as_message():
# {"id": "p_3f9a", "name": "Mika", "x": 320, "y": 280, "station": null, "seated_for": 0, "status": "", "dnd": false, "look": null}


def welcome(me: dict, players: list[dict], notes: list[dict]) -> dict:
    """The reply to join. "players" holds the others, never the new player.

    "me" is the new player as it is sent. What the server has for it comes as
    fields of the welcome. After an ordinary join that is nothing. After a
    join that took an old player's place, the server can have a seat for it,
    the time on that seat and a status text. "dnd" is what the join said.
    "look" is the character that the join chose, or None: the page then
    draws the character that follows from the name, as everyone else does.

    "accepts" lists the messages that this server takes from now on. A
    server from before the wait was taken out (docs/DEVELOPMENT.md, section
    8, 2026-11-22) also sent "act_wait", the seconds that a player waited
    after a bonk or a wave. A page takes a welcome without it as no wait.

    "notes" is the room's board at this moment: every note on it, oldest
    first. Each later change comes as note_posted or note_erased.
    """
    return {
        "type": "welcome",
        "you": me["id"],
        "players": players,
        "station": me["station"],
        "seated_for": me["seated_for"],
        "status": me["status"],
        "dnd": me["dnd"],
        "look": me["look"],
        "accepts": ACCEPTS,
        "notes": notes,
    }


def player_joined(player: dict) -> dict:
    return {"type": "player_joined", "player": player}


def player_moved(player_id: str, x: float, y: float) -> dict:
    return {"type": "player_moved", "id": player_id, "x": x, "y": y}


def player_left(player_id: str) -> dict:
    return {"type": "player_left", "id": player_id}


def player_sat(player_id: str, station: str) -> dict:
    return {"type": "player_sat", "id": player_id, "station": station}


def sit_refused(station: str) -> dict:
    """To the player who asked, and to nobody else: it did not get that seat."""
    return {"type": "sit_refused", "station": station}


def player_stood(player_id: str, x: float, y: float) -> dict:
    return {"type": "player_stood", "id": player_id, "x": x, "y": y}


def player_status(player_id: str, status: str) -> dict:
    """To everyone in the room, also to the player who set it: the text as the room keeps it."""
    return {"type": "player_status", "id": player_id, "status": status}


def player_dnd(player_id: str, dnd: bool) -> dict:
    """To everyone in the room, also to the player who switched it: "do not disturb" is on or off."""
    return {"type": "player_dnd", "id": player_id, "dnd": dnd}


def player_acted(player_id: str, kind: str, target: str | None) -> dict:
    """To everyone in the room, also to the player who acted: for it this is the answer."""
    return {"type": "player_acted", "id": player_id, "kind": kind, "target": target}


def act_refused(kind: str, target: str | None, reason: str) -> dict:
    """To the player who acted, and to nobody else: the action was not passed on, and why."""
    return {"type": "act_refused", "kind": kind, "target": target, "reason": reason}


# A note is a dict in the wire shape too, built by Board.as_message():
# {"id": "n_3f9a2c1b", "name": "Mika", "text": "exam on Friday at nine", "age": 86400}


def note_posted(player_id: str, note: dict) -> dict:
    """To everyone in the room, also to the player who wrote the note: for it this is the answer."""
    return {"type": "note_posted", "by": player_id, "note": note}


def note_refused(reason: str) -> dict:
    """To the player who wrote, and to nobody else: the note did not go on the board, and why."""
    return {"type": "note_refused", "reason": reason}


def note_erased(player_id: str, note_id: str) -> dict:
    """To everyone in the room, also to the player who erased the note: for it this is the answer."""
    return {"type": "note_erased", "by": player_id, "id": note_id}


def erase_refused(note_id: str, reason: str) -> dict:
    """To the player who asked, and to nobody else: nothing was erased, and why."""
    return {"type": "erase_refused", "id": note_id, "reason": reason}


def pong() -> dict:
    return {"type": "pong"}


def error(code: str) -> dict:
    return {"type": "error", "code": code}
