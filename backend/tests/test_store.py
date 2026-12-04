"""The two stores of the board (app/store.py): the one in memory and the one in a SQLite file.

What holds for one store must hold for the other, so the first tests run on
both. The rest is about the file: finding the notes again after a restart,
and every kind of trouble with a file that can be played here. A file lies
in a folder that pytest makes and removes, and every test closes the store
that it opened: Windows cannot remove a file that is still open.
"""

import re
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

from app import store as store_module
from app.board import DAY, ERASED, FULL, GONE, KEEP_SECONDS, MAX_NOTES, UNSAVED, Board
from app.store import MAX_PAGES, VERSION, MemoryStore, Note, SqliteStore, StoreError, open_store

ROOM = "0123456789abcdef0123456789abcdef"
OTHER_ROOM = "fedcba9876543210fedcba9876543210"

FACE = chr(0x1F600)  # one emoji: four bytes in the file


def note(number: int, written_at: int = 1000) -> Note:
    return Note(f"n_{number:08x}", "Mika", f"note {number}", written_at)


def names(folder: Path) -> list[str]:
    """What lies in a folder."""
    return sorted(entry.name for entry in folder.iterdir())


@pytest.fixture(params=["memory", "file"])
def store(request, tmp_path):
    """Each kind of store in turn."""
    if request.param == "memory":
        yield MemoryStore()
    else:
        with closing(SqliteStore(tmp_path / "board.db")) as store:
            yield store


def logged(lines: list[str], *words: str) -> bool:
    """Whether one line of the log (the fixture log_lines of conftest.py) holds all of these words."""
    return any(all(word in line for word in words) for line in lines)


# --- What both stores do ---------------------------------------------------------


def test_a_room_without_notes_has_no_board(store):
    assert store.notes(ROOM) == []
    assert store.seen(ROOM) is None
    assert store.count() == 0


def test_notes_come_back_in_the_order_in_which_they_were_added(store):
    # Not in the order of their ids or their times: the time of day can be set back.
    added = [note(3, 5000), note(1, 3000), note(2, 4000)]
    for one in added:
        store.add(ROOM, one, 5000)

    assert store.notes(ROOM) == added


def test_a_note_and_a_name_in_any_script_come_back_unchanged(store):
    added = [
        Note("n_00000001", "小明", "周五九点考试，别迟到", 1000),
        Note("n_00000002", FACE * 20, FACE * 80, 1000),
        Note("n_00000003", "Mika", "tea " + FACE + " break", 1000),
        # A text is kept as a text, whatever it looks like.
        Note("n_00000004", "Robert'); DROP TABLE notes;--", "\"quoted\" and 'quoted' and 100% \\ done", 1000),
        Note("n_00000005", "Mika", "<img src=x onerror=alert(1)>", 1000),
    ]
    for one in added:
        store.add(ROOM, one, 1000)

    assert store.notes(ROOM) == added


def test_a_store_keeps_what_it_is_given_and_checks_nothing(store):
    # The rules live in board.py. A store does not cut a text and does not count.
    long = Note("n_00000001", "Mika", "y" * 5000, 1000)
    store.add(ROOM, long, 1000)
    for number in range(2, 40):
        store.add(ROOM, note(number), 1000)

    assert store.notes(ROOM)[0] == long
    assert len(store.notes(ROOM)) == 39


def test_two_rooms_have_two_boards_and_the_same_id_can_be_on_both(store):
    store.add(ROOM, Note("n_aaaaaaaa", "Mika", "here", 1000), 1000)
    store.add(OTHER_ROOM, Note("n_aaaaaaaa", "Noor", "there", 2000), 2000)

    assert store.notes(ROOM) == [Note("n_aaaaaaaa", "Mika", "here", 1000)]
    assert store.notes(OTHER_ROOM) == [Note("n_aaaaaaaa", "Noor", "there", 2000)]
    assert store.count() == 2


def test_the_list_of_notes_is_the_callers_own(store):
    store.add(ROOM, note(1), 1000)

    store.notes(ROOM).clear()

    assert store.notes(ROOM) == [note(1)]


def test_adding_a_note_is_a_visit(store):
    store.add(ROOM, note(1), 1000)
    assert store.seen(ROOM) == 1000

    store.add(ROOM, note(2), 5000)
    assert store.seen(ROOM) == 5000
    assert store.seen(OTHER_ROOM) is None


def test_touch_keeps_the_time_of_a_visit(store):
    store.add(ROOM, note(1), 1000)

    store.touch(ROOM, 9000)

    assert store.seen(ROOM) == 9000
    assert store.notes(ROOM) == [note(1)]


def test_touch_makes_no_board_for_a_room_without_notes(store):
    store.touch(ROOM, 9000)

    assert (store.seen(ROOM), store.count(), store.notes(ROOM)) == (None, 0, [])


