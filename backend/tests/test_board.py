"""The rules of the board, tested without a network and without a disk: board.py touches neither."""

import dataclasses
import inspect
import re
import time
from pathlib import Path

import pytest

from app.board import (
    DAY,
    EMPTY,
    ERASED,
    FULL,
    GONE,
    KEEP_SECONDS,
    MAX_BOARDS,
    MAX_NOTE_LENGTH,
    MAX_NOTES,
    UNSAVED,
    Board,
)
from app.rooms import MAX_NAME_LENGTH, MAX_STATUS_LENGTH, BadInput, clean_status, clean_text
from app.store import MemoryStore, Note, StoreError

ROOM = "0123456789abcdef0123456789abcdef"
OTHER_ROOM = "fedcba9876543210fedcba9876543210"

FACE = chr(0x1F600)  # one emoji: one character for the server, four bytes on the wire


class Clock:
    """The time of day, set by hand. It stands still unless a test moves it."""

    def __init__(self) -> None:
        self.now = 1_796_083_200.0  # 2026-12-01, 00:00 UTC

    def __call__(self) -> float:
        return self.now


class WatchedStore(MemoryStore):
    """A store in memory that remembers which of its calls changed something."""

    def __init__(self) -> None:
        super().__init__()
        self.writes: list[str] = []

    def add(self, room_id, note, now):
        self.writes.append("add")
        super().add(room_id, note, now)

    def remove(self, room_id, note_id):
        self.writes.append("remove")
        return super().remove(room_id, note_id)

    def touch(self, room_id, now):
        self.writes.append("touch")
        super().touch(room_id, now)

    def sweep(self, before, keep):
        self.writes.append("sweep")
        return super().sweep(before, keep)


class BrokenStore(MemoryStore):
    """A store whose disk is in trouble: every call fails."""

    def _fail(self, *args, **kwargs):
        raise StoreError("the disk is in trouble")

    notes = seen = add = remove = touch = count = sweep = _fail


def texts(board: Board, room_id: str = ROOM) -> list[str]:
    return [note["text"] for note in board.notes(room_id)]


# --- Posting -------------------------------------------------------------------


def test_a_note_is_sent_in_exactly_this_shape():
    board = Board(now=Clock(), make_id=lambda: "n_3f9a2c1b")

    posted = board.post(ROOM, "Mika", "exam on Friday at nine")

    assert posted == {"id": "n_3f9a2c1b", "name": "Mika", "text": "exam on Friday at nine", "age": 0}
    assert board.notes(ROOM) == [posted]


def test_a_note_is_kept_with_its_writers_name_and_the_time_of_day():
    clock = Clock()
    store = MemoryStore()
    board = Board(store, now=clock, make_id=lambda: "n_3f9a2c1b")
    clock.now += 0.9

    board.post(ROOM, "Mika", "exam on Friday at nine")

    assert store.notes(ROOM) == [Note("n_3f9a2c1b", "Mika", "exam on Friday at nine", 1_796_083_200)]


def test_a_note_keeps_exactly_these_fields():
    # The writer's name is a text and nothing more. No token and nothing else
    # about the writer is kept: a field that a later change adds must be
    # thought about here, and it needs a column in the file (store.py).
    assert [field.name for field in dataclasses.fields(Note)] == ["id", "name", "text", "written_at"]


def test_the_id_of_a_note_is_made_by_the_server():
    posted = Board().post(ROOM, "Mika", "hello")

    assert re.fullmatch(r"n_[0-9a-f]{8}", posted["id"])


def test_an_id_that_is_on_the_board_is_not_given_out_again():
    # The generator offers "n_aaaaaaaa" twice: the second note must not get it.
    ids = iter(["n_aaaaaaaa", "n_aaaaaaaa", "n_bbbbbbbb"])
    board = Board(make_id=lambda: next(ids))

    first = board.post(ROOM, "Mika", "one")
    second = board.post(ROOM, "Mika", "two")

    assert (first["id"], second["id"]) == ("n_aaaaaaaa", "n_bbbbbbbb")


def test_the_same_id_can_be_on_the_boards_of_two_rooms():
    board = Board(make_id=lambda: "n_aaaaaaaa")

    assert board.post(ROOM, "Mika", "here")["id"] == "n_aaaaaaaa"
    assert board.post(OTHER_ROOM, "Noor", "there")["id"] == "n_aaaaaaaa"


