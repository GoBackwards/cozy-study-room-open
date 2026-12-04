"""Where the notes of the boards are kept: in this process's memory, or in one SQLite file.

This is the only file that touches the disk. board.py holds the rules and
calls a store. A store keeps what it is given and checks nothing.

At its end, the small file beside the board's that keeps the server's counts
(stats.py): CountsFile and open_counts(). It is a file of its own, so that
nothing about the board's file changes.

Every call is one short step that waits for nobody: the server is one
process, and it saves a note while it handles the message that brought it
(main.py), before it tells the room. A write to the file is a plain call
inside that step: a quarter of a millisecond or less on a quick disk
(docs/DEVELOPMENT.md, section 8, 2026-12-01).
"""

import json
import logging
import os
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

# uvicorn's own logger: the server shows its lines, also the ones at "info".
# A logger of our own would need a handler first.
log = logging.getLogger("uvicorn.error")

# The tables as this code knows them. The file keeps this number as its
# PRAGMA user_version. A file with a higher one was written by a newer
# server, and this one leaves it alone.
VERSION = 1

# The comments are kept in the file: the sqlite3 shell shows them with .schema.
SCHEMA = """
CREATE TABLE IF NOT EXISTS boards (
    room_id TEXT PRIMARY KEY,    -- a room that has at least one note
    seen_at INTEGER NOT NULL     -- its last visit, in seconds since 1970 (UTC)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS notes (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,    -- the order on the board
    room_id    TEXT NOT NULL,
    note_id    TEXT NOT NULL,       -- "n_" and 8 hex characters
    name       TEXT NOT NULL,       -- the writer's name when it was written
    text       TEXT NOT NULL,       -- already cleaned
    written_at INTEGER NOT NULL,    -- in seconds since 1970 (UTC)
    UNIQUE (room_id, note_id)
);
"""

# SQLite itself lets the file grow to this many pages of 4096 bytes, 64 MB,
# and then refuses a write with the error of a full disk, whatever the rules
# in board.py let through. With every board full of the longest notes the
# file is 23 MB.
MAX_PAGES = 16384

# Seconds that a write waits while someone else holds the file's write lock:
# the owner with the sqlite3 shell, for example. Python's own default is 5,
# and the server would wait that long with every room.
LOCK_WAIT = 0.2

# A write that takes more seconds than this gets a line in the log: every
# room waited that long. On a quick disk the slowest writes take about 30
# milliseconds, when SQLite folds its log into the file.
SLOW_WRITE = 0.05

# Seconds for which open_store() tries again while someone else holds the
# file's lock. That is at the start, before the server listens: nobody waits.
START_WAIT = 5.0


@dataclass(frozen=True)
class Note:
    """One note on a board. Board.as_message() builds what browsers are sent."""

    id: str
    # The writer's name in the room when the note was written. A text and
    # nothing more: there are no accounts, and nothing else about the writer
    # is kept, least of all a token.
    name: str
    text: str  # already cleaned
    written_at: int  # the time of day, in whole seconds since 1970 (UTC)


class StoreError(Exception):
    """The store could not do it. board.py answers for it, so that the room goes on."""


