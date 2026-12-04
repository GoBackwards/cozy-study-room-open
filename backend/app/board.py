"""The board of a room: the notes that people leave on it, and the rules for them.

Nothing here touches a WebSocket, and nothing here touches the disk: the notes
go to a store (store.py), so plain pytest can test every rule with the store
that keeps them in memory.

A board belongs to a room's id and outlives the room: Rooms forgets a room
when its last player leaves, and the board stays in the store.
"""

import logging
import re
import secrets
import time
from collections.abc import Callable, Iterable

from app.rooms import BadInput, clean_text
from app.store import MemoryStore, Note, SqliteStore, StoreError

# uvicorn's own logger: the server shows its lines, also the ones at "info".
# A logger of our own would need a handler first.
log = logging.getLogger("uvicorn.error")

MAX_NOTES = 20  # on one board
MAX_NOTE_LENGTH = 80  # characters of a note, after cleaning
# Boards in the whole store: the rooms with at least one note. Anyone can make
# a room, so without this number the store could grow without an end.
MAX_BOARDS = 2000

DAY = 24 * 60 * 60
# A board is kept at least this long after its last visit, and is removed
# when the visit that the store has is a day older than that (see visit()).
# Its last visit is the last time someone joined its room or wrote on it.
# Where the notes live in memory they are gone sooner: when the server
# stops (store.py).
KEEP_SECONDS = 90 * DAY

# Seconds between two lines in the log about one kind of trouble: see
# Board._trouble().
TROUBLE_LINE_EVERY = 60

# The form of the ids that the server makes: see new_note_id(). A page erases
# only a note whose id the server told it.
NOTE_ID_PATTERN = re.compile(r"^n_[0-9a-f]{8}$")

# What post() answers when the note did not go on the board: the reason that
# the writer is told.
EMPTY = "empty"  # nothing is left of the text once it is cleaned
FULL = "full"  # the board holds MAX_NOTES notes: someone erases one first
UNSAVED = "unsaved"  # the store did not take it: it holds MAX_BOARDS boards, or it is in trouble

# What erase() answers: ERASED, or the reason that the player who asked is
# told, which is GONE or UNSAVED.
ERASED = "erased"  # the note is off the board
GONE = "gone"  # the board has no such note: someone else erased it a moment before


def new_note_id() -> str:
    """Make an id such as "n_3f9a2c1b": "n_" plus 8 random hex characters."""
    return "n_" + secrets.token_hex(4)


