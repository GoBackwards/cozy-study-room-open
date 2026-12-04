"""The server's counts: the rules (app/stats.py), their file (app/store.py) and /stats (app/main.py).

The first part needs no network and no disk. The second writes a file in a
folder that pytest makes and removes. The third talks to the app through
Starlette's TestClient, by the two rules at the top of test_ws_api.py: one
client used as "with TestClient(...)", and no waiting for a message that
should not come.
"""

import json
import threading
import time
from datetime import datetime, timezone

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from app import stats as stats_module
from app import store as store_module
from app.board import Board
from app.main import create_app
from app.rooms import MAX_PLAYERS
from app.stats import KEEP_DAYS, Stats
from app.store import COUNTS_ENDING, CountsFile, MemoryStore, open_counts, open_store

ROOM = "0123456789abcdef0123456789abcdef"
OTHER_ROOM = "fedcba9876543210fedcba9876543210"
MIKAS_TOKEN = "11111111111111111111111111111111"
NOORS_TOKEN = "22222222222222222222222222222222"

DAY = 24 * 60 * 60

# How many seconds a test waits for the file before it gives up.
PATIENCE = 5


def seconds(day: str, hour: int = 12) -> float:
    """A moment of a day of UTC, as the time of day counts it."""
    return datetime.fromisoformat(f"{day}T{hour:02d}:00:00").replace(tzinfo=timezone.utc).timestamp()


class TimeOfDay:
    """The time of day, set by hand. It stands still unless a test moves it."""

    def __init__(self, day: str = "2026-12-04") -> None:
        self.now = seconds(day)

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def time_of_day():
    return TimeOfDay()


def figures(rooms_opened=0, people_entered=0, peak_people=0, peak_rooms=0):
    return {
        "rooms_opened": rooms_opened,
        "people_entered": people_entered,
        "peak_people": peak_people,
        "peak_rooms": peak_rooms,
    }


def logged(lines: list[str], *words: str) -> bool:
    """Whether one line of the log (the fixture log_lines of conftest.py) holds all of these words."""
    return any(all(word in line for word in words) for line in lines)


# --- The rules -------------------------------------------------------------------


def test_a_new_server_has_counted_nothing(time_of_day):
    stats = Stats(now=time_of_day)

    assert stats.report() == {
        "now": {"people": 0, "rooms": 0},
        "today": {"day": "2026-12-04", **figures()},
        "days": [],
        "since_start": {"started_at": "2026-12-04T12:00:00Z", **figures()},
    }


def test_people_and_rooms_are_counted_as_they_come(time_of_day):
    stats = Stats(now=time_of_day)

    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    stats.entered(ROOM, NOORS_TOKEN, False, 2, 1)
    stats.entered(OTHER_ROOM, MIKAS_TOKEN, True, 3, 2)

    report = stats.report()
    assert report["now"] == {"people": 3, "rooms": 2}
    assert report["today"] == {"day": "2026-12-04", **figures(2, 3, 3, 2)}
    assert report["since_start"] == {"started_at": "2026-12-04T12:00:00Z", **figures(2, 3, 3, 2)}


def test_a_peak_stays_when_people_leave(time_of_day):
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    stats.entered(OTHER_ROOM, NOORS_TOKEN, True, 2, 2)

    stats.left(1, 1)
    stats.left(0, 0)

    report = stats.report()
    assert report["now"] == {"people": 0, "rooms": 0}
    assert report["today"] == {"day": "2026-12-04", **figures(2, 2, 2, 2)}


def test_a_page_that_comes_back_after_it_was_taken_out_is_not_a_second_person(time_of_day):
    # A laptop that slept: the server took the player out, the room was
    # forgotten, and the page joins again with the token of its first join.
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    stats.left(0, 0)

    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)

    assert stats.report()["today"] == {"day": "2026-12-04", **figures(1, 1, 1, 1)}


def test_the_same_token_in_another_room_is_another_entry(time_of_day):
    # A page's token goes with it into no other room, but nothing stops a
    # script: a token counts once for each room.
    stats = Stats(now=time_of_day)

    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    stats.entered(OTHER_ROOM, MIKAS_TOKEN, True, 2, 2)

    assert stats.report()["today"]["people_entered"] == 2