class MemoryStore:
    """The boards in this process's memory: for the tests, and whenever there is no file.

    They outlive their rooms, and they are gone when the process ends.
    """

    kind = "memory"  # what /health says

    def __init__(self) -> None:
        self._notes: dict[str, list[Note]] = {}  # room id -> its notes, oldest first
        self._seen: dict[str, int] = {}  # room id -> when its board was last visited

    def notes(self, room_id: str) -> list[Note]:
        """A room's notes, oldest first: an empty list for a room without a board."""
        return list(self._notes.get(room_id, []))

    def seen(self, room_id: str) -> int | None:
        """When a room's board was last visited, or None for a room without a board."""
        return self._seen.get(room_id)

    def add(self, room_id: str, note: Note, now: int) -> None:
        """Put a note at the end of a room's board. That is a visit too."""
        self._notes.setdefault(room_id, []).append(note)
        self._seen[room_id] = now

    def remove(self, room_id: str, note_id: str) -> bool:
        """Take a note off a room's board. Returns False when the board has no such note."""
        notes = self._notes.get(room_id, [])
        kept = [note for note in notes if note.id != note_id]
        if len(kept) == len(notes):
            return False
        if kept:
            self._notes[room_id] = kept
        else:
            # A board without notes is no board: it takes no place in the store.
            del self._notes[room_id]
            del self._seen[room_id]
        return True

    def touch(self, room_id: str, now: int) -> None:
        """Keep the time of a visit to a room's board. Does nothing for a room without one."""
        if room_id in self._seen:
            self._seen[room_id] = now

    def count(self) -> int:
        """How many boards the store holds: the rooms with at least one note."""
        return len(self._notes)

    def sweep(self, before: int, keep: set[str]) -> int:
        """Remove every board that was last visited before a moment, but none of the rooms to keep.

        Returns how many boards went.
        """
        old = [room_id for room_id, seen in self._seen.items() if seen < before and room_id not in keep]
        for room_id in old:
            del self._notes[room_id]
            del self._seen[room_id]
        return len(old)

    def close(self) -> None:
        """Nothing to close here."""


class Damaged(sqlite3.DatabaseError):
    """SQLite's own check of the file found damage."""