def test_removing_a_note_takes_it_off_its_board_alone(store):
    for number in range(3):
        store.add(ROOM, note(number), 1000)
    store.add(OTHER_ROOM, note(1), 1000)

    assert store.remove(ROOM, note(1).id) is True

    assert store.notes(ROOM) == [note(0), note(2)]
    assert store.notes(OTHER_ROOM) == [note(1)]


def test_removing_a_note_that_is_not_there_says_so(store):
    store.add(ROOM, note(1), 1000)

    assert store.remove(ROOM, note(2).id) is False
    assert store.remove(OTHER_ROOM, note(1).id) is False
    assert store.remove(ROOM, note(1).id) is True
    assert store.remove(ROOM, note(1).id) is False


def test_a_board_without_notes_is_no_board(store):
    store.add(ROOM, note(1), 1000)
    store.add(ROOM, note(2), 1000)
    store.add(OTHER_ROOM, note(1), 1000)

    store.remove(ROOM, note(1).id)
    assert (store.count(), store.seen(ROOM)) == (2, 1000)

    store.remove(ROOM, note(2).id)
    assert (store.count(), store.seen(ROOM)) == (1, None)
    # And a new note starts the board again.
    store.add(ROOM, note(3), 7000)
    assert (store.count(), store.seen(ROOM), store.notes(ROOM)) == (2, 7000, [note(3)])


def test_count_counts_boards_not_notes(store):
    for number in range(5):
        store.add(ROOM, note(number), 1000)
    store.add(OTHER_ROOM, note(0), 1000)

    assert store.count() == 2


def test_sweep_removes_the_boards_last_visited_before_a_moment_with_their_notes(store):
    old, kept_on_purpose, on_the_line, new = "a" * 32, "b" * 32, "c" * 32, "d" * 32
    for room_id, seen in ((old, 100), (kept_on_purpose, 100), (on_the_line, 500), (new, 900)):
        store.add(room_id, note(1), seen)
        store.add(room_id, note(2), seen)

    assert store.sweep(500, {kept_on_purpose}) == 1

    assert store.notes(old) == []
    assert store.seen(old) is None
    for room_id in (kept_on_purpose, on_the_line, new):
        assert store.notes(room_id) == [note(1), note(2)]
    assert store.count() == 3
    # Nothing is old enough now but the board to keep.
    assert store.sweep(500, {kept_on_purpose}) == 0
    assert store.sweep(500, set()) == 1
    assert store.count() == 2


def test_closing_a_store_twice_is_harmless(store):
    store.close()
    store.close()


# --- The file --------------------------------------------------------------------


def test_the_two_kinds_of_store_say_which_they_are(tmp_path):
    # main.py passes it on in /health.
    with closing(SqliteStore(tmp_path / "board.db")) as in_a_file:
        assert (MemoryStore().kind, in_a_file.kind) == ("memory", "file")


def test_a_file_that_is_opened_again_still_has_its_notes(tmp_path, log_lines):
    path = tmp_path / "board.db"
    with closing(open_store(str(path))) as store:
        assert store.kind == "file"
        for number in range(3):
            store.add(ROOM, note(number, 1000 + number), 2000)
        store.add(OTHER_ROOM, Note("n_00000001", "小明", FACE * 80, 1500), 1500)
        store.remove(ROOM, note(1).id)

    with closing(open_store(str(path))) as store:
        assert store.kind == "file"
        assert store.notes(ROOM) == [note(0, 1000), note(2, 1002)]
        assert store.notes(OTHER_ROOM) == [Note("n_00000001", "小明", FACE * 80, 1500)]
        assert (store.seen(ROOM), store.seen(OTHER_ROOM), store.count()) == (2000, 1500, 2)
        # A note that is written now comes after the ones from before.
        store.add(ROOM, note(1, 3000), 3000)
        assert store.notes(ROOM) == [note(0, 1000), note(2, 1002), note(1, 3000)]

    assert logged(log_lines, "INFO", "notes are kept in", "board.db", "(boards in it: 0)")
    assert logged(log_lines, "INFO", "notes are kept in", "board.db", "(boards in it: 2)")


def test_the_settings_are_in_force_after_every_open(tmp_path):
    # The file remembers its journal mode and the version of its tables. The
    # other two belong to the connection, and SQLite forgets them at every
    # close: without them a note would wait for the disk, and the file could
    # grow without an end. Only the store's own connection can say them.
    path = tmp_path / "board.db"
    for _ in range(2):
        with closing(SqliteStore(path)) as store:
            asked = {
                setting: store._db.execute(f"PRAGMA {setting}").fetchone()[0]
                for setting in ("journal_mode", "synchronous", "max_page_count", "user_version")
            }
            assert asked == {"journal_mode": "wal", "synchronous": 1, "max_page_count": MAX_PAGES, "user_version": VERSION}
    assert (MAX_PAGES, VERSION) == (16384, 1)