def test_a_join_without_a_token_is_always_counted(time_of_day):
    stats = Stats(now=time_of_day)

    stats.entered(ROOM, "", True, 1, 1)
    stats.left(0, 0)
    stats.entered(ROOM, "", True, 1, 1)

    # Two entries, and still one room: the room is known by its id.
    assert stats.report()["today"] == {"day": "2026-12-04", **figures(1, 2, 1, 1)}


def test_a_room_that_fills_again_after_everyone_left_is_opened_once_a_day(time_of_day):
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    stats.left(0, 0)

    stats.entered(ROOM, NOORS_TOKEN, True, 1, 1)

    assert stats.report()["today"] == {"day": "2026-12-04", **figures(1, 2, 1, 1)}


def test_beyond_what_is_remembered_a_page_that_comes_back_is_counted_again(time_of_day, monkeypatch):
    monkeypatch.setattr(stats_module, "MAX_REMEMBERED", 1)
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    stats.entered(OTHER_ROOM, NOORS_TOKEN, True, 2, 2)  # no room left to remember this one
    stats.left(1, 1)

    stats.entered(ROOM, MIKAS_TOKEN, False, 2, 1)
    stats.entered(OTHER_ROOM, NOORS_TOKEN, True, 3, 2)

    assert stats.report()["today"] == {"day": "2026-12-04", **figures(3, 3, 3, 2)}


def test_a_new_day_starts_with_whoever_is_still_connected(time_of_day):
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    stats.entered(ROOM, NOORS_TOKEN, False, 2, 1)
    stats.left(1, 1)

    time_of_day.now += DAY

    # Nobody did anything today, and one person has been in a room all day.
    report = stats.report()
    assert report["today"] == {"day": "2026-12-05", **figures(0, 0, 1, 1)}
    assert report["days"] == [{"day": "2026-12-04", **figures(1, 2, 2, 1)}]
    # What the server has seen since its start does not begin again.
    assert report["since_start"] == {"started_at": "2026-12-04T12:00:00Z", **figures(1, 2, 2, 1)}


def test_the_days_in_which_nothing_happened_are_there_too(time_of_day):
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)

    time_of_day.now += 3 * DAY
    stats.left(0, 0)

    report = stats.report()
    # Mika stayed until the fourth day, so each day in between had one person.
    assert report["today"] == {"day": "2026-12-07", **figures(0, 0, 1, 1)}
    assert report["days"] == [
        {"day": "2026-12-06", **figures(0, 0, 1, 1)},
        {"day": "2026-12-05", **figures(0, 0, 1, 1)},
        {"day": "2026-12-04", **figures(1, 1, 1, 1)},
    ]


def test_the_day_is_a_day_of_utc(time_of_day):
    time_of_day.now = seconds("2026-12-04", hour=23) + 59 * 60
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)

    time_of_day.now += 60
    stats.entered(ROOM, NOORS_TOKEN, False, 2, 1)

    report = stats.report()
    assert report["today"] == {"day": "2026-12-05", **figures(0, 1, 2, 1)}
    assert report["days"] == [{"day": "2026-12-04", **figures(1, 1, 1, 1)}]


def test_on_a_new_day_a_page_that_comes_back_is_that_days_person(time_of_day):
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    stats.left(0, 0)

    time_of_day.now += DAY
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)

    assert stats.report()["today"] == {"day": "2026-12-05", **figures(1, 1, 1, 1)}


def test_a_clock_that_is_set_back_starts_no_day(time_of_day):
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)

    time_of_day.now -= 2 * DAY
    stats.entered(ROOM, NOORS_TOKEN, False, 2, 1)

    report = stats.report()
    assert report["today"] == {"day": "2026-12-04", **figures(1, 2, 2, 1)}
    assert report["days"] == []


def test_ninety_days_are_kept(time_of_day):
    stats = Stats(now=time_of_day)
    for _ in range(KEEP_DAYS + 9):
        stats.entered(ROOM, "", True, 1, 1)
        stats.left(0, 0)
        time_of_day.now += DAY

    report = stats.report()
    days = [report["today"]["day"]] + [day["day"] for day in report["days"]]
    assert len(days) == KEEP_DAYS == 90
    assert days[0] == "2027-03-13" and days[-1] == "2026-12-14"
    assert sorted(days, reverse=True) == days


def test_a_server_that_wakes_after_a_year_keeps_ninety_days_and_not_more(time_of_day):
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)

    time_of_day.now += 400 * DAY

    report = stats.report()
    assert len(report["days"]) == KEEP_DAYS - 1
    assert all(day == {"day": day["day"], **figures(0, 0, 1, 1)} for day in report["days"])