class SqliteStore:
    """The boards in one SQLite file: the calls of MemoryStore, and each raises StoreError when the file lets it down."""

    kind = "file"  # what /health says

    def __init__(self, path: Path) -> None:
        """Open the file, or make it, and get it ready.

        Raises what sqlite3 raises, Damaged for a file that fails SQLite's
        check, and StoreError for a file that is not this server's to change.
        open_store() has an answer to each.
        """
        # check_same_thread: the app uses the connection from one thread at a
        # time, but not always from the thread that opened it. Starlette's
        # test client runs the app in a thread of its own.
        self._db = sqlite3.connect(path, timeout=LOCK_WAIT, check_same_thread=False)
        try:
            self._prepare()
            boards = self._db.execute("SELECT COUNT(*) FROM boards").fetchone()[0]
        except BaseException:
            # A file that this server does not take stays exactly as it was
            # found. An ordinary close would fold the log that lies beside it
            # into it and remove the log: after a kill that log holds the
            # newest notes, and a person may want both as they were. (An
            # SQLite from before 2017 does not know the setting, and Python
            # then has no name for it: such a file is closed the ordinary way.)
            with suppress(sqlite3.Error, AttributeError):
                self._db.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
            self.close()
            raise
        log.info("board: notes are kept in %s (boards in it: %d)", path, boards)

    def _prepare(self) -> None:
        db = self._db
        # First, and before anything that writes: whose file is this? Even
        # the switch to WAL below changes a byte in the file's head.
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > VERSION:
            raise StoreError(f"a newer server wrote it: its tables have version {version}, and this server knows {VERSION}")
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        # The names that begin with "sqlite_" are SQLite's own, and nobody
        # else can make one: sqlite_sequence counts for the notes, and
        # sqlite_stat1 is there once someone ran ANALYZE or PRAGMA optimize.
        strangers = {name for name in tables if not name.startswith("sqlite_")} - {"boards", "notes"}
        if strangers:
            raise StoreError(f"it holds tables that are not the board's: {', '.join(sorted(strangers))}")
        # WAL: a commit goes into a log beside the file and, with
        # synchronous=NORMAL, does not wait for the disk. A note that was
        # saved survives a kill of the process; the last ones can be lost
        # when the computer itself goes down. The answer is the mode that is
        # in force now: a file system without shared memory cannot do WAL.
        mode = db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if mode != "wal":
            log.warning("board: the file keeps its journal in the mode %r, not WAL: a note will take longer to save", mode)
        # The file remembers WAL. These two belong to the connection, and
        # are SQLite's own defaults again after every open.
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute(f"PRAGMA max_page_count={MAX_PAGES}")
        # Ordinary statements can read and write around damage that this finds.
        found = [str(line) for (line,) in db.execute("PRAGMA quick_check")]
        if found != ["ok"]:
            raise Damaged("SQLite's check found: " + " / ".join(found).replace("\n", " / ")[:200])
        # Where the tables are there already, this only reads. And the
        # version is written only where it differs: written again unchanged,
        # it would need the file's write lock at every start, which the
        # owner's sqlite3 shell may be holding.
        db.executescript(SCHEMA)
        if version != VERSION:
            db.execute(f"PRAGMA user_version={VERSION}")

    def notes(self, room_id: str) -> list[Note]:
        # The casts: a row comes out in the right kinds also after someone
        # changed it by hand, so that it can always be sent.
        rows = self._read(
            "SELECT CAST(note_id AS TEXT), CAST(name AS TEXT), CAST(text AS TEXT), CAST(written_at AS INTEGER) "
            "FROM notes WHERE room_id = ? ORDER BY seq",
            (room_id,),
        )
        return [Note(*row) for row in rows]

    def seen(self, room_id: str) -> int | None:
        rows = self._read("SELECT CAST(seen_at AS INTEGER) FROM boards WHERE room_id = ?", (room_id,))
        return rows[0][0] if rows else None

    def add(self, room_id: str, note: Note, now: int) -> None:
        with self._write() as db:
            db.execute(
                "INSERT INTO notes (room_id, note_id, name, text, written_at) VALUES (?, ?, ?, ?, ?)",
                (room_id, note.id, note.name, note.text, note.written_at),
            )
            db.execute("INSERT OR REPLACE INTO boards (room_id, seen_at) VALUES (?, ?)", (room_id, now))

    def remove(self, room_id: str, note_id: str) -> bool:
        # Looked up first: a note that is not there needs no write, and is
        # known to be gone also while the file cannot be written.
        if not self._read("SELECT 1 FROM notes WHERE room_id = ? AND note_id = ?", (room_id, note_id)):
            return False
        with self._write() as db:
            db.execute("DELETE FROM notes WHERE room_id = ? AND note_id = ?", (room_id, note_id))
            # A board without notes is no board: it takes no place in the store.
            db.execute(
                "DELETE FROM boards WHERE room_id = ? AND NOT EXISTS (SELECT 1 FROM notes WHERE room_id = ?)",
                (room_id, room_id),
            )
        return True

    def touch(self, room_id: str, now: int) -> None:
        with self._write() as db:
            db.execute("UPDATE boards SET seen_at = ? WHERE room_id = ?", (now, room_id))

    def count(self) -> int:
        return self._read("SELECT COUNT(*) FROM boards")[0][0]

    def sweep(self, before: int, keep: set[str]) -> int:
        rows = self._read("SELECT room_id FROM boards WHERE seen_at < ?", (before,))
        old = [(room_id,) for (room_id,) in rows if room_id not in keep]
        if old:
            with self._write() as db:
                db.executemany("DELETE FROM notes WHERE room_id = ?", old)
                db.executemany("DELETE FROM boards WHERE room_id = ?", old)
        return len(old)

    def close(self) -> None:
        """Close the file: SQLite then folds its log into it. Never raises."""
        try:
            self._db.close()
        except sqlite3.Error as error:
            log.warning("board: the file did not close cleanly (%s)", error)

    def _read(self, statement: str, values: tuple = ()) -> list[tuple]:
        try:
            return self._db.execute(statement, values).fetchall()
        except sqlite3.Error as error:
            raise StoreError(str(error)) from error

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """One write: a transaction of its own, so that all of it is saved or none of it."""
        started = time.perf_counter()
        try:
            with self._db:
                yield self._db
        except sqlite3.Error as error:
            raise StoreError(str(error)) from error
        finally:
            took = time.perf_counter() - started
            if took > SLOW_WRITE:
                log.warning("board: a write to the file took %d ms, and every room waited that long", round(took * 1000))