@pytest.mark.parametrize("path", [None, ""])
def test_without_a_path_the_notes_live_in_memory(path, log_lines):
    store = open_store(path)

    assert store.kind == "memory"
    assert logged(log_lines, "INFO", "names no file", "notes live in memory")


def test_a_missing_folder_means_memory_and_the_folder_is_never_made(tmp_path, log_lines):
    # On the deployed server the folder would be the disk. A folder made in
    # its place would lie where every deploy throws it away.
    path = tmp_path / "no such disk" / "board.db"

    store = open_store(str(path))

    assert store.kind == "memory"
    assert names(tmp_path) == []
    assert logged(log_lines, "WARNING", "no such disk", "is missing", "notes live in memory")
    # And the store works.
    store.add(ROOM, note(1), 1000)
    assert store.notes(ROOM) == [note(1)]


def test_a_folder_that_may_not_be_looked_at_means_memory(tmp_path, monkeypatch, log_lines):
    # Path.is_dir() answers False only for a folder that is not there. For
    # one that the server may not look at it raises, and so it does for a
    # name that is too long. Played here; on Linux a folder inside one that
    # may not be entered does it.
    is_dir = Path.is_dir

    def refuse(self):
        if self.name == "closed":
            raise PermissionError(13, "Permission denied")
        return is_dir(self)

    monkeypatch.setattr(Path, "is_dir", refuse)

    store = open_store(str(tmp_path / "closed" / "board.db"))

    assert store.kind == "memory"
    assert names(tmp_path) == []
    assert logged(log_lines, "WARNING", "closed", "cannot be looked at", "Permission denied", "notes live in memory")
    store.add(ROOM, note(1), 1000)
    assert store.notes(ROOM) == [note(1)]


def test_a_name_without_a_folder_means_memory_when_the_folder_the_server_runs_in_is_gone(monkeypatch, log_lines):
    # A name without a folder is made whole with the folder that the server
    # runs in, and the system cannot name a folder that was removed.
    def gone():
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr("os.getcwd", gone)

    store = open_store("board.db")

    assert store.kind == "memory"
    assert logged(log_lines, "WARNING", "board.db", "cannot be looked at", "notes live in memory")


def test_a_name_that_no_file_can_have_means_memory(tmp_path, log_lines):
    # The character with the number 0. No variable of the environment can
    # hold it, but open_store() promises never to raise.
    store = open_store(str(tmp_path / ("bo" + chr(0) + "ard.db")))

    assert store.kind == "memory"
    assert names(tmp_path) == []
    assert logged(log_lines, "WARNING", "cannot be used", "notes live in memory")


def test_a_path_that_names_a_folder_means_memory(tmp_path, log_lines):
    (tmp_path / "board.db").mkdir()

    store = open_store(str(tmp_path / "board.db"))

    assert store.kind == "memory"
    assert names(tmp_path) == ["board.db"]
    assert logged(log_lines, "WARNING", "cannot be used", "notes live in memory")