def test_what_is_saved_is_taken_up_again(time_of_day):
    first = Stats(now=time_of_day)
    first.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    first.entered(ROOM, NOORS_TOKEN, False, 2, 1)
    time_of_day.now += DAY
    first.entered(OTHER_ROOM, "", True, 3, 2)
    saved = first.to_save()

    assert saved == {
        "version": 1,
        "days": {"2026-12-04": figures(1, 2, 2, 1), "2026-12-05": figures(1, 1, 3, 2)},
    }
    # The server starts again, an hour later: nobody is connected, and the
    # day goes on from what the file holds.
    time_of_day.now += 3600
    second = Stats(now=time_of_day, saved=json.loads(json.dumps(saved)))
    second.entered(ROOM, MIKAS_TOKEN, True, 1, 1)

    report = second.report()
    assert report["now"] == {"people": 1, "rooms": 1}
    assert report["today"] == {"day": "2026-12-05", **figures(2, 2, 3, 2)}
    assert report["days"] == [{"day": "2026-12-04", **figures(1, 2, 2, 1)}]
    assert report["since_start"] == {"started_at": "2026-12-05T13:00:00Z", **figures(1, 1, 1, 1)}


def test_what_is_saved_holds_nothing_about_a_person(time_of_day):
    stats = Stats(now=time_of_day)
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)

    for text in (json.dumps(stats.to_save()), json.dumps(stats.report())):
        assert ROOM not in text and MIKAS_TOKEN not in text
        # Not their hashes either.
        assert str(hash(ROOM)) not in text and str(hash((ROOM, MIKAS_TOKEN))) not in text


def test_saved_days_that_are_too_old_are_forgotten_at_the_start(time_of_day):
    saved = {"version": 1, "days": {"2026-09-05": figures(9, 9, 9, 9), "2026-09-06": figures(1, 1, 1, 1)}}

    report = Stats(now=time_of_day, saved=saved).report()

    # 2026-09-06 is the 90th day, counted back from 2026-12-04.
    assert report["days"] == [{"day": "2026-09-06", **figures(1, 1, 1, 1)}]


@pytest.mark.parametrize(
    "saved",
    [
        None,
        [],
        "days",
        {},
        {"version": 1},
        {"version": 1, "days": []},
        {"version": 2, "days": {"2026-12-03": figures(1, 1, 1, 1)}},
        {"days": {"2026-12-03": figures(1, 1, 1, 1)}},
    ],
)
def test_a_file_of_another_form_counts_for_nothing(time_of_day, saved):
    assert Stats(now=time_of_day, saved=saved).report()["days"] == []


def test_only_the_days_of_the_right_form_are_taken(time_of_day):
    good = figures(1, 2, 3, 4)
    saved = {
        "version": 1,
        "days": {
            "2026-12-01": good,
            "2026-12-02": {**good, "something more": "is left out"},
            "yesterday": good,
            "2026-13-45": good,
            "2026-11-30": {**good, "peak_rooms": -1},
            "2026-11-29": {**good, "peak_rooms": 1.5},
            "2026-11-28": {**good, "peak_rooms": True},
            "2026-11-27": {**good, "peak_rooms": "4"},
            "2026-11-26": {"rooms_opened": 1},
            "2026-11-25": [1, 2, 3, 4],
            "2026-11-24": {**good, "peak_rooms": 2**60},
        },
    }

    report = Stats(now=time_of_day, saved=saved).report()

    assert report["days"] == [{"day": "2026-12-02", **good}, {"day": "2026-12-01", **good}]


def test_the_version_goes_up_only_when_something_to_save_changed(time_of_day):
    stats = Stats(now=time_of_day)
    assert stats.version == 0

    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    counted = stats.version
    assert counted > 0

    # Leaving, looking, and a page that comes back change nothing in the days.
    stats.left(0, 0)
    stats.report()
    stats.to_save()
    stats.entered(ROOM, MIKAS_TOKEN, True, 1, 1)
    assert stats.version == counted

    time_of_day.now += DAY
    stats.to_save()
    assert stats.version > counted


# --- The file --------------------------------------------------------------------


