"""Who is in which room, and the rules for joining, moving, sitting, status texts, actions, "do not disturb" and leaving.

Nothing here touches a WebSocket or waits for anything, so plain pytest can
test every rule without a network.
"""

import math
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

MAX_PLAYERS = 8
MAX_NAME_LENGTH = 20
MAX_STATUS_LENGTH = 40
# How many characters there are to choose from. A look is a number from 0 to
# LOOKS - 1, in the order of CHARACTERS in art/pack.py. The page counts the
# same (LOOKS in frontend/src/net/protocol.ts).
LOOKS = 20

# What a status text may not hold: the control characters, from U+0000 to
# U+001F and from U+007F to U+009F. A tab or a line break is one of them.
CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]+")

# The browser makes a room id from 16 random bytes: 32 lowercase hex characters.
ROOM_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")

# A seat is known by its name only: the server does not know the map. This is
# the form that art/pack.py asks of a seat's name in the map.
STATION_PATTERN = re.compile(r"^[a-z0-9-]{1,32}$")

# A page makes its token in the form of a room id, from 16 random bytes.
TOKEN_PATTERN = re.compile(r"^[0-9a-f]{32}$")

# The form of the ids that the server makes: see new_player_id(). A page aims
# an action only at an id that the server told it.
PLAYER_ID_PATTERN = re.compile(r"^p_[0-9a-f]{4}$")

# An action's kind, "wave" or "bonk", has the form of a seat's name. The
# server passes on any kind of this form: a page ignores a kind it does not
# know, so a new kind needs no change here. Only the bonk has rules of its
# own: it needs a person (GONE without one), and someone who sits cannot bonk
# (SEATED).
KIND_PATTERN = re.compile(r"^[a-z0-9-]{1,32}$")

# What sit() answers.
SAT = "sat"  # the player has the seat now
KEPT = "kept"  # the player already had this very seat
REFUSED = "refused"  # someone else has it, or the player sits somewhere else

# What act() answers: ACTED, or the reason that the player who acted is told.
ACTED = "acted"  # the action is passed on to everyone in the room
GONE = "gone"  # the target is not another player in this room, or a bonk has no target
SEATED = "seated"  # a bonk from a player who sits: someone who sits can wave, not bonk
QUIET = "quiet"  # the player has "do not disturb" on: it cannot bonk or wave either
BUSY = "busy"  # the target has "do not disturb" on


@dataclass
class Player:
    """One person in a room. Rooms.as_message() builds what browsers are sent."""

    id: str
    name: str
    x: float
    y: float
    # The name of the seat the player sits on, or None while it stands, and
    # what the server's clock said when it sat down.
    station: str | None = None
    sat_at: float = 0.0
    # What the player says it is doing, already cleaned. Empty when it says nothing.
    status: str = ""
    # The secret that the player's page sent with its join, or empty when it
    # sent none that the server can use. A later join with the same token
    # takes this player's place. Nobody is ever sent a token: as_message()
    # leaves it out.
    token: str = ""
    # Whether the player has "do not disturb" on: nobody can bonk or wave at
    # it, and it cannot bonk or wave either. Its join says, and set_dnd().
    dnd: bool = False
    # The character that the player chose, from 0 to LOOKS - 1, or None when
    # its join named none that the server can use: every page then draws the
    # character that follows from the name. Its join says, and nothing
    # changes it afterwards.
    look: int | None = None


class RoomFull(Exception):
    """The room already holds MAX_PLAYERS players."""


class BadInput(Exception):
    """A room id, a name, a position, a seat name, an action's kind or target, or a note's id (board.py) that breaks the rules."""


def new_player_id() -> str:
    """Make an id such as "p_3f9a": "p_" plus 4 random hex characters."""
    return "p_" + secrets.token_hex(2)