def test_a_path_without_a_folder_is_a_file_in_the_folder_the_server_runs_in(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    with closing(open_store("board.db")) as store:
        assert store.kind == "file"
        store.add(ROOM, note(1), 1000)

    assert names(tmp_path) == ["board.db"]


def test_an_empty_file_becomes_a_store(tmp_path):
    path = tmp_path / "board.db"
    path.write_bytes(b"")

    with closing(open_store(str(path))) as store:
        assert store.kind == "file"
        store.add(ROOM, note(1), 1000)
        assert store.notes(ROOM) == [note(1)]


def aside_of(folder: Path) -> str:
    """The name that a damaged board.db was given when it was moved aside."""
    (aside,) = [name for name in names(folder) if re.fullmatch(r"board\.db\.damaged-\d{8}-\d{6}", name)]
    return aside


def test_a_file_that_is_no_database_is_moved_aside_with_its_log_and_a_new_file_starts(tmp_path, log_lines):
    path = tmp_path / "board.db"
    text = "These are not the notes you are looking for.\n" * 20
    path.write_text(text)
    Path(f"{path}-wal").write_bytes(b"what was SQLite's log")
    Path(f"{path}-shm").write_bytes(b"and the index of that log")

    with closing(open_store(str(path))) as store:
        assert store.kind == "file"
        assert store.count() == 0
        store.add(ROOM, note(1), 1000)
        assert store.notes(ROOM) == [note(1)]

    # The damaged file waits for a person, as it was, and so does its log.
    # (The third file is an index that SQLite makes anew when it needs one.)
    aside = aside_of(tmp_path)
    assert names(tmp_path) == ["board.db", aside, aside + "-shm", aside + "-wal"]
    assert (tmp_path / aside).read_text() == text
    assert (tmp_path / (aside + "-wal")).read_bytes() == b"what was SQLite's log"
    assert logged(log_lines, "WARNING", "is damaged", "not a database", "It was moved to", aside)
    # The new file is a store like any other.
    with closing(open_store(str(path))) as store:
        assert store.notes(ROOM) == [note(1)]


def test_a_file_that_was_cut_off_is_moved_aside_and_a_new_file_starts(tmp_path, log_lines):
    path = tmp_path / "board.db"
    with closing(SqliteStore(path)) as store:
        for number in range(200):
            store.add(f"{number:032x}", Note("n_00000001", "Mika", "x" * 80, 1000), 1000)
    whole = path.read_bytes()
    assert names(tmp_path) == ["board.db"]
    assert len(whole) > 8 * 4096
    path.write_bytes(whole[: len(whole) // 2])

    with closing(open_store(str(path))) as store:
        assert store.kind == "file"
        assert store.count() == 0
        store.add(ROOM, note(1), 1000)
        assert store.notes(ROOM) == [note(1)]

    assert (tmp_path / aside_of(tmp_path)).read_bytes() == whole[: len(whole) // 2]
    assert logged(log_lines, "WARNING", "is damaged", "malformed", "It was moved to")


def test_damage_that_reading_does_not_meet_is_found_at_the_open(tmp_path, log_lines):
    # SQLite's own check finds what ordinary statements read and write
    # around. Here: pages that belong to no table, and that the file's list
    # of free pages no longer names.
    path = tmp_path / "board.db"
    with closing(SqliteStore(path)) as store:
        for number in range(200):
            store.add(f"{number:032x}", Note("n_00000001", "Mika", "x" * 80, 1000), 1000)
        store.add(ROOM, note(1), 2000)
        assert store.sweep(2000, set()) == 200  # their pages are free now
    data = bytearray(path.read_bytes())
    assert int.from_bytes(data[36:40], "big") > 0  # the count of free pages, in the file's head
    data[32:40] = bytes(8)
    path.write_bytes(data)
    with closing(sqlite3.connect(path)) as reader:
        assert reader.execute("SELECT text FROM notes").fetchall() == [("note 1",)]

    with closing(open_store(str(path))) as store:
        assert store.kind == "file"
        assert store.notes(ROOM) == []

    aside = aside_of(tmp_path)
    assert logged(log_lines, "WARNING", "is damaged", "never used", "It was moved to", aside)
    # The notes are still in the file that was moved aside, for a person.
    with closing(sqlite3.connect(tmp_path / aside)) as reader:
        assert reader.execute("SELECT text FROM notes").fetchall() == [("note 1",)]


def test_a_damaged_file_that_cannot_be_moved_aside_means_memory_and_stays_where_it_is(tmp_path, monkeypatch, log_lines):
    path = tmp_path / "board.db"
    path.write_text("These are not the notes you are looking for.\n" * 20)

    def refuse(file):
        raise PermissionError("someone else has the file open")

    monkeypatch.setattr(store_module, "_move_aside", refuse)

    store = open_store(str(path))

    assert store.kind == "memory"
    assert path.read_text() == "These are not the notes you are looking for.\n" * 20
    assert logged(log_lines, "WARNING", "is damaged", "no new file could be started", "notes live in memory")


@pytest.mark.parametrize("stuck", ["-wal", "-shm", ""], ids=["the log", "the index", "the file itself"])
def test_a_move_aside_that_fails_on_the_way_never_leaves_the_log_without_its_file(stuck, tmp_path, monkeypatch, log_lines):
    # The file itself is moved last. Moved first, it would be gone while its
    # log still lies there, and the next start would make a new and empty
    # file beside that log: SQLite removes a log that it finds beside an
    # empty file, and the log may hold the newest notes.
    path = tmp_path / "board.db"
    text = "These are not the notes you are looking for.\n" * 20
    path.write_text(text)
    Path(f"{path}-wal").write_bytes(b"what was SQLite's log")
    Path(f"{path}-shm").write_bytes(b"and the index of that log")
    rename = Path.rename

    def refuse_one(self, target):
        if self.name == "board.db" + stuck:
            raise PermissionError(13, "someone else has the file open")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", refuse_one)

    store = open_store(str(path))

    # The notes live in memory for this run, the damaged file is still in
    # its place, and no new and empty file was made there.
    assert store.kind == "memory"
    assert path.read_text() == text
    assert logged(log_lines, "WARNING", "is damaged", "no new file could be started", "notes live in memory")
    # The log is whole, where it was or moved aside.
    logs = [entry for entry in tmp_path.iterdir() if entry.name.endswith("-wal")]
    assert [entry.read_bytes() for entry in logs] == [b"what was SQLite's log"]
    # A log that could not be moved keeps the two others in their places.
    if stuck == "-wal":
        assert names(tmp_path) == ["board.db", "board.db-shm", "board.db-wal"]


@pytest.mark.parametrize(
    "code",
    [sqlite3.SQLITE_IOERR, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_FULL],
    ids=["the disk gave an error", "the file may only be read", "the disk is full"],
)
def test_a_file_that_is_out_of_reach_is_not_broken_and_is_never_moved_aside(code, tmp_path, monkeypatch, log_lines):
    # A disk with a passing error, a file that may only be read, a full
    # disk: the file itself is whole. Moved aside and replaced by an empty
    # one, every board would be empty at the next start too.
    path = tmp_path / "board.db"
    with closing(SqliteStore(path)) as store:
        store.add(ROOM, note(1), 1000)
    before = path.read_bytes()

    def out_of_reach(self):
        error = sqlite3.OperationalError("the disk lets the server down")
        error.sqlite_errorcode = code
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(SqliteStore, "_prepare", out_of_reach)
        store = open_store(str(path))

    assert store.kind == "memory"
    assert names(tmp_path) == ["board.db"]
    assert path.read_bytes() == before
    assert logged(log_lines, "WARNING", "cannot be used", "the disk lets the server down", "notes live in memory")
    assert not logged(log_lines, "is damaged")
    # The next start, when the disk is back, finds the notes.
    with closing(open_store(str(path))) as store:
        assert (store.kind, store.notes(ROOM)) == ("file", [note(1)])


def left_by_a_kill(path: Path, version: int) -> None:
    """Make a store's file as a server that was killed leaves it.

    Three notes are in SQLite's log beside the file and not yet in the file
    itself. So is the version of the tables, where it is not this server's.
    """
    work = path.with_name("work.db")
    with closing(SqliteStore(work)) as store, closing(sqlite3.connect(work)) as other:
        for number in range(3):
            store.add(ROOM, note(number), 1000)
        other.execute(f"PRAGMA user_version={version}")
        # Copied while it is open: the log has not been folded into the file.
        shutil.copyfile(work, path)
        shutil.copyfile(f"{work}-wal", f"{path}-wal")
    work.unlink()


def test_a_file_that_a_killed_server_left_still_has_its_notes(tmp_path):
    path = tmp_path / "board.db"
    left_by_a_kill(path, VERSION)
    assert Path(f"{path}-wal").stat().st_size > 0

    with closing(open_store(str(path))) as store:
        assert store.kind == "file"
        assert store.notes(ROOM) == [note(0), note(1), note(2)]

    # A clean end folds the log into the file.
    assert names(tmp_path) == ["board.db"]


def test_a_file_from_a_newer_server_is_left_alone(tmp_path, log_lines):
    # The code was rolled back after a change of the tables. The newer
    # server was killed, so its newest notes are in the log beside the file:
    # neither of the two may change.
    path = tmp_path / "board.db"
    left_by_a_kill(path, VERSION + 1)
    before = (path.read_bytes(), Path(f"{path}-wal").read_bytes())

    store = open_store(str(path))

    assert store.kind == "memory"
    assert (path.read_bytes(), Path(f"{path}-wal").read_bytes()) == before
    assert not [name for name in names(tmp_path) if "damaged" in name]
    assert logged(log_lines, "WARNING", "is left alone", "a newer server wrote it", "notes live in memory")


def test_an_sqlite_that_cannot_keep_the_log_apart_still_leaves_such_a_file_and_starts(tmp_path, monkeypatch):
    # Leaving the log as it was needs a setting that an old SQLite does not
    # have. The server must start all the same, with the notes in memory.
    monkeypatch.delattr(sqlite3, "SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE")
    path = tmp_path / "board.db"
    left_by_a_kill(path, VERSION + 1)

    store = open_store(str(path))

    assert store.kind == "memory"
    with closing(sqlite3.connect(path)) as newer:
        assert newer.execute("SELECT COUNT(*) FROM notes").fetchone() == (3,)


def test_a_file_from_a_newer_server_that_was_closed_cleanly_keeps_its_bytes(tmp_path):
    path = tmp_path / "board.db"
    with closing(SqliteStore(path)) as store:
        store.add(ROOM, note(1), 1000)
    with closing(sqlite3.connect(path)) as newer:
        newer.execute(f"PRAGMA user_version={VERSION + 1}")
    before = path.read_bytes()
    assert names(tmp_path) == ["board.db"]

    store = open_store(str(path))

    assert store.kind == "memory"
    assert path.read_bytes() == before
    # Reading such a file leaves SQLite's index and an empty log beside it.
    # The next program that opens the file and closes it removes both.
    assert set(names(tmp_path)) <= {"board.db", "board.db-shm", "board.db-wal"}
    assert not Path(f"{path}-wal").exists() or Path(f"{path}-wal").stat().st_size == 0
    with closing(sqlite3.connect(path)) as newer:
        assert newer.execute("SELECT text FROM notes").fetchall() == [("note 1",)]
    assert names(tmp_path) == ["board.db"]


def test_a_file_from_a_newer_server_that_keeps_no_log_is_left_alone_too(tmp_path):
    # Before this server changes anything it asks whose file this is: even
    # the switch to a log of SQLite's own changes a byte in the file's head.
    path = tmp_path / "board.db"
    with closing(sqlite3.connect(path)) as newer:
        newer.execute("CREATE TABLE notes (seq INTEGER PRIMARY KEY, more TEXT)")
        newer.execute(f"PRAGMA user_version={VERSION + 1}")
    before = path.read_bytes()

    store = open_store(str(path))

    assert store.kind == "memory"
    assert path.read_bytes() == before
    assert names(tmp_path) == ["board.db"]


def test_a_file_with_the_tables_of_another_program_is_left_alone(tmp_path, log_lines):
    # BOARD_DB named the wrong file. This server adds no tables to it.
    path = tmp_path / "board.db"
    with closing(sqlite3.connect(path)) as other:
        with other:
            other.execute("CREATE TABLE chronicle (entry TEXT)")
            other.execute("INSERT INTO chronicle VALUES ('day one')")
    before = path.read_bytes()

    store = open_store(str(path))

    assert store.kind == "memory"
    assert path.read_bytes() == before
    assert names(tmp_path) == ["board.db"]
    assert logged(log_lines, "WARNING", "is left alone", "chronicle", "notes live in memory")


def test_sqlites_own_tables_in_the_file_are_no_strangers(tmp_path):
    # The owner typed ANALYZE in the sqlite3 shell, or a tool ran PRAGMA
    # optimize. SQLite then keeps a table of its own in the file,
    # sqlite_stat1. The file is still the board's, with every note in it.
    path = tmp_path / "board.db"
    with closing(SqliteStore(path)) as store:
        for number in range(3):
            store.add(ROOM, note(number), 1000)
    with closing(sqlite3.connect(path)) as owner:
        owner.execute("ANALYZE")
        tables = {name for (name,) in owner.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert tables == {"boards", "notes", "sqlite_sequence", "sqlite_stat1"}

    with closing(open_store(str(path))) as store:
        assert store.kind == "file"
        assert store.notes(ROOM) == [note(0), note(1), note(2)]


def test_a_full_disk_refuses_a_note_whole_and_the_store_goes_on(tmp_path, monkeypatch):
    # SQLite plays the full disk itself: a file that may hold only a few
    # pages refuses the write that needs one more, with the very error of a
    # full disk.
    monkeypatch.setattr(store_module, "MAX_PAGES", 12)
    longest = Note("n_00000001", FACE * 20, FACE * 80, 1000)

    def room(number: int) -> str:
        return f"{number:032x}"

    with closing(SqliteStore(tmp_path / "board.db")) as store:
        saved = 0
        with pytest.raises(StoreError, match="full"):
            for number in range(10_000):
                store.add(room(number), longest, 1000)
                saved += 1
        assert saved > 3

        # Nothing of the refused note is there: not the note, not its board.
        assert (store.notes(room(saved)), store.seen(room(saved))) == ([], None)
        assert store.count() == saved
        # Reading works, the next note is refused in the same way...
        assert store.notes(room(0)) == [longest]
        with pytest.raises(StoreError, match="full"):
            store.add(room(saved), longest, 1000)
        # ...and erasing works: after it there is room again.
        for number in (saved - 1, saved - 2, saved - 3):
            assert store.remove(room(number), longest.id) is True
        store.add(room(saved - 1), longest, 2000)
        assert store.notes(room(saved - 1)) == [longest]
        assert store.count() == saved - 2


def test_while_someone_else_writes_to_the_file_a_note_is_refused_soon_and_the_next_one_is_saved(tmp_path):
    # The owner looks into the file with the sqlite3 shell, in the middle of
    # a change. With Python's own wait every room would stand still for 5
    # seconds at each note.
    assert store_module.LOCK_WAIT == 0.2  # seconds
    path = tmp_path / "board.db"
    with closing(SqliteStore(path)) as store, closing(sqlite3.connect(path, isolation_level=None)) as owner:
        store.add(ROOM, note(1), 1000)
        owner.execute("BEGIN IMMEDIATE")

        started = time.monotonic()
        with pytest.raises(StoreError, match="locked"):
            store.add(ROOM, note(2), 1000)
        # The wait itself, and what a busy computer adds to it (0.25 to
        # 0.31 seconds in the trials).
        assert time.monotonic() - started < 0.2 + 0.6

        # Reading is not held up. Erasing is a write, but a note that is not
        # there is known to be gone without one.
        assert store.notes(ROOM) == [note(1)]
        assert store.count() == 1
        with pytest.raises(StoreError, match="locked"):
            store.remove(ROOM, note(1).id)
        assert store.remove(ROOM, note(2).id) is False
        assert store.sweep(500, set()) == 0  # nothing is that old, so nothing is written
        with pytest.raises(StoreError, match="locked"):
            store.sweep(5000, set())

        owner.execute("ROLLBACK")
        store.add(ROOM, note(2), 1000)
        assert store.notes(ROOM) == [note(1), note(2)]
        assert store.seen(ROOM) == 1000


def test_what_someone_changes_in_the_file_by_hand_is_what_the_store_reads_next(tmp_path):
    # This is how the owner takes a note off a board without the page.
    path = tmp_path / "board.db"
    with closing(SqliteStore(path)) as store, closing(sqlite3.connect(path)) as owner:
        store.add(ROOM, note(1), 1000)
        store.add(ROOM, note(2), 1000)

        with owner:
            owner.execute("DELETE FROM notes WHERE note_id = ?", (note(1).id,))
        assert store.notes(ROOM) == [note(2)]

        # A row that was given other kinds of values still comes out as texts
        # and a whole number: main.py can always send it.
        with owner:
            owner.execute("UPDATE notes SET name = x'4e6f6f72', text = 5, written_at = 'yesterday'")
        assert store.notes(ROOM) == [Note(note(2).id, "Noor", "5", 0)]


def test_a_store_that_is_there_opens_while_someone_else_writes_to_the_file(tmp_path):
    # Opening a file whose tables are there writes nothing, not even their
    # version again: so a start does not wait for the file's write lock.
    path = tmp_path / "board.db"
    with closing(SqliteStore(path)) as store:
        store.add(ROOM, note(1), 1000)

    with closing(sqlite3.connect(path, isolation_level=None)) as owner:
        owner.execute("BEGIN IMMEDIATE")
        with closing(open_store(str(path), wait=0)) as store:
            assert store.kind == "file"
            assert store.notes(ROOM) == [note(1)]
        owner.execute("ROLLBACK")


def test_a_new_file_that_someone_else_holds_at_the_start_is_tried_again_until_it_is_free(tmp_path, monkeypatch):
    # The server does not listen yet, so nobody waits for these tries. Here
    # one try gives up at once: only trying again can get the file.
    assert store_module.START_WAIT == 5.0  # seconds of tries
    monkeypatch.setattr(store_module, "LOCK_WAIT", 0.01)
    path = tmp_path / "board.db"
    with closing(sqlite3.connect(path, isolation_level=None, check_same_thread=False)) as other:
        other.execute("BEGIN EXCLUSIVE")
        release = threading.Timer(0.5, other.execute, ["ROLLBACK"])
        release.start()
        try:
            with closing(open_store(str(path))) as store:
                assert store.kind == "file"
                store.add(ROOM, note(1), 1000)
                assert store.notes(ROOM) == [note(1)]
        finally:
            release.join()


def test_a_file_that_someone_else_holds_for_the_whole_wait_means_memory_and_stays_where_it_is(tmp_path, log_lines):
    # Out of reach is not broken: a file that is only held is never moved aside.
    path = tmp_path / "board.db"
    with closing(sqlite3.connect(path, isolation_level=None)) as other:
        other.execute("BEGIN EXCLUSIVE")

        store = open_store(str(path), wait=0.3)

        assert store.kind == "memory"
        assert path.exists()
        assert not [name for name in names(tmp_path) if "damaged" in name]
        assert logged(log_lines, "WARNING", "cannot be used", "locked", "notes live in memory")
        other.execute("ROLLBACK")


def test_a_store_that_was_opened_in_one_thread_works_in_another(tmp_path):
    # Starlette's test client runs the app in a thread of its own.
    with closing(SqliteStore(tmp_path / "board.db")) as store:
        seen = []

        def elsewhere() -> None:
            try:
                store.add(ROOM, note(1), 1000)
                seen.append(store.notes(ROOM))
            except Exception as error:  # noqa: BLE001 - whatever it is, the test shows it
                seen.append(error)

        thread = threading.Thread(target=elsewhere)
        thread.start()
        thread.join()

        assert seen == [[note(1)]]


def test_closing_folds_the_log_into_the_file_and_lets_the_file_go(tmp_path):
    path = tmp_path / "board.db"
    store = SqliteStore(path)
    store.add(ROOM, note(1), 1000)
    assert names(tmp_path) == ["board.db", "board.db-shm", "board.db-wal"]

    store.close()

    assert names(tmp_path) == ["board.db"]
    path.unlink()  # Windows refuses this while the file is open


def test_a_closed_store_refuses_every_call_with_a_store_error(tmp_path):
    # Nothing else may come out of a store: board.py answers for a
    # StoreError, and the room goes on.
    store = SqliteStore(tmp_path / "board.db")
    store.add(ROOM, note(1), 1000)
    store.close()

    for call in (
        lambda: store.notes(ROOM),
        lambda: store.seen(ROOM),
        lambda: store.add(ROOM, note(2), 1000),
        lambda: store.remove(ROOM, note(1).id),
        lambda: store.touch(ROOM, 2000),
        lambda: store.count(),
        lambda: store.sweep(5000, set()),
    ):
        with pytest.raises(StoreError):
            call()


def test_a_write_that_takes_long_gets_a_line_in_the_log(tmp_path, monkeypatch, log_lines):
    assert store_module.SLOW_WRITE == 0.05  # seconds
    with closing(SqliteStore(tmp_path / "board.db")) as store:
        monkeypatch.setattr(store_module, "SLOW_WRITE", 3600)  # no write takes an hour
        store.add(ROOM, note(1), 1000)
        assert not logged(log_lines, "a write to the file took")

        monkeypatch.setattr(store_module, "SLOW_WRITE", -1)  # and every write takes longer than this
        store.add(ROOM, note(2), 1000)
        slow = [line for line in log_lines if "a write to the file took" in line]
        assert len(slow) == 1
        assert re.fullmatch(r"WARNING board: a write to the file took \d+ ms, and every room waited that long", slow[0])


# --- The rules of the board, on a file ---------------------------------------------
#
# tests/test_board.py tests every rule with the store in memory. A store in
# trouble refuses a note and fails no test by itself, so the main rules run
# here once more with a file under them.


class Clock:
    """The time of day, set by hand. It stands still unless a test moves it."""

    def __init__(self) -> None:
        self.now = 1_796_083_200.0  # 2026-12-01, 00:00 UTC

    def __call__(self) -> float:
        return self.now


def test_the_rules_of_the_board_hold_on_a_file(tmp_path, monkeypatch):
    clock = Clock()
    with closing(SqliteStore(tmp_path / "board.db")) as store:
        board = Board(store, now=clock)

        notes = [board.post(ROOM, "小明", f"note {number} " + FACE) for number in range(MAX_NOTES)]
        assert board.notes(ROOM) == notes
        assert board.post(ROOM, "Noor", "one more") == FULL
        assert board.erase(ROOM, notes[0]["id"]) == ERASED
        assert board.erase(ROOM, notes[0]["id"]) == GONE
        clock.now += 90.5
        last = board.post(ROOM, "Noor", "  one\tmore  ")
        assert last["text"] == "one more"
        assert board.notes(ROOM) == [{**one, "age": 90} for one in notes[1:]] + [last]

        # The store's limit: a new room's first note is refused, and a board
        # that is there still takes notes.
        monkeypatch.setattr("app.board.MAX_BOARDS", 2)
        assert board.post(OTHER_ROOM, "Mika", "the second board")["text"] == "the second board"
        assert board.post("a" * 32, "Mika", "one board too many") == UNSAVED
        assert board.erase(ROOM, last["id"]) == ERASED
        assert board.post(ROOM, "Mika", "still room on this one")["text"] == "still room on this one"


def test_visits_and_old_boards_on_a_file(tmp_path):
    clock = Clock()
    with closing(SqliteStore(tmp_path / "board.db")) as store:
        board = Board(store, now=clock)
        board.post(ROOM, "Mika", "we meet here every month or so")
        board.post(OTHER_ROOM, "Noor", "nobody comes back to this room")
        written = int(clock.now)

        # A visit is kept at most once a day...
        clock.now += DAY - 1
        board.visit(ROOM, [ROOM])
        assert store.seen(ROOM) == written
        clock.now += 1
        board.visit(ROOM, [ROOM])
        assert store.seen(ROOM) == written + DAY

        # ...and a board that nobody visited for 91 days goes, with its notes.
        clock.now += KEEP_SECONDS + 1
        board.visit(ROOM, [ROOM])
        assert [one["text"] for one in board.notes(ROOM)] == ["we meet here every month or so"]
        assert board.notes(OTHER_ROOM) == []
        assert store.count() == 1


def test_while_the_file_cannot_be_written_the_board_refuses_and_nothing_raises(tmp_path, log_lines):
    path = tmp_path / "board.db"
    with closing(SqliteStore(path)) as store, closing(sqlite3.connect(path, isolation_level=None)) as owner:
        clock = Clock()
        board = Board(store, now=clock)
        note_on_the_board = board.post(ROOM, "Mika", "hello")
        owner.execute("BEGIN IMMEDIATE")
        clock.now += 2 * DAY  # so that a visit has something to write

        assert board.post(ROOM, "Mika", "one more") == UNSAVED
        assert board.erase(ROOM, note_on_the_board["id"]) == UNSAVED
        assert board.erase(ROOM, "n_00000000") == GONE
        board.visit(ROOM, [ROOM])
        assert board.notes(ROOM) == [{**note_on_the_board, "age": 2 * DAY}]

        # Each kind of trouble has its line in the log, with SQLite's own
        # words. No line holds anybody else's: no note, no writer's name,
        # no note's id and no room's id.
        trouble = [line for line in log_lines if line.startswith("WARNING")]
        for kind in ("a note was not saved", "a note was not erased", "a visit was not kept"):
            assert logged(trouble, kind, "locked")
        for line in trouble:
            assert not any(word in line for word in (ROOM, "Mika", "hello", "one more", note_on_the_board["id"]))

        owner.execute("ROLLBACK")
        assert board.post(ROOM, "Mika", "one more")["text"] == "one more"