def test_notes_stay_in_the_order_in_which_they_were_written():
    board = Board()

    for number in range(5):
        board.post(ROOM, "Mika", f"note {number}")

    assert texts(board) == ["note 0", "note 1", "note 2", "note 3", "note 4"]


def test_two_rooms_have_two_boards():
    board = Board()

    board.post(ROOM, "Mika", "in the first room")
    board.post(OTHER_ROOM, "Noor", "in the second room")

    assert texts(board, ROOM) == ["in the first room"]
    assert texts(board, OTHER_ROOM) == ["in the second room"]
    assert texts(board, "a" * 32) == []


def test_two_people_of_one_name_can_both_write():
    # A name proves nothing: nothing stops two people from using one.
    board = Board()

    board.post(ROOM, "Mika", "from one Mika")
    board.post(ROOM, "Mika", "from the other")

    assert [note["name"] for note in board.notes(ROOM)] == ["Mika", "Mika"]


# --- The text ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("exam on Friday at nine", "exam on Friday at nine"),
        ("  back at three  ", "back at three"),
        ("a\tb", "a b"),
        ("first line\nsecond line", "first line second line"),
        ("windows\r\nline end", "windows line end"),
        ("\x00null\x1f and \x7fdelete\x9f", "null  and  delete"),
        ("x" * MAX_NOTE_LENGTH, "x" * MAX_NOTE_LENGTH),
        ("x" * (MAX_NOTE_LENGTH + 1), "x" * MAX_NOTE_LENGTH),
        ("  " + "x" * 100 + "  ", "x" * MAX_NOTE_LENGTH),
        # White space that the cut leaves at the end goes too.
        ("x" * (MAX_NOTE_LENGTH - 1) + " y", "x" * (MAX_NOTE_LENGTH - 1)),
        ("周五九点考试，别迟到", "周五九点考试，别迟到"),
        ("tea " + FACE + " break", "tea " + FACE + " break"),
        ("Tea With Jun", "Tea With Jun"),
        # 80 characters as Python counts them: an emoji is one.
        (FACE * (MAX_NOTE_LENGTH + 5), FACE * MAX_NOTE_LENGTH),
        # The neighbours of the two ranges of control characters stay.
        ("a~b" + chr(0xA0) + "c", "a~b" + chr(0xA0) + "c"),
        # White space at the ends is more than the plain space.
        (chr(0xA0) + "reading" + chr(0x3000), "reading"),
        # Markup is a text like any other: the page must show it as letters.
        ("<img src=x onerror=alert(1)>", "<img src=x onerror=alert(1)>"),
        ("y" * 5000, "y" * MAX_NOTE_LENGTH),
    ],
)
def test_a_note_is_cleaned_like_a_status_text_and_cut_to_80_characters(typed, kept):
    board = Board()

    assert board.post(ROOM, "Mika", typed)["text"] == kept
    assert texts(board) == [kept]


@pytest.mark.parametrize("typed", ["  a\tb\n", "\x00null\x9f", "x" * 50, "x" * 39 + " y", chr(0x3000) + "reading" + chr(0xA0)])
def test_the_cleaning_of_a_note_is_the_cleaning_of_a_status_text(typed):
    # One function cleans both, each with its own limit: with the limit of a
    # status text it gives what clean_status() gives.
    assert clean_text(typed, MAX_STATUS_LENGTH) == clean_status(typed)


def test_the_two_limits_of_a_note():
    # The page's field and its count of notes go by the same two numbers.
    assert (MAX_NOTES, MAX_NOTE_LENGTH) == (20, 80)


def test_the_page_knows_the_two_limits_of_a_note_as_the_server_keeps_them():
    # The page has the two numbers of its own: with them it says "the board is
    # full" before anything is sent, and lets no more letters into the field
    # than the server keeps. Nothing else ties them to the server's, so the
    # page's are read as text: the page is TypeScript. A type on a constant
    # and a comment at the line's end are still read.
    repository = Path(__file__).resolve().parents[2]
    page = (repository / "frontend" / "src" / "net" / "protocol.ts").read_text(encoding="utf-8")

    def in_the_page(name):
        found = re.search(rf"^export const {name}(?:: number)? = (\d+);[ \t]*(?://.*)?$", page, re.MULTILINE)
        assert found is not None, f"frontend/src/net/protocol.ts no longer says {name} in this form"
        return int(found.group(1))

    assert (in_the_page("MAX_NOTES"), in_the_page("MAX_NOTE_LENGTH")) == (MAX_NOTES, MAX_NOTE_LENGTH)