def test_the_counts_come_back_from_their_file(tmp_path, log_lines):
    file = CountsFile(tmp_path / "board.db.counts.json")
    counts = {"version": 1, "days": {"2026-12-04": figures(1, 2, 3, 4)}}

    assert file.write(counts) is True

    assert CountsFile(tmp_path / "board.db.counts.json").read() == counts
    # Nothing is left of the name under which it was written first.
    assert [entry.name for entry in tmp_path.iterdir()] == ["board.db.counts.json"]
    assert logged(log_lines, "INFO counts:", "are read from")


def test_a_file_that_is_not_there_yet_reads_as_nothing(tmp_path, log_lines):
    assert CountsFile(tmp_path / "board.db.counts.json").read() is None
    assert logged(log_lines, "INFO counts:", "not there yet")


@pytest.mark.parametrize(
    "content",
    [b"", b"{", b"\xff\xfe\x00", b"[" * 100_000],
    ids=["empty", "cut off", "not utf-8", "too deep"],
)
def test_a_file_that_is_no_json_reads_as_nothing_and_is_kept_under_another_name(tmp_path, log_lines, content):
    path = tmp_path / "board.db.counts.json"
    path.write_bytes(content)
    file = CountsFile(path)

    assert file.read() is None
    assert logged(log_lines, "WARNING counts:", "cannot be read", "It is kept as")
    # One bad read does not cost the days for good: the file is still there.
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["board.db.counts.json.unreadable"]
    assert (tmp_path / "board.db.counts.json.unreadable").read_bytes() == content

    assert file.write({"version": 1, "days": {}}) is True
    assert file.read() == {"version": 1, "days": {}}


def test_only_one_file_that_cannot_be_used_is_kept(tmp_path):
    path = tmp_path / "board.db.counts.json"
    file = CountsFile(path)
    for content in (b"the first", b"the second"):
        path.write_bytes(content)
        assert file.read() is None

    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["board.db.counts.json.unreadable"]
    assert (tmp_path / "board.db.counts.json.unreadable").read_bytes() == b"the second"


def test_a_file_that_cannot_be_moved_aside_is_written_over(tmp_path, log_lines, monkeypatch):
    path = tmp_path / "board.db.counts.json"
    path.write_bytes(b"{")
    file = CountsFile(path)
    real_replace = store_module.os.replace

    def replace(source, target):
        if str(target).endswith(".unreadable"):
            raise OSError("the move failed")
        real_replace(source, target)

    monkeypatch.setattr(store_module.os, "replace", replace)

    assert file.read() is None
    assert logged(log_lines, "WARNING counts:", "cannot be read", "The next save writes over it")
    assert file.write({"version": 1, "days": {}}) is True
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["board.db.counts.json"]


def test_a_file_that_is_too_big_is_not_read(tmp_path, log_lines, monkeypatch):
    monkeypatch.setattr(store_module, "MAX_COUNTS_BYTES", 10)
    path = tmp_path / "board.db.counts.json"
    path.write_text(json.dumps({"version": 1, "days": {}}), encoding="utf-8")

    assert CountsFile(path).read() is None
    assert logged(log_lines, "WARNING counts:", "too big")
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["board.db.counts.json.unreadable"]


def test_a_write_that_fails_says_so_once_and_the_next_good_one_says_so_too(tmp_path, log_lines):
    # The folder is missing: the disk went away.
    file = CountsFile(tmp_path / "no such disk" / "board.db.counts.json")

    assert file.write({"version": 1, "days": {}}) is False
    assert file.write({"version": 1, "days": {}}) is False

    assert [line for line in log_lines if "could not be saved" in line] == [log_lines[0]]
    assert log_lines[0].startswith("WARNING counts:")

    (tmp_path / "no such disk").mkdir()
    assert file.write({"version": 1, "days": {}}) is True
    assert logged(log_lines, "INFO counts:", "again")


def test_a_write_that_fails_leaves_the_old_file_whole(tmp_path, monkeypatch):
    path = tmp_path / "board.db.counts.json"
    file = CountsFile(path)
    old = {"version": 1, "days": {"2026-12-04": figures(1, 1, 1, 1)}}
    file.write(old)

    def no_move(source, target):
        raise OSError("the move failed")

    monkeypatch.setattr(store_module.os, "replace", no_move)
    assert file.write({"version": 1, "days": {}}) is False

    assert file.read() == old