def open_store(path: str | None, wait: float = START_WAIT) -> MemoryStore | SqliteStore:
    """The store for this run of the server. Never raises: without a file that it can use, the notes live in memory.

    path names the file; main.py reads it from the environment (BOARD_DB).
    Without one the notes live in memory.

    The folder is never made here. On the deployed server the folder would
    be the disk, once there is one: where it is missing, the disk is not
    there, and a folder made in its place would lie on the instance's own
    file system, which every deploy throws away, while /health says "file".
    """
    if not path:
        log.info("board: BOARD_DB names no file, so notes live in memory and are lost when the server stops")
        return MemoryStore()
    try:
        # A whole path, so that no text is one of SQLite's special names.
        file = Path(path).absolute()
        if not file.parent.is_dir():
            return _in_memory("the folder %s is missing", file.parent)
    except OSError as error:
        # is_dir() answers False only for a folder that is not there. It
        # raises for one that the server may not look at, or whose name is
        # too long. And absolute() raises for a name without a folder when
        # the folder that the server runs in is gone.
        return _in_memory("the folder of %s cannot be looked at (%s)", path, error)
    try:
        return _open(file, wait)
    except StoreError as error:
        return _in_memory("%s is left alone (%s)", file, error)
    except ValueError as error:
        # A name that no file can have: Python refuses it before SQLite
        # sees it. No variable of the environment can hold such a name.
        return _in_memory("%s cannot be used (%s)", file, error)
    except sqlite3.Error as error:
        if not _is_damage(error):
            # Out of reach, not broken: it cannot be opened or written, or
            # someone held its lock for the whole wait.
            return _in_memory("%s cannot be used (%s)", file, error)
        damage = error
    # The file is broken. It is moved aside for a person to look at, with
    # SQLite's two files beside it, which may hold the newest notes, and a
    # new file starts: the boards are empty, and the room works.
    try:
        aside = _move_aside(file)
        log.warning("board: %s is damaged (%s). It was moved to %s, and a new file starts", file, damage, aside)
        return _open(file, wait)
    except (OSError, sqlite3.Error, StoreError) as error:
        return _in_memory("%s is damaged (%s), and no new file could be started (%s)", file, damage, error)


def _in_memory(reason: str, *values: object) -> MemoryStore:
    """Notes live in memory for this run, and the log says why."""
    log.warning("board: " + reason + ", so notes live in memory and are lost when the server stops", *values)
    return MemoryStore()


def _open(file: Path, wait: float) -> SqliteStore:
    """Open the file, and try again for a while when someone else holds its lock."""
    give_up = time.monotonic() + wait
    while True:
        try:
            return SqliteStore(file)
        except sqlite3.OperationalError as error:
            if _code(error) != sqlite3.SQLITE_BUSY or time.monotonic() >= give_up:
                raise
            time.sleep(0.1)


def _is_damage(error: sqlite3.Error) -> bool:
    """Whether an error says that the file itself is broken, and not only out of reach."""
    return isinstance(error, Damaged) or _code(error) in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def _code(error: sqlite3.Error) -> int | None:
    """SQLite's error code without its finer part: SQLITE_BUSY also for SQLITE_BUSY_RECOVERY."""
    code = getattr(error, "sqlite_errorcode", None)
    return None if code is None else code & 0xFF


def _move_aside(file: Path) -> Path:
    """Move a file out of the way, with SQLite's two files beside it. Returns its new place."""
    aside = Path(f"{file}.damaged-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}")
    # The file itself goes last. If a move fails on the way, no new and empty
    # file ever lies beside the old log: SQLite removes a log that it finds
    # beside an empty file.
    for ending in ("-wal", "-shm", ""):
        part = Path(f"{file}{ending}")
        if part.exists():
            part.rename(f"{aside}{ending}")
    return aside


# What the file of the counts is called: the name of the board's file, and this.
COUNTS_ENDING = ".counts.json"