def test_the_two_limits_of_the_store():
    # A board that nobody visits is removed after 90 days, and the store
    # holds at most 2,000 boards: the other tests go by these two names,
    # whatever their numbers are.
    assert (KEEP_SECONDS, MAX_BOARDS) == (90 * 24 * 60 * 60, 2000)


@pytest.mark.parametrize("typed", ["", "   ", "\n\n\n", " \t\r\n ", "\x00\x1f\x7f\x9f", chr(0xA0) + chr(0x3000)])
def test_a_note_with_nothing_left_after_cleaning_is_empty_and_not_kept(typed):
    store = WatchedStore()
    board = Board(store)

    assert board.post(ROOM, "Mika", typed) == EMPTY

    assert board.notes(ROOM) == []
    assert store.writes == []


def test_a_name_is_kept_as_the_room_has_it():
    # Rooms checked the name, so the board takes it as it is, in any script.
    board = Board()
    name = FACE * MAX_NAME_LENGTH

    assert board.post(ROOM, name, "hello")["name"] == name
    assert board.post(ROOM, "小明", "你好")["name"] == "小明"


# --- A full board --------------------------------------------------------------


def fill(board: Board, room_id: str = ROOM) -> list[dict]:
    """Put as many notes on a board as it holds, and return them."""
    return [board.post(room_id, "Mika", f"note {number}") for number in range(MAX_NOTES)]


def test_the_21st_note_is_refused_and_nothing_changes():
    board = Board()
    notes = fill(board)

    assert board.post(ROOM, "Noor", "one more") == FULL

    assert board.notes(ROOM) == notes


def test_a_full_board_has_room_again_once_a_note_is_erased():
    board = Board()
    notes = fill(board)

    assert board.erase(ROOM, notes[0]["id"]) == ERASED
    assert board.post(ROOM, "Noor", "one more")["text"] == "one more"

    # The new note is the last one: no note takes an erased note's place.
    assert texts(board) == [f"note {number}" for number in range(1, MAX_NOTES)] + ["one more"]
    assert board.post(ROOM, "Noor", "and one more") == FULL


def test_a_full_board_does_not_fill_another_room():
    board = Board()
    fill(board)

    assert board.post(OTHER_ROOM, "Noor", "hello")["text"] == "hello"


def test_the_reasons_come_in_this_order_empty_full_unsaved():
    store = MemoryStore()
    board = Board(store)
    fill(board)
    for number in range(MAX_BOARDS):
        store.add(f"{number:032x}", Note("n_00000000", "Mika", "x", 0), 0)

    # A full board in a full store: the empty text is seen first...
    assert board.post(ROOM, "Noor", "   ") == EMPTY
    # ...then the full board...
    assert board.post(ROOM, "Noor", "one more") == FULL
    # ...and a new room, whose board is not full, meets the full store.
    assert board.post("a" * 32, "Noor", "one more") == UNSAVED
    assert board.post("a" * 32, "Noor", "   ") == EMPTY


# --- Erasing -------------------------------------------------------------------


def test_erasing_takes_the_note_off_the_board():
    board = Board()
    first = board.post(ROOM, "Mika", "one")
    second = board.post(ROOM, "Mika", "two")

    assert board.erase(ROOM, first["id"]) == ERASED

    assert board.notes(ROOM) == [second]


def test_a_note_that_is_not_on_the_board_is_gone():
    board = Board()
    note = board.post(ROOM, "Mika", "hello")

    assert board.erase(ROOM, "n_00000000") == GONE
    assert board.erase(ROOM, note["id"]) == ERASED
    # The same note again: someone else was faster.
    assert board.erase(ROOM, note["id"]) == GONE
    # And on a board that never had a note.
    assert board.erase("a" * 32, note["id"]) == GONE


def test_the_same_id_in_another_room_is_another_note():
    board = Board(make_id=lambda: "n_aaaaaaaa")
    board.post(ROOM, "Mika", "here")
    board.post(OTHER_ROOM, "Noor", "there")

    assert board.erase(OTHER_ROOM, "n_aaaaaaaa") == ERASED

    assert texts(board, ROOM) == ["here"]
    assert texts(board, OTHER_ROOM) == []