class Board:
    """The boards of all rooms.

    Every call is one step that waits for nobody, and none of them raises
    for trouble with the store: a note is refused then, or a board is read
    as empty, and the room goes on.
    """

    def __init__(
        self,
        store: MemoryStore | SqliteStore | None = None,
        now: Callable[[], float] = time.time,
        make_id: Callable[[], str] = new_note_id,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        # Without a store the notes live in memory. main.py hands in the one
        # that store.open_store() gives: a file, where the server has one.
        self.store = store if store is not None else MemoryStore()
        # The time of day, not the clock of Rooms: a note is read days later,
        # also by a server that started after it was written. The time of day
        # can be set back, so nothing here counts on it going forward. And
        # replaceable, so that a test can say what time it is...
        self._now = now
        # ...and can make two notes draw the same id.
        self._make_id = make_id
        self._swept_at: int | None = None  # when old boards were last removed
        # The lines about trouble count their minute with a clock that never
        # jumps, like the one of Rooms: the time of day can be set, and set
        # back it would keep the log silent for as long.
        self._clock = clock
        self._said_at: dict[str, float] = {}  # a kind of trouble -> when its last line was written
        self._left_out: dict[str, int] = {}  # a kind of trouble -> how often it came since, without a line

    def notes(self, room_id: str) -> list[dict]:
        """A room's board as browsers are sent it, oldest note first.

        Empty when the store cannot be read: whoever joins then still gets
        into the room.
        """
        now = int(self._now())
        try:
            return [self.as_message(note, now) for note in self.store.notes(room_id)]
        except StoreError as error:
            self._trouble("a board could not be read, so it is sent empty (%s)", error)
            return []

    def post(self, room_id: str, name: str, text: str) -> dict | str:
        """Put a note on a room's board.

        Returns the note as browsers are sent it, or the reason why it did
        not go on the board, checked in this order: EMPTY, FULL, UNSAVED.

        name is the writer's name in the room, which Rooms has checked. The
        text is cleaned like a status text and never refused for what it
        holds or for its length. The store has the note before this returns:
        nobody is told about a note that was not saved.
        """
        text = clean_text(text, MAX_NOTE_LENGTH)
        if not text:
            return EMPTY
        now = int(self._now())
        try:
            notes = self.store.notes(room_id)
            if len(notes) >= MAX_NOTES:
                return FULL
            # A room's first note starts a board. A board that is there
            # still takes notes when the store holds as many as it may.
            if not notes and self.store.count() >= MAX_BOARDS:
                self._trouble("the store holds %d boards, so a room's first note was refused", MAX_BOARDS)
                return UNSAVED
            note = Note(self._free_id(notes), name, text, now)
            self.store.add(room_id, note, now)
        except StoreError as error:
            self._trouble("a note was not saved (%s)", error)
            return UNSAVED
        return self.as_message(note, now)

    def erase(self, room_id: str, note_id: str) -> str:
        """Take a note off a room's board. Returns ERASED, GONE or UNSAVED.

        Anyone in the room may erase any note, so this asks for no name and
        no token: there are no accounts, and a page's token does not outlive
        a reload.
        """
        # fullmatch, because "$" on its own would also accept a trailing newline.
        if not NOTE_ID_PATTERN.fullmatch(note_id):
            raise BadInput("note id")
        try:
            return ERASED if self.store.remove(room_id, note_id) else GONE
        except StoreError as error:
            self._trouble("a note was not erased (%s)", error)
            return UNSAVED

    def visit(self, room_id: str, live: Iterable[str]) -> None:
        """Someone joined a room: keep the time of that visit, and remove the boards that nobody visits any more.

        live holds the ids of the rooms that have someone in them now: their
        boards stay, however long ago the last join was.

        A visit is written at most once a day for a board, and a room without
        notes has no board to write to. Old boards are removed at most once a
        day, on the way: there is no timer and no task.
        """
        now = int(self._now())
        try:
            seen = self.store.seen(room_id)
            # abs(): a time that lies ahead, left by a clock that was wrong,
            # is put right too.
            if seen is not None and abs(now - seen) >= DAY:
                self.store.touch(room_id, now)
            if self._swept_at is None or abs(now - self._swept_at) >= DAY:
                # Set first: a store in trouble is asked again in a day, not
                # at every join.
                self._swept_at = now
                # A day later than KEEP_SECONDS: the last visit can be up
                # to a day newer than the one that the store has.
                gone = self.store.sweep(now - KEEP_SECONDS - DAY, set(live))
                if gone:
                    log.info("board: %d boards were removed: nobody visited them for %d days", gone, KEEP_SECONDS // DAY)
        except StoreError as error:
            self._trouble("a visit was not kept (%s)", error)

    def as_message(self, note: Note, now: int) -> dict:
        """A note exactly as browsers are sent it. now is the time of day, in whole seconds.

        "age" is the whole seconds since the note was written, like
        "seated_for" of a player: browsers and the server do not share a
        clock. It is never negative, also when the server's clock was set
        back.
        """
        return {
            "id": note.id,
            "name": note.name,
            "text": note.text,
            "age": max(0, now - note.written_at),
        }

    def _trouble(self, line: str, *values: object) -> None:
        """Write a line about trouble to the log: at once the first time, and then at most once a minute for its kind.

        A store in trouble fails at every message, and a full one refuses
        every new room's first note. A script sends messages as fast as it
        likes, and with a line for each the log would hold nothing else.
        What gets no line is counted, and the kind's next line says how many.

        line is the kind: the words of the line, with "%s" or "%d" where the
        values go. It holds no note, no name and no room's id.
        """
        now = self._clock()
        said_at = self._said_at.get(line)
        if said_at is not None and now - said_at < TROUBLE_LINE_EVERY:
            self._left_out[line] = self._left_out.get(line, 0) + 1
            return
        self._said_at[line] = now
        left_out = self._left_out.pop(line, 0)
        if left_out:
            log.warning("board: " + line + " (and %d more since the last such line)", *values, left_out)
        else:
            log.warning("board: " + line, *values)

    def _free_id(self, notes: list[Note]) -> str:
        """Make an id that no note on this board has; try again on a collision."""
        taken = {note.id for note in notes}
        while True:
            note_id = self._make_id()
            if note_id not in taken:
                return note_id