# What a file of the counts that cannot be used is called once it is moved
# aside: the file's name, and this.
COUNTS_ASIDE_ENDING = ".unreadable"

# The file of the counts holds 90 days of four numbers, about 8,000 bytes. A
# file with more bytes than this is not the server's, and is not read.
MAX_COUNTS_BYTES = 1_000_000


class CountsFile:
    """The server's counts (stats.py) in one small file of JSON. Neither call raises.

    A file of its own beside the board's, and not a table in it: a server
    from before the counts leaves a file alone that holds a table it does
    not know, and would keep the notes in memory after a roll back. This
    way the board's file is the same file for both.

    The whole file is written anew each time, under another name first and
    then moved over the old one: a server that is killed in the middle
    leaves the old file whole. The new file is on the disk before it is
    moved (fsync), so a computer that loses its power leaves one of the two.

    A file that cannot be used is not written over: set_aside() keeps it
    under another name, one such copy at a time, so that one bad read does
    not cost 90 days for good.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        # write() is called from a thread beside the event loop, and once
        # more when the server stops (main.py): one at a time.
        self._lock = threading.Lock()
        self._failed = False  # whether the last write failed: the log gets a line for the first, not for each

    def read(self) -> object:
        """What the file holds, as JSON gave it: stats.py checks it. None when there is nothing to read."""
        try:
            if self.path.stat().st_size > MAX_COUNTS_BYTES:
                self.set_aside("is too big to be the counts")
                return None
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            log.info("counts: %s is not there yet, so the counts start at nothing", self.path)
            return None
        except (OSError, ValueError, RecursionError) as error:
            # ValueError: not UTF-8, or not JSON. OSError: the disk would
            # not give it, this time.
            self.set_aside(f"cannot be read ({error})")
            return None
        log.info("counts: the days so far are read from %s", self.path)
        return saved

    def set_aside(self, why: str) -> None:
        """The file is there and cannot be used: the counts start at nothing, and the file is kept under another name.

        why goes into the log after the file's name. One such copy is kept:
        an older one is written over. Where the file cannot be moved either,
        the next save writes over it. main.py calls this too, for a file
        that could be read and holds no day that stats.py can use.
        """
        aside = Path(f"{self.path}{COUNTS_ASIDE_ENDING}")
        try:
            os.replace(self.path, aside)
        except OSError:
            log.warning("counts: %s %s, so the counts start at nothing. The next save writes over it", self.path, why)
        else:
            log.warning("counts: %s %s, so the counts start at nothing. It is kept as %s", self.path, why, aside)

    def write(self, counts: dict) -> bool:
        """Keep the counts. Returns False when the file did not take them: the server goes on counting."""
        with self._lock:
            new = Path(f"{self.path}.new")
            try:
                with open(new, "w", encoding="utf-8") as file:
                    file.write(json.dumps(counts))
                    file.flush()
                    os.fsync(file.fileno())
                os.replace(new, self.path)
            except Exception as error:
                # OSError from the disk; and whatever json makes of counts
                # that are none, so that "neither call raises" holds for
                # every caller.
                if not self._failed:
                    log.warning("counts: they could not be saved to %s (%s). The server goes on counting and tries again", self.path, error)
                self._failed = True
                return False
            if self._failed:
                log.info("counts: they are saved to %s again", self.path)
            self._failed = False
            return True


def open_counts(store: MemoryStore | SqliteStore, path: str | None) -> CountsFile | None:
    """The file of the counts for this run, or None: then they live in memory. Never raises.

    There is one only where the board's notes are kept in a file, and it
    lies beside that file: the notes are in memory where there is no disk
    that lasts, and the counts would not last there either. path is what
    BOARD_DB names.
    """
    if not isinstance(store, SqliteStore) or not path:
        log.info("counts: the notes live in memory, so the counts do too, and they start at nothing with every start")
        return None
    return CountsFile(Path(f"{Path(path).absolute()}{COUNTS_ENDING}"))