def test_erasing_asks_for_no_name_and_no_token():
    # Anyone in the room may erase any note. A rule such as "only the writer"
    # would need something here that says who asks.
    assert list(inspect.signature(Board.erase).parameters) == ["self", "room_id", "note_id"]


def test_erasing_the_last_note_leaves_no_board_in_the_store():
    store = MemoryStore()
    board = Board(store)
    note = board.post(ROOM, "Mika", "hello")
    assert store.count() == 1

    board.erase(ROOM, note["id"])

    assert (store.count(), store.seen(ROOM)) == (0, None)


@pytest.mark.parametrize("note_id", ["n_3f9a2c1b", "n_00000000", "n_ffffffff"])
def test_a_note_id_of_the_right_form_is_accepted(note_id):
    assert Board().erase(ROOM, note_id) == GONE


@pytest.mark.parametrize(
    "note_id",
    ["", "n_", "n_3f9a2c1", "n_3f9a2c1b0", "n_3F9A2C1B", "n_3f9a2c1g", "p_3f9a", "3f9a2c1b", " n_3f9a2c1b", "n_3f9a2c1b\n"],
    ids=["empty", "no hex", "7 hex", "9 hex", "capitals", "not hex", "a player id", "no n_", "a space before", "a line break after"],
)
def test_a_note_id_of_the_wrong_form_is_bad_input(note_id):
    board = Board()
    board.post(ROOM, "Mika", "hello")

    with pytest.raises(BadInput):
        board.erase(ROOM, note_id)

    assert texts(board) == ["hello"]


# --- The time ------------------------------------------------------------------


def test_the_boards_own_clock_is_the_time_of_day():
    # Rooms counts with time.monotonic, which starts anew with every process.
    # A note is read after a restart, so the board goes by the time of day.
    assert inspect.signature(Board.__init__).parameters["now"].default is time.time


def test_the_age_of_a_note_is_sent_in_whole_seconds_counted_now():
    clock = Clock()
    board = Board(now=clock)
    board.post(ROOM, "Mika", "hello")
    assert board.notes(ROOM)[0]["age"] == 0

    clock.now += 59.9
    assert board.notes(ROOM)[0]["age"] == 59

    clock.now += 86400.2
    assert board.notes(ROOM)[0]["age"] == 86460

    clock.now += 400 * DAY
    assert board.notes(ROOM)[0]["age"] == 86460 + 400 * DAY


def test_a_note_that_was_just_posted_has_no_age():
    # Also when the clock moves on while the note is written: the answer
    # holds the time at which the note was written.
    clock = Clock()

    def make_id():
        clock.now += 5
        return "n_3f9a2c1b"

    board = Board(now=clock, make_id=make_id)

    assert board.post(ROOM, "Mika", "hello")["age"] == 0
    assert board.notes(ROOM)[0]["age"] == 5


def test_a_clock_that_was_set_back_gives_no_negative_age_and_does_not_change_the_order():
    clock = Clock()
    board = Board(now=clock)
    board.post(ROOM, "Mika", "first")
    clock.now -= 3600
    board.post(ROOM, "Mika", "second")

    assert [(note["text"], note["age"]) for note in board.notes(ROOM)] == [("first", 0), ("second", 0)]

    clock.now += 3600
    assert [(note["text"], note["age"]) for note in board.notes(ROOM)] == [("first", 0), ("second", 3600)]


# --- Visits, and boards that nobody visits any more ---------------------------


def test_a_note_is_a_visit():
    clock = Clock()
    store = MemoryStore()
    board = Board(store, now=clock)

    board.post(ROOM, "Mika", "hello")
    clock.now += 5 * DAY
    board.post(ROOM, "Mika", "hello again")

    assert store.seen(ROOM) == int(clock.now)


def test_a_visit_is_written_at_most_once_a_day():
    clock = Clock()
    store = WatchedStore()
    board = Board(store, now=clock)
    board.post(ROOM, "Mika", "hello")
    written = store.seen(ROOM)
    board.visit(ROOM, [ROOM])  # the first join after a start also looks for old boards
    store.writes.clear()

    clock.now += DAY - 1
    for _ in range(10):
        board.visit(ROOM, [ROOM])
    assert store.writes == []
    assert store.seen(ROOM) == written

    clock.now += 1
    for _ in range(10):
        board.visit(ROOM, [ROOM])
    assert store.writes == ["touch", "sweep"]
    assert store.seen(ROOM) == written + DAY