def test_counts_that_json_cannot_write_are_a_write_that_failed(tmp_path, log_lines):
    # Not what stats.py gives. But "neither call raises" holds for every caller.
    file = CountsFile(tmp_path / "board.db.counts.json")

    assert file.write({"days": {1, 2}}) is False

    assert logged(log_lines, "WARNING counts:", "could not be saved")
    assert not file.path.exists()


def test_two_writes_at_once_take_turns(tmp_path):
    file = CountsFile(tmp_path / "board.db.counts.json")
    results = []

    def write(number):
        for _ in range(20):
            results.append(file.write({"version": 1, "days": {"2026-12-04": figures(number, number, number, number)}}))

    threads = [threading.Thread(target=write, args=(number,)) for number in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results == [True] * 80
    assert file.read()["version"] == 1


def test_the_counts_have_a_file_only_where_the_notes_have_one(tmp_path, log_lines):
    board = tmp_path / "board.db"
    store = open_store(str(board))
    try:
        counts = open_counts(store, str(board))
        assert counts.path == tmp_path / ("board.db" + COUNTS_ENDING)
        # Opening makes nothing: the file is there after the first save.
        assert not counts.path.exists()
    finally:
        store.close()

    assert open_counts(MemoryStore(), None) is None
    # BOARD_DB names a file that the server cannot use, so the notes live in
    # memory: the counts do too.
    assert open_counts(open_store(str(tmp_path / "no such disk" / "board.db")), str(tmp_path / "no such disk" / "board.db")) is None
    assert logged(log_lines, "INFO counts:", "start at nothing with every start")


def test_the_file_of_the_counts_does_not_trouble_the_boards_file(tmp_path):
    # The counts are no table in the board's file: a server from before
    # them, which leaves alone a file with a table that it does not know,
    # finds the board's file as it always was.
    board = tmp_path / "board.db"
    store = open_store(str(board))
    open_counts(store, str(board)).write({"version": 1, "days": {}})
    store.close()

    again = open_store(str(board))
    try:
        assert again.kind == "file"
        tables = again._read("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        assert tables == [("boards",), ("notes",)]
    finally:
        again.close()


# --- /stats ----------------------------------------------------------------------


def connect(client, room_id=ROOM):
    return client.websocket_connect(f"/ws/rooms/{room_id}")


def join(socket, name, token=None):
    """Join the room and return the welcome."""
    message = {"type": "join", "name": name, "x": 320, "y": 280}
    socket.send_json(message if token is None else {**message, "token": token})
    welcome = socket.receive_json()
    assert welcome["type"] == "welcome"
    return welcome


def leave(socket):
    """Say goodbye, and wait until the server has taken the player out: it closes the socket after that."""
    socket.send_json({"type": "leave"})
    with pytest.raises(WebSocketDisconnect):
        socket.receive_json()


@pytest.fixture
def client(time_of_day):
    with TestClient(create_app(time_of_day=time_of_day)) as client:
        yield client


def test_stats_of_a_server_that_nobody_has_visited(client):
    answer = client.get("/stats")

    assert answer.status_code == 200
    assert answer.json() == {
        "now": {"people": 0, "rooms": 0},
        "today": {"day": "2026-12-04", **figures()},
        "days": [],
        "since_start": {"started_at": "2026-12-04T12:00:00Z", **figures()},
        "kept": "memory",
    }


def test_stats_answer_with_json(client):
    # main.py writes the answer itself, so it says itself what it is.
    answer = client.get("/stats")

    assert answer.headers["content-type"] == "application/json"
    assert answer.json()["kept"] == "memory"


def test_stats_count_who_is_here_and_who_was(client):
    with connect(client) as mika, connect(client) as noor, connect(client, OTHER_ROOM) as ada:
        join(mika, "Mika", MIKAS_TOKEN)
        join(noor, "Noor", NOORS_TOKEN)
        join(ada, "Ada")

        stats = client.get("/stats").json()
        assert stats["now"] == {"people": 3, "rooms": 2}
        assert stats["today"] == {"day": "2026-12-04", **figures(2, 3, 3, 2)}

        leave(ada)
        leave(noor)

        stats = client.get("/stats").json()
        assert stats["now"] == {"people": 1, "rooms": 1}
        assert stats["today"] == {"day": "2026-12-04", **figures(2, 3, 3, 2)}
        assert stats["since_start"] == {"started_at": "2026-12-04T12:00:00Z", **figures(2, 3, 3, 2)}


def test_stats_name_nobody(client):
    with connect(client) as mika:
        join(mika, "Mika Unmistakable", MIKAS_TOKEN)
        mika.send_json({"type": "set_status", "status": "a status text"})
        assert mika.receive_json()["type"] == "player_status"

        text = client.get("/stats").text

    for secret in (ROOM, MIKAS_TOKEN, "Mika", "status text", "p_"):
        assert secret not in text


def test_a_page_that_takes_its_old_place_is_not_counted_again(client):
    with connect(client) as old, connect(client) as noor, connect(client) as new:
        join(old, "Mika", MIKAS_TOKEN)
        join(noor, "Noor", NOORS_TOKEN)

        join(new, "Mika", MIKAS_TOKEN)

        stats = client.get("/stats").json()
        assert stats["now"] == {"people": 2, "rooms": 1}
        assert stats["today"] == {"day": "2026-12-04", **figures(1, 2, 2, 1)}


def test_a_page_that_takes_its_old_place_alone_in_a_room_opens_no_room(client):
    with connect(client) as old, connect(client) as new:
        join(old, "Mika", MIKAS_TOKEN)

        join(new, "Mika", MIKAS_TOKEN)

        stats = client.get("/stats").json()
        assert stats["now"] == {"people": 1, "rooms": 1}
        assert stats["today"] == {"day": "2026-12-04", **figures(1, 1, 1, 1)}


def test_a_page_that_comes_back_after_it_left_is_not_counted_again(client):
    with connect(client) as first:
        join(first, "Mika", MIKAS_TOKEN)
        leave(first)
    assert client.get("/stats").json()["now"] == {"people": 0, "rooms": 0}

    with connect(client) as second:
        join(second, "Mika", MIKAS_TOKEN)

        stats = client.get("/stats").json()
        assert stats["now"] == {"people": 1, "rooms": 1}
        assert stats["today"] == {"day": "2026-12-04", **figures(1, 1, 1, 1)}


def test_a_join_that_is_refused_is_not_counted(client):
    with connect(client) as nameless:
        nameless.send_json({"type": "join", "name": "", "x": 320, "y": 280})
        assert nameless.receive_json() == {"type": "error", "code": "bad_message"}
    with connect(client, "not a room id") as lost:
        lost.send_json({"type": "join", "name": "Mika", "x": 320, "y": 280})
        assert lost.receive_json() == {"type": "error", "code": "bad_message"}
    with connect(client) as silent:
        silent.send_json({"type": "ping"})
        assert silent.receive_json() == {"type": "error", "code": "bad_message"}

    stats = client.get("/stats").json()
    assert stats["now"] == {"people": 0, "rooms": 0}
    assert stats["today"] == {"day": "2026-12-04", **figures()}


def test_the_join_that_a_full_room_refuses_is_not_counted(client):
    sockets = [connect(client) for _ in range(MAX_PLAYERS + 1)]
    try:
        for number, socket in enumerate(sockets[:MAX_PLAYERS]):
            socket.__enter__()
            join(socket, f"Player {number}")
        late = sockets[MAX_PLAYERS].__enter__()
        late.send_json({"type": "join", "name": "Late", "x": 320, "y": 280})
        assert late.receive_json() == {"type": "error", "code": "room_full"}

        stats = client.get("/stats").json()
        assert stats["now"] == {"people": MAX_PLAYERS, "rooms": 1}
        assert stats["today"] == {"day": "2026-12-04", **figures(1, MAX_PLAYERS, MAX_PLAYERS, 1)}
    finally:
        for socket in sockets:
            socket.__exit__(None, None, None)


def test_stats_turn_to_a_new_day(client, time_of_day):
    with connect(client) as mika:
        join(mika, "Mika", MIKAS_TOKEN)
        time_of_day.now += DAY

        stats = client.get("/stats").json()

        assert stats["today"] == {"day": "2026-12-05", **figures(0, 0, 1, 1)}
        assert stats["days"] == [{"day": "2026-12-04", **figures(1, 1, 1, 1)}]


def test_a_count_that_fails_does_not_fail_the_join_or_the_leave(time_of_day, monkeypatch, log_lines):
    def broken(self, *what):
        raise RuntimeError("the counting broke")

    monkeypatch.setattr(Stats, "entered", broken)
    monkeypatch.setattr(Stats, "left", broken)
    with TestClient(create_app(time_of_day=time_of_day)) as client, connect(client) as mika, connect(client) as noor:
        mika_id = join(mika, "Mika")["you"]
        join(noor, "Noor")
        assert mika.receive_json()["type"] == "player_joined"

        leave(mika)

        assert noor.receive_json() == {"type": "player_left", "id": mika_id}
        assert client.get("/health").status_code == 200
    assert logged(log_lines, "ERROR counts:", "could not be counted")


def test_health_is_as_it_was(client):
    assert client.get("/health").json() == {"status": "ok", "service": "cozy-study-room-backend", "board": "memory"}


# --- /stats, with a file ---------------------------------------------------------


def file_app(tmp_path, time_of_day, **more):
    """An app with its notes and its counts in files, as the server's own app has them where BOARD_DB names a file."""
    board = tmp_path / "board.db"
    store = open_store(str(board))
    return create_app(board=Board(store), counts=open_counts(store, str(board)), time_of_day=time_of_day, **more)


def test_the_counts_are_saved_when_the_server_stops_and_are_there_when_it_has_started_again(tmp_path, time_of_day):
    with TestClient(file_app(tmp_path, time_of_day)) as client, connect(client) as mika, connect(client) as noor:
        join(mika, "Mika", MIKAS_TOKEN)
        join(noor, "Noor", NOORS_TOKEN)
        assert client.get("/stats").json()["kept"] == "file"
    # That server has stopped. The next day another one starts on the same files.
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["board.db", "board.db.counts.json"]
    time_of_day.now += DAY

    with TestClient(file_app(tmp_path, time_of_day)) as client, connect(client) as ada:
        join(ada, "Ada")

        stats = client.get("/stats").json()
        assert stats["now"] == {"people": 1, "rooms": 1}
        assert stats["today"] == {"day": "2026-12-05", **figures(1, 1, 1, 1)}
        assert stats["days"] == [{"day": "2026-12-04", **figures(1, 2, 2, 1)}]
        assert stats["since_start"] == {"started_at": "2026-12-05T12:00:00Z", **figures(1, 1, 1, 1)}


def test_the_file_of_the_counts_holds_the_days_and_nothing_else(tmp_path, time_of_day):
    with TestClient(file_app(tmp_path, time_of_day)) as client, connect(client) as mika:
        join(mika, "Mika", MIKAS_TOKEN)

    text = (tmp_path / "board.db.counts.json").read_text(encoding="utf-8")
    assert json.loads(text) == {"version": 1, "days": {"2026-12-04": figures(1, 1, 1, 1)}}


def test_a_server_that_counted_nothing_writes_no_file(tmp_path, time_of_day):
    with TestClient(file_app(tmp_path, time_of_day)) as client:
        assert client.get("/stats").json()["kept"] == "file"

    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["board.db"]


def test_the_counts_are_saved_while_the_server_runs(tmp_path, time_of_day):
    file = tmp_path / "board.db.counts.json"
    with TestClient(file_app(tmp_path, time_of_day, save_counts_every=0.01)) as client, connect(client) as mika:
        join(mika, "Mika", MIKAS_TOKEN)

        # The server is still running: a kill now would lose nothing of this.
        give_up = time.monotonic() + PATIENCE
        while not file.exists() and time.monotonic() < give_up:
            time.sleep(0.01)
        assert json.loads(file.read_text(encoding="utf-8"))["days"] == {"2026-12-04": figures(1, 1, 1, 1)}


def test_while_the_counts_cannot_be_saved_the_rooms_go_on_and_the_next_save_has_everything(tmp_path, time_of_day, monkeypatch, log_lines):
    file = tmp_path / "board.db.counts.json"
    real_replace = store_module.os.replace
    broken = True

    def replace(source, target):
        if broken:
            raise OSError("the disk is full")
        real_replace(source, target)

    monkeypatch.setattr(store_module.os, "replace", replace)
    with TestClient(file_app(tmp_path, time_of_day, save_counts_every=0.01)) as client, connect(client) as mika:
        join(mika, "Mika", MIKAS_TOKEN)
        give_up = time.monotonic() + PATIENCE
        while not logged(log_lines, "WARNING counts:", "could not be saved") and time.monotonic() < give_up:
            time.sleep(0.01)
        assert logged(log_lines, "WARNING counts:", "could not be saved")

        # The room goes on, and so does the counting.
        with connect(client) as noor:
            join(noor, "Noor", NOORS_TOKEN)
            assert mika.receive_json()["type"] == "player_joined"
            assert client.get("/stats").json()["today"] == {"day": "2026-12-04", **figures(1, 2, 2, 1)}
            assert not file.exists()

            broken = False
            give_up = time.monotonic() + PATIENCE
            while not file.exists() and time.monotonic() < give_up:
                time.sleep(0.01)
            assert json.loads(file.read_text(encoding="utf-8"))["days"] == {"2026-12-04": figures(1, 2, 2, 1)}
    # One line for the trouble, however often the save was tried.
    assert len([line for line in log_lines if "could not be saved" in line]) == 1


def test_a_file_of_counts_that_cannot_be_read_does_not_stop_the_server(tmp_path, time_of_day, log_lines):
    (tmp_path / "board.db.counts.json").write_text("not the counts", encoding="utf-8")

    with TestClient(file_app(tmp_path, time_of_day)) as client, connect(client) as mika:
        join(mika, "Mika", MIKAS_TOKEN)
        assert client.get("/stats").json()["today"] == {"day": "2026-12-04", **figures(1, 1, 1, 1)}

    assert logged(log_lines, "WARNING counts:", "cannot be read")
    saved = json.loads((tmp_path / "board.db.counts.json").read_text(encoding="utf-8"))
    assert saved["days"] == {"2026-12-04": figures(1, 1, 1, 1)}
    assert (tmp_path / "board.db.counts.json.unreadable").read_text(encoding="utf-8") == "not the counts"


@pytest.mark.parametrize(
    "content",
    [
        {"version": 2, "days": {"2026-12-03": {"rooms": 4}}},
        {"version": 1, "days": []},
        ["2026-12-03"],
    ],
    ids=["a later version", "days that are no days", "a list"],
)
def test_a_file_of_another_form_is_said_in_the_log_and_kept_under_another_name(tmp_path, time_of_day, log_lines, content):
    # A roll back from a later server finds that server's file: it could be
    # read, and holds no day for this one.
    (tmp_path / "board.db.counts.json").write_text(json.dumps(content), encoding="utf-8")

    with TestClient(file_app(tmp_path, time_of_day)) as client, connect(client) as mika:
        assert client.get("/stats").json()["days"] == []
        join(mika, "Mika", MIKAS_TOKEN)

    assert logged(log_lines, "WARNING counts:", "has another form", "It is kept as")
    assert json.loads((tmp_path / "board.db.counts.json.unreadable").read_text(encoding="utf-8")) == content
    saved = json.loads((tmp_path / "board.db.counts.json").read_text(encoding="utf-8"))
    assert saved == {"version": 1, "days": {"2026-12-04": figures(1, 1, 1, 1)}}


def test_a_file_whose_days_are_all_too_old_is_no_file_of_another_form(tmp_path, time_of_day, log_lines):
    old = {"version": 1, "days": {"2025-01-01": figures(1, 1, 1, 1)}}
    (tmp_path / "board.db.counts.json").write_text(json.dumps(old), encoding="utf-8")

    with TestClient(file_app(tmp_path, time_of_day)) as client:
        assert client.get("/stats").json()["days"] == []

    assert not logged(log_lines, "WARNING counts:")
    assert not (tmp_path / "board.db.counts.json.unreadable").exists()


def test_a_save_that_is_under_way_when_the_server_stops_does_not_come_after_the_last_one(tmp_path, time_of_day):
    # The first write is slow. While it is in its thread a second person
    # comes, and the server stops. The last save must be the last write: a
    # write that was cut off would go on beside it, and could put the first
    # person alone over both.
    app = file_app(tmp_path, time_of_day, save_counts_every=0.01)
    file = tmp_path / "board.db.counts.json"
    real_write = CountsFile.write
    order = []
    started = threading.Event()

    def slow_write(self, counts):
        number = len(order)
        order.append(counts["days"]["2026-12-04"]["people_entered"])
        if number == 0:
            started.set()
            time.sleep(0.3)
        return real_write(self, counts)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(CountsFile, "write", slow_write)
        with TestClient(app) as client, connect(client) as mika, connect(client) as noor:
            join(mika, "Mika", MIKAS_TOKEN)
            assert started.wait(PATIENCE)
            join(noor, "Noor", NOORS_TOKEN)

    assert order == [1, 2]
    assert json.loads(file.read_text(encoding="utf-8"))["days"] == {"2026-12-04": figures(1, 2, 2, 1)}