class Rooms:
    """Every room that has someone in it, as room id -> player id -> Player."""

    def __init__(
        self,
        make_id: Callable[[], str] = new_player_id,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._rooms: dict[str, dict[str, Player]] = {}
        # Replaceable, so that a test can make two players draw the same id...
        self._make_id = make_id
        # ...and can say what time it is. The clock counts seconds and never
        # runs backwards; a clock that shows the time of day can be set back.
        self._clock = clock

    def join(
        self,
        room_id: str,
        name: str,
        x: float,
        y: float,
        token: str | None = None,
        dnd: bool = False,
        look: int | None = None,
    ) -> tuple[Player, list[Player]]:
        """Add a player to a room. Returns the new player and those already there.

        The player keeps the token that the join brought, if the server can
        use it: see rejoin(). It has "do not disturb" on if the join says so,
        and the look that the join chose, if that is a character.
        """
        # The input is checked before the capacity: a bad name is BadInput even
        # when the room is full.
        name = _check_join(room_id, name, x, y)

        # A room nobody is in yet is simply an empty one. It is stored only
        # after the join has succeeded, so a refused join leaves nothing behind.
        room = self._rooms.get(room_id, {})
        if len(room) >= MAX_PLAYERS:
            raise RoomFull(room_id)

        others = list(room.values())
        token = _usable_token(token)
        # A token never belongs to two players of a room. main.py asks
        # rejoin() first, so this is only a precaution.
        if any(other.token == token for other in others):
            token = ""
        player = Player(self._free_id(room), name, x, y, token=token, dnd=dnd, look=_usable_look(look))
        room[player.id] = player
        self._rooms[room_id] = room
        return player, others

    def rejoin(
        self,
        room_id: str,
        token: str | None,
        name: str,
        x: float,
        y: float,
        dnd: bool = False,
        look: int | None = None,
    ) -> tuple[Player, list[Player], Player] | None:
        """Join in the place of the player that a token belongs to.

        A page sends the same token with every join. If a player in this
        room has that token, it is the player of an earlier join of the same
        page, and the server has not yet noticed that its connection is dead.
        The new player takes its place: it gets the seat, the time on that
        seat, the status text and the token.
        Name, position, "do not disturb" and the look come from the join, and
        the id is new: the page knows best whether it wants to be left alone,
        and which character it chose. Returns the new player, those already
        there, and the old player, which is out of the room now.

        Returns None when nobody in this room has the token. That is also so
        for a join without a token, and for a token that the server cannot
        use: no player holds such a one. The join is then an ordinary one:
        call join(). A room is never too full for this: one player goes and
        one comes.
        """
        name = _check_join(room_id, name, x, y)
        room = self._rooms.get(room_id, {})
        # A player without a token holds an empty text, and that is nobody's.
        old = next((player for player in room.values() if token and player.token == token), None)
        if old is None:
            return None

        # Made while the old player is still in the room, so that the new id
        # is not the old one.
        player = Player(
            self._free_id(room),
            name,
            x,
            y,
            station=old.station,
            sat_at=old.sat_at,
            status=old.status,
            token=old.token,
            dnd=dnd,
            look=_usable_look(look),
        )
        del room[old.id]
        others = list(room.values())
        room[player.id] = player
        return player, others, old

    def move(self, room_id: str, player_id: str, x: float, y: float) -> bool:
        """Remember where a player is now, so that a later joiner can be told.

        Returns False when nothing changed: a player who sits does not move.
        The browser sends the place where its character came to rest a moment
        after the last step, and that can be after it has sat down.
        """
        _check_position(x, y)
        # A move for someone who is not here is not an error: there is just
        # nobody to move.
        player = self._rooms.get(room_id, {}).get(player_id)
        if player is None or player.station is not None:
            return False
        player.x = x
        player.y = y
        return True

    def sit(self, room_id: str, player_id: str, station: str) -> str:
        """Ask for a seat. Returns SAT, KEPT or REFUSED.

        One seat holds one person, and a person who sits must stand up
        before it sits down somewhere else.
        """
        if not STATION_PATTERN.fullmatch(station):
            raise BadInput("station")
        room = self._rooms.get(room_id, {})
        player = room.get(player_id)
        if player is None:
            return REFUSED
        if player.station == station:
            return KEPT
        if player.station is not None or any(other.station == station for other in room.values()):
            return REFUSED
        player.station = station
        player.sat_at = self._clock()
        return SAT

    def stand(self, room_id: str, player_id: str, x: float, y: float) -> bool:
        """Stand a player up at (x, y). Returns False if it did not sit.

        The position is stored in both cases: standing up without a seat is a
        move.
        """
        _check_position(x, y)
        player = self._rooms.get(room_id, {}).get(player_id)
        if player is None:
            return False
        sat = player.station is not None
        player.station = None
        player.x = x
        player.y = y
        return sat

    def set_status(self, room_id: str, player_id: str, text: str) -> str | None:
        """Keep a player's status text. Returns the text as it is kept.

        Returns None when the player is not here: there is nobody to tell then.
        """
        player = self._rooms.get(room_id, {}).get(player_id)
        if player is None:
            return None
        player.status = clean_status(text)
        return player.status

    def act(self, room_id: str, player_id: str, kind: str, target: str | None) -> str:
        """A bonk or a wave, at another player or, with target None, at the whole room.

        Returns ACTED when it is passed on, and otherwise the reason, checked in
        this order: GONE, SEATED (a bonk from a player who sits), QUIET (the
        player has "do not disturb" on) or BUSY (the target has it on). There
        is no wait between two actions: every one that these checks let
        through is passed on, however soon it comes after the last one (the
        owner's rule of 2026-11-22; before, a player waited 5 seconds).
        Someone who stands can bonk someone who sits. A wave at the whole room
        is never BUSY: it is aimed at nobody. A bonk at the whole room is
        GONE: a bonk needs a person. The server checks no distance: it knows
        no seat points, and positions are the browser's.
        """
        if not KIND_PATTERN.fullmatch(kind):
            raise BadInput("kind")
        if target is not None and not PLAYER_ID_PATTERN.fullmatch(target):
            raise BadInput("target")
        room = self._rooms.get(room_id, {})
        player = room.get(player_id)
        if player is None or target == player_id or (target is not None and target not in room):
            return GONE
        # A page sends no bonk without a target. Such a bonk from a changed
        # page would go to the whole room, also to everyone who has "do not
        # disturb" on.
        if kind == "bonk" and target is None:
            return GONE
        if kind == "bonk" and player.station is not None:
            return SEATED
        if player.dnd:
            return QUIET
        if target is not None and room[target].dnd:
            return BUSY
        return ACTED

    def set_dnd(self, room_id: str, player_id: str, dnd: bool) -> bool | None:
        """Switch "do not disturb" on or off. Returns the value as it is kept.

        Returns None when the player is not here: there is nobody to tell then.
        """
        player = self._rooms.get(room_id, {}).get(player_id)
        if player is None:
            return None
        player.dnd = dnd
        return player.dnd

    def leave(self, room_id: str, player_id: str) -> None:
        """Remove a player, and forget the room once it is empty. Safe to call twice.

        The seat goes with the player: it is a field of the player.
        """
        room = self._rooms.get(room_id)
        if room is None:
            return
        room.pop(player_id, None)
        if not room:
            del self._rooms[room_id]

    def players(self, room_id: str) -> list[Player]:
        return list(self._rooms.get(room_id, {}).values())

    def room_count(self) -> int:
        return len(self._rooms)

    def room_ids(self) -> list[str]:
        """The rooms that have someone in them now. The board never forgets the notes of such a room (board.py)."""
        return list(self._rooms)

    def name_of(self, room_id: str, player_id: str) -> str | None:
        """A player's name as the room keeps it: a note carries it. None when the player is not here."""
        player = self._rooms.get(room_id, {}).get(player_id)
        return None if player is None else player.name

    def as_message(self, player: Player) -> dict:
        """A player exactly as browsers are sent it.

        "seated_for" is the whole seconds since the player sat down, counted
        now. Browsers and the server do not share a clock, so the moment
        itself would mean nothing to them.
        """
        seated = player.station is not None
        return {
            "id": player.id,
            "name": player.name,
            "x": player.x,
            "y": player.y,
            "station": player.station,
            "seated_for": int(self._clock() - player.sat_at) if seated else 0,
            "status": player.status,
            "dnd": player.dnd,
            "look": player.look,
        }

    def _free_id(self, room: dict[str, Player]) -> str:
        """Make an id that nobody in this room has; try again on a collision."""
        while True:
            player_id = self._make_id()
            if player_id not in room:
                return player_id


def clean_status(text: str) -> str:
    """A status text as the room keeps it.

    Every run of control characters becomes one space, the white space at
    both ends goes, and what is left is cut to MAX_STATUS_LENGTH characters.
    White space that the cut leaves at the end goes too, so the result can
    be shorter than that. White space is what str.strip() takes: more than
    the plain space, for example a no-break space.

    A text is cleaned and never refused: a refused message ends the page
    that sent it, and a pasted tab must not do that.
    """
    return clean_text(text, MAX_STATUS_LENGTH)


def clean_text(text: str, limit: int) -> str:
    """A typed text as the server keeps it, cut to a limit: clean_status() says how.

    The cleaning has this one home. A note on the board is cleaned here too,
    with a limit of its own (board.py).
    """
    return CONTROL_CHARACTERS.sub(" ", text).strip()[:limit].strip()


def _usable_token(token: str | None) -> str:
    """The token of a join if the server can use it, and an empty text otherwise.

    It cannot use a missing token (a page from before the token sends none)
    or one that has another form. Such a join is not refused: its player has
    no token, and nobody can take that player's place.
    """
    # fullmatch, because "$" on its own would also accept a trailing newline.
    if token is None or not TOKEN_PATTERN.fullmatch(token):
        return ""
    return token


def _usable_look(look: int | None) -> int | None:
    """The look of a join if it is a character, and None otherwise.

    It is none for a join without a look (a page from before the choice
    sends none, and so does a person who did not choose), and for a number
    that is no character. Such a join is not refused: a refused join ends
    the page, and a page that remembered the number would be refused again
    after every reload. Its player has no look, and every page draws the
    character that follows from the name.
    """
    if look is None or not 0 <= look < LOOKS:
        return None
    return look


def _check_join(room_id: str, name: str, x: float, y: float) -> str:
    """Check what a join brings. Returns the name without the spaces around it."""
    # fullmatch, because "$" on its own would also accept a trailing newline.
    if not ROOM_ID_PATTERN.fullmatch(room_id):
        raise BadInput("room id")
    name = name.strip()
    if not 1 <= len(name) <= MAX_NAME_LENGTH:
        raise BadInput("name")
    _check_position(x, y)
    return name


def _check_position(x: float, y: float) -> None:
    if not (math.isfinite(x) and math.isfinite(y)):
        raise BadInput("position")