def test_a_visit_to_a_room_without_notes_writes_nothing():
    # People who open the site and write nothing cost no row and no write.
    clock = Clock()
    store = WatchedStore()
    board = Board(store, now=clock)

    for _ in range(3):
        board.visit(ROOM, [ROOM])
        clock.now += 2 * DAY

    assert set(store.writes) == {"sweep"}  # which found nothing to remove
    assert (store.count(), store.seen(ROOM)) == (0, None)


def test_a_time_that_lies_ahead_is_put_right_by_the_next_visit():
    # A clock that was wrong when a note was written, and is right again.
    clock = Clock()
    store = MemoryStore()
    board = Board(store, now=clock)
    clock.now += 400 * DAY
    board.post(ROOM, "Mika", "written with a clock that ran ahead")
    clock.now -= 400 * DAY

    board.visit(ROOM, [ROOM])

    assert store.seen(ROOM) == int(clock.now)


def test_a_board_that_nobody_visited_for_90_days_is_removed():
    clock = Clock()
    board = Board(now=clock)
    board.post(ROOM, "Mika", "nobody comes back to this room")
    board.post(OTHER_ROOM, "Noor", "someone joins this room now and then")

    clock.now += KEEP_SECONDS
    board.visit(OTHER_ROOM, [OTHER_ROOM])  # ROOM was visited 90 days ago: it stays
    assert texts(board, ROOM) == ["nobody comes back to this room"]

    clock.now += DAY + 1
    board.visit(OTHER_ROOM, [OTHER_ROOM])  # more than 91 days now

    assert texts(board, ROOM) == []
    assert texts(board, OTHER_ROOM) == ["someone joins this room now and then"]


def test_a_board_is_kept_at_least_90_days_after_its_last_visit_and_goes_at_the_first_look_after_the_91st():
    # A visit is written down at most once a day, so the last one may be
    # missing in the store: the one here comes within a day of the note.
    # Old boards are therefore removed a day later than the store's time
    # says.
    clock = Clock()
    written = clock.now
    board = Board(now=clock)
    board.post(ROOM, "Mika", "see you all next term")
    clock.now = written + 0.99 * DAY
    board.visit(ROOM, [ROOM])  # the last visit: nobody comes after it

    # 90 days and a second after the note: 89 days after that visit.
    clock.now = written + KEEP_SECONDS + 1
    board.visit(OTHER_ROOM, [OTHER_ROOM])
    assert texts(board, ROOM) == ["see you all next term"]

    # Old boards are looked for at most once a day, at a join: the look of
    # day 90 was the last one, so the next comes a day after it, and the
    # board goes then, 91 days after the visit that the store has.
    clock.now = written + KEEP_SECONDS + DAY + 1
    board.visit(OTHER_ROOM, [OTHER_ROOM])
    assert texts(board, ROOM) == []


def test_a_join_is_a_visit_that_keeps_the_board_for_90_more_days():
    clock = Clock()
    board = Board(now=clock)
    board.post(ROOM, "Mika", "we meet here every month or so")

    for _ in range(12):
        clock.now += 60 * DAY
        board.visit(ROOM, [ROOM])
        board.visit(OTHER_ROOM, [OTHER_ROOM])  # others come and go meanwhile

    assert texts(board) == ["we meet here every month or so"]


def test_a_note_on_an_old_board_keeps_the_whole_board():
    clock = Clock()
    board = Board(now=clock)
    board.post(ROOM, "Mika", "old")
    clock.now += KEEP_SECONDS - 1
    board.post(ROOM, "Mika", "new")
    clock.now += 2 * DAY

    board.visit(OTHER_ROOM, [OTHER_ROOM])

    assert texts(board) == ["old", "new"]


def test_the_board_of_a_room_with_someone_in_it_is_never_removed():
    # A browser that vanished can keep its player in a room for as long as the
    # server runs, and a board must not go while its room shows on a screen.
    clock = Clock()
    board = Board(now=clock)
    board.post(ROOM, "Mika", "someone is still in this room")
    board.post(OTHER_ROOM, "Noor", "this room is empty")
    clock.now += KEEP_SECONDS + DAY + 1

    board.visit("a" * 32, [ROOM, "a" * 32])  # someone joins a third room

    assert texts(board, ROOM) == ["someone is still in this room"]
    assert texts(board, OTHER_ROOM) == []


def test_old_boards_are_looked_for_at_most_once_a_day_and_at_the_first_join():
    clock = Clock()
    store = WatchedStore()
    board = Board(store, now=clock)

    board.visit(ROOM, [ROOM])
    assert store.writes == ["sweep"]

    clock.now += DAY - 1
    board.visit(ROOM, [ROOM])
    board.visit(OTHER_ROOM, [ROOM, OTHER_ROOM])
    assert store.writes == ["sweep"]

    clock.now += 1
    board.visit(OTHER_ROOM, [ROOM, OTHER_ROOM])
    board.visit(ROOM, [ROOM, OTHER_ROOM])
    assert store.writes == ["sweep", "sweep"]


def test_a_clock_that_was_set_back_removes_nothing():
    clock = Clock()
    board = Board(now=clock)
    board.post(ROOM, "Mika", "hello")
    clock.now -= 400 * DAY

    board.visit(OTHER_ROOM, [OTHER_ROOM])

    assert texts(board) == ["hello"]


# --- The store's limit, and a store in trouble --------------------------------


def full_store() -> MemoryStore:
    """A store that holds as many boards as it may, each with one note."""
    store = MemoryStore()
    for number in range(MAX_BOARDS):
        store.add(f"{number:032x}", Note("n_00000000", "Mika", "x", 0), 0)
    return store


def test_a_full_store_refuses_the_first_note_of_a_new_room():
    store = full_store()
    board = Board(store)

    assert board.post(ROOM, "Mika", "a new board") == UNSAVED

    assert (store.count(), store.notes(ROOM)) == (MAX_BOARDS, [])


def test_a_board_that_is_there_still_takes_notes_in_a_full_store():
    store = full_store()
    board = Board(store)
    room_id = f"{5:032x}"

    assert board.post(room_id, "Mika", "one more on a board that is there")["text"].startswith("one more")
    assert len(store.notes(room_id)) == 2


def test_a_full_store_has_room_again_once_a_board_is_empty():
    store = full_store()
    board = Board(store)

    assert board.erase(f"{5:032x}", "n_00000000") == ERASED

    assert board.post(ROOM, "Mika", "a new board")["text"] == "a new board"
    assert board.post(OTHER_ROOM, "Mika", "and one too many") == UNSAVED


def test_a_store_in_trouble_refuses_notes_and_nothing_raises(log_lines):
    board = Board(BrokenStore(), make_id=lambda: "n_3f9a2c1b")

    assert board.notes(ROOM) == []
    assert board.post(ROOM, "Mika", "hello") == UNSAVED
    assert board.erase(ROOM, "n_3f9a2c1b") == UNSAVED
    board.visit(ROOM, [ROOM])
    # What needs no store is still answered as ever.
    assert board.post(ROOM, "Mika", "   ") == EMPTY
    with pytest.raises(BadInput):
        board.erase(ROOM, "not an id")
    # Each kind of trouble has its line in the log, with the store's own
    # words. No line holds anybody else's: no note, no writer's name, no
    # note's id and no room's id.
    assert log_lines == [NOT_READ, NOT_SAVED, NOT_ERASED, NOT_KEPT]
    for line in log_lines:
        assert not any(word in line for word in (ROOM, "Mika", "hello", "n_3f9a2c1b"))


def test_a_store_in_trouble_is_not_asked_for_old_boards_at_every_join():
    calls = []

    class CountingBrokenStore(BrokenStore):
        def sweep(self, before, keep):
            calls.append("sweep")
            raise StoreError("the disk is in trouble")

        def seen(self, room_id):
            return None

    clock = Clock()
    board = Board(CountingBrokenStore(), now=clock)

    for _ in range(5):
        board.visit(ROOM, [ROOM])
    assert calls == ["sweep"]

    clock.now += DAY
    board.visit(ROOM, [ROOM])
    assert calls == ["sweep", "sweep"]


# --- Trouble in the log: one line a minute for each kind -----------------------
#
# A store in trouble fails at every message, and a full one refuses every new
# room. A script sends messages as fast as it likes, so a line for each of
# them would leave nothing else in the server's log.


class Ticks:
    """A clock that never jumps, set by hand: seconds, like time.monotonic on a computer that has just started."""

    def __init__(self) -> None:
        self.now = 5.0

    def __call__(self) -> float:
        return self.now


STORE_IS_FULL = "WARNING board: the store holds 2000 boards, so a room's first note was refused"
NOT_READ = "WARNING board: a board could not be read, so it is sent empty (the disk is in trouble)"
NOT_SAVED = "WARNING board: a note was not saved (the disk is in trouble)"
NOT_ERASED = "WARNING board: a note was not erased (the disk is in trouble)"
NOT_KEPT = "WARNING board: a visit was not kept (the disk is in trouble)"


def test_the_clock_for_the_lines_of_trouble_is_one_that_never_jumps():
    # The time of day can be set: set back by an hour, it would keep the
    # log silent for that hour.
    assert inspect.signature(Board.__init__).parameters["clock"].default is time.monotonic


def test_a_thousand_notes_that_a_full_store_refuses_write_one_line(log_lines):
    ticks = Ticks()
    board = Board(full_store(), clock=ticks)

    for _ in range(1000):
        assert board.post(ROOM, "Mika", "a new board") == UNSAVED

    # The first refusal is written at once: this line is the owner's only
    # sign that the store is full.
    assert log_lines == [STORE_IS_FULL]


def test_a_minute_later_the_next_line_of_trouble_says_how_many_were_left_out(log_lines):
    ticks = Ticks()
    board = Board(full_store(), clock=ticks)
    for _ in range(1000):
        board.post(ROOM, "Mika", "a new board")

    ticks.now += 59.9
    board.post(ROOM, "Mika", "a new board")
    assert log_lines == [STORE_IS_FULL]

    ticks.now += 0.1
    board.post(ROOM, "Mika", "a new board")
    assert log_lines == [STORE_IS_FULL, STORE_IS_FULL + " (and 1000 more since the last such line)"]

    # The count starts anew with every line, and so does the minute.
    board.post(ROOM, "Mika", "a new board")
    ticks.now += 59.9
    board.post(ROOM, "Mika", "a new board")
    assert len(log_lines) == 2
    ticks.now += 0.1
    board.post(ROOM, "Mika", "a new board")
    assert log_lines[2:] == [STORE_IS_FULL + " (and 2 more since the last such line)"]

    # After a quiet minute a line stands alone again.
    ticks.now += 60
    board.post(ROOM, "Mika", "a new board")
    assert log_lines[3:] == [STORE_IS_FULL]


def test_the_kinds_of_trouble_do_not_share_their_minute(log_lines):
    ticks = Ticks()
    board = Board(BrokenStore(), clock=ticks)

    # Each kind's first line is written at once, also within one second...
    for _ in range(3):
        board.notes(ROOM)
        board.post(ROOM, "Mika", "hello")
        board.erase(ROOM, "n_3f9a2c1b")
        board.visit(ROOM, [ROOM])
    assert log_lines == [NOT_READ, NOT_SAVED, NOT_ERASED, NOT_KEPT]

    # ...and each kind counts what its own lines left out.
    board.post(ROOM, "Mika", "hello")
    ticks.now += 60
    board.post(ROOM, "Mika", "hello")
    board.erase(ROOM, "n_3f9a2c1b")
    assert log_lines[4:] == [
        NOT_SAVED + " (and 3 more since the last such line)",
        NOT_ERASED + " (and 2 more since the last such line)",
    ]


def test_a_kind_of_trouble_counts_its_minute_from_its_own_last_line(log_lines, monkeypatch):
    def fail(*args):
        raise StoreError("the disk is in trouble")

    ticks = Ticks()
    store = full_store()
    board = Board(store, clock=ticks)
    there = f"{5:032x}"  # a room whose board is in the store

    board.post(ROOM, "Mika", "a new board")
    # Half a minute later another kind of trouble comes, and is written at once.
    ticks.now += 30
    monkeypatch.setattr(store, "add", fail)
    board.post(there, "Mika", "one more")
    assert log_lines == [STORE_IS_FULL, NOT_SAVED]

    # The minute of the first kind is over now, and that of the second is not.
    ticks.now += 30
    board.post(ROOM, "Mika", "a new board")
    board.post(there, "Mika", "one more")
    assert log_lines[2:] == [STORE_IS_FULL]

    ticks.now += 30
    board.post(there, "Mika", "one more")
    assert log_lines[3:] == [NOT_SAVED + " (and 1 more since the last such line)"]
