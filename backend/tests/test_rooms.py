"""The rules of a room, tested without a network: rooms.py never touches a socket."""

import dataclasses
import inspect
import re
import struct
import time
from pathlib import Path

import pytest

from app.rooms import (
    ACTED,
    BUSY,
    GONE,
    KEPT,
    LOOKS,
    MAX_NAME_LENGTH,
    MAX_PLAYERS,
    MAX_STATUS_LENGTH,
    QUIET,
    REFUSED,
    SAT,
    SEATED,
    BadInput,
    Player,
    RoomFull,
    Rooms,
    clean_status,
)

ROOM = "0123456789abcdef0123456789abcdef"
OTHER_ROOM = "fedcba9876543210fedcba9876543210"

NOT_FINITE = [float("nan"), float("inf"), float("-inf")]


def fill(rooms: Rooms, room_id: str = ROOM) -> list:
    """Put as many players in a room as it holds, and return them."""
    return [rooms.join(room_id, f"Player {number}", 0, 0)[0] for number in range(MAX_PLAYERS)]


# --- Joining -----------------------------------------------------------------


def test_the_first_join_makes_a_player_with_a_server_made_id():
    player, others = Rooms().join(ROOM, "Mika", 320, 280)

    assert re.fullmatch(r"p_[0-9a-f]{4}", player.id)
    assert (player.name, player.x, player.y) == ("Mika", 320, 280)
    assert others == []


def test_a_player_is_sent_in_exactly_this_shape():
    rooms = Rooms(make_id=lambda: "p_3f9a")
    player, _ = rooms.join(ROOM, "Mika", 320, 280)

    assert rooms.as_message(player) == {
        "id": "p_3f9a",
        "name": "Mika",
        "x": 320,
        "y": 280,
        "station": None,
        "seated_for": 0,
        "status": "",
        "dnd": False,
        "look": None,
    }


def test_the_second_join_is_told_who_is_already_there():
    rooms = Rooms()
    first, _ = rooms.join(ROOM, "Mika", 320, 280)

    second, others = rooms.join(ROOM, "Noor", 100, 200)

    assert others == [first]
    assert second.id != first.id
    assert rooms.players(ROOM) == [first, second]


def test_an_id_that_is_taken_is_not_given_out_again():
    # The generator offers "p_aaaa" twice: the second player must not get it.
    ids = iter(["p_aaaa", "p_aaaa", "p_bbbb"])
    rooms = Rooms(make_id=lambda: next(ids))

    first, _ = rooms.join(ROOM, "Mika", 0, 0)
    second, _ = rooms.join(ROOM, "Noor", 0, 0)

    assert (first.id, second.id) == ("p_aaaa", "p_bbbb")


# --- Names -------------------------------------------------------------------


def test_spaces_around_a_name_are_trimmed():
    player, _ = Rooms().join(ROOM, "  Mika  ", 0, 0)

    assert player.name == "Mika"


@pytest.mark.parametrize(
    "name",
    ["x", "x" * MAX_NAME_LENGTH, "  " + "x" * MAX_NAME_LENGTH + "  "],
    ids=["1 character", "20 characters", "20 characters once trimmed"],
)
def test_a_name_of_1_to_20_characters_is_accepted(name):
    player, _ = Rooms().join(ROOM, name, 0, 0)

    assert player.name == name.strip()


@pytest.mark.parametrize(
    "name",
    ["", "   ", "x" * (MAX_NAME_LENGTH + 1)],
    ids=["empty", "only spaces", "21 characters"],
)
def test_a_name_that_is_empty_or_too_long_is_refused(name):
    rooms = Rooms()

    with pytest.raises(BadInput):
        rooms.join(ROOM, name, 0, 0)

    assert rooms.room_count() == 0  # a refused join leaves no empty room behind


# --- Positions ---------------------------------------------------------------


@pytest.mark.parametrize("bad", NOT_FINITE)
def test_join_refuses_a_position_that_is_not_finite(bad):
    rooms = Rooms()

    with pytest.raises(BadInput):
        rooms.join(ROOM, "Mika", bad, 0)
    with pytest.raises(BadInput):
        rooms.join(ROOM, "Mika", 0, bad)

    assert rooms.room_count() == 0


@pytest.mark.parametrize("bad", NOT_FINITE)
def test_move_refuses_a_position_that_is_not_finite(bad):
    rooms = Rooms()
    player, _ = rooms.join(ROOM, "Mika", 320, 280)

    with pytest.raises(BadInput):
        rooms.move(ROOM, player.id, bad, 0)
    with pytest.raises(BadInput):
        rooms.move(ROOM, player.id, 0, bad)

    assert (player.x, player.y) == (320, 280)  # still where they were


def test_a_later_joiner_is_told_where_a_player_moved_to():
    rooms = Rooms()
    first, _ = rooms.join(ROOM, "Mika", 320, 280)

    rooms.move(ROOM, first.id, 400, 150)
    _, others = rooms.join(ROOM, "Noor", 0, 0)

    assert [(other.id, other.x, other.y) for other in others] == [(first.id, 400, 150)]


def test_moving_someone_who_is_not_there_changes_nothing():
    rooms = Rooms()
    rooms.move(ROOM, "nobody", 1, 2)  # a room that does not exist
    assert rooms.room_count() == 0

    player, _ = rooms.join(ROOM, "Mika", 320, 280)
    rooms.move(ROOM, "nobody", 1, 2)  # a room that exists, but not this player
    assert rooms.players(ROOM) == [player]
    assert (player.x, player.y) == (320, 280)


# --- Room ids ----------------------------------------------------------------


@pytest.mark.parametrize(
    "room_id",
    ["", "abc", ROOM[:-1], ROOM + "0", ROOM.upper(), "g" * 32, ROOM + "\n"],
    ids=["empty", "short", "31 characters", "33 characters", "upper case", "not hex", "newline"],
)
def test_a_malformed_room_id_is_refused(room_id):
    rooms = Rooms()

    with pytest.raises(BadInput):
        rooms.join(room_id, "Mika", 0, 0)

    assert rooms.room_count() == 0


# --- A full room -------------------------------------------------------------


def test_the_ninth_player_is_refused_and_nothing_changes():
    rooms = Rooms()
    players = fill(rooms)

    with pytest.raises(RoomFull):
        rooms.join(ROOM, "One too many", 0, 0)

    assert rooms.players(ROOM) == players
    assert rooms.room_count() == 1


def test_a_full_room_has_space_again_once_someone_leaves():
    rooms = Rooms()
    players = fill(rooms)

    rooms.leave(ROOM, players[0].id)
    newcomer, others = rooms.join(ROOM, "Newcomer", 0, 0)

    assert others == players[1:]
    assert rooms.players(ROOM) == players[1:] + [newcomer]


def test_a_full_room_does_not_fill_another_room():
    rooms = Rooms()
    fill(rooms)

    player, others = rooms.join(OTHER_ROOM, "Mika", 0, 0)

    assert others == []
    assert rooms.players(OTHER_ROOM) == [player]


def test_the_input_is_checked_before_the_capacity():
    rooms = Rooms()
    fill(rooms)

    with pytest.raises(BadInput):  # not RoomFull
        rooms.join(ROOM, "", 0, 0)


# --- Leaving -----------------------------------------------------------------


def test_the_last_leave_deletes_the_room():
    rooms = Rooms()
    first, _ = rooms.join(ROOM, "Mika", 0, 0)
    second, _ = rooms.join(ROOM, "Noor", 0, 0)

    rooms.leave(ROOM, first.id)
    assert rooms.players(ROOM) == [second]
    assert rooms.room_count() == 1

    rooms.leave(ROOM, second.id)
    assert rooms.players(ROOM) == []
    assert rooms.room_count() == 0


def test_leaving_twice_is_harmless():
    rooms = Rooms()
    first, _ = rooms.join(ROOM, "Mika", 0, 0)
    second, _ = rooms.join(ROOM, "Noor", 0, 0)

    rooms.leave(ROOM, first.id)
    rooms.leave(ROOM, first.id)  # already gone, the room is still there
    assert rooms.players(ROOM) == [second]

    rooms.leave(ROOM, second.id)
    rooms.leave(ROOM, second.id)  # already gone, and so is the room
    assert rooms.room_count() == 0


def test_the_rooms_with_someone_in_them_are_known_by_their_ids():
    # The board asks: it never forgets the notes of such a room.
    rooms = Rooms()
    assert rooms.room_ids() == []

    mika, _ = rooms.join(ROOM, "Mika", 0, 0)
    rooms.join(ROOM, "Noor", 0, 0)
    rooms.join(OTHER_ROOM, "Kai", 0, 0)
    assert rooms.room_ids() == [ROOM, OTHER_ROOM]

    rooms.leave(ROOM, mika.id)
    assert rooms.room_ids() == [ROOM, OTHER_ROOM]  # Noor is still there


def test_a_players_name_is_told_as_the_room_keeps_it():
    # A note on the board carries its writer's name.
    rooms = Rooms(make_id=lambda: "p_aaaa")
    mika, _ = rooms.join(ROOM, "  Mika  ", 0, 0)

    assert rooms.name_of(ROOM, mika.id) == "Mika"
    assert rooms.name_of(ROOM, "p_bbbb") is None
    assert rooms.name_of(OTHER_ROOM, mika.id) is None

    rooms.leave(ROOM, mika.id)
    assert rooms.name_of(ROOM, mika.id) is None


# --- Seats -------------------------------------------------------------------


class Clock:
    """A clock that a test sets by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def two_players(rooms: Rooms) -> tuple:
    mika, _ = rooms.join(ROOM, "Mika", 320, 280)
    noor, _ = rooms.join(ROOM, "Noor", 100, 200)
    return mika, noor


def test_a_player_who_stands_gets_a_free_seat():
    rooms = Rooms()
    mika, _ = two_players(rooms)

    assert rooms.sit(ROOM, mika.id, "computer-1") == SAT
    assert mika.station == "computer-1"


def test_one_seat_holds_one_person():
    rooms = Rooms()
    mika, noor = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    assert rooms.sit(ROOM, noor.id, "computer-1") == REFUSED
    assert (mika.station, noor.station) == ("computer-1", None)


def test_two_people_can_sit_on_two_seats():
    rooms = Rooms()
    mika, noor = two_players(rooms)

    assert rooms.sit(ROOM, mika.id, "computer-1") == SAT
    assert rooms.sit(ROOM, noor.id, "computer-2") == SAT


def test_asking_for_the_seat_you_have_changes_nothing():
    clock = Clock()
    rooms = Rooms(clock=clock)
    mika, _ = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    clock.now += 60
    assert rooms.sit(ROOM, mika.id, "computer-1") == KEPT

    # The time went on counting from the first time, not from the second.
    assert rooms.as_message(mika)["seated_for"] == 60


def test_a_player_who_sits_must_stand_up_before_it_sits_down_elsewhere():
    rooms = Rooms()
    mika, _ = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    assert rooms.sit(ROOM, mika.id, "computer-2") == REFUSED
    assert mika.station == "computer-1"


def test_standing_up_frees_the_seat_and_stores_the_position():
    rooms = Rooms()
    mika, noor = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    assert rooms.stand(ROOM, mika.id, 140, 500) is True

    assert (mika.station, mika.x, mika.y) == (None, 140, 500)
    assert rooms.sit(ROOM, noor.id, "computer-1") == SAT


def test_standing_up_without_a_seat_is_a_move():
    rooms = Rooms()
    mika, _ = two_players(rooms)

    assert rooms.stand(ROOM, mika.id, 140, 500) is False
    assert (mika.x, mika.y) == (140, 500)


@pytest.mark.parametrize("bad", NOT_FINITE)
def test_stand_refuses_a_position_that_is_not_finite(bad):
    rooms = Rooms()
    mika, _ = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    with pytest.raises(BadInput):
        rooms.stand(ROOM, mika.id, bad, 0)
    with pytest.raises(BadInput):
        rooms.stand(ROOM, mika.id, 0, bad)

    assert mika.station == "computer-1"  # still sitting


def test_a_player_who_sits_does_not_move():
    rooms = Rooms()
    mika, _ = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    assert rooms.move(ROOM, mika.id, 999, 999) is False
    assert (mika.x, mika.y) == (320, 280)  # the position from before it sat down


def test_a_move_that_is_not_finite_is_bad_input_also_from_a_player_who_sits():
    rooms = Rooms()
    mika, _ = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    with pytest.raises(BadInput):
        rooms.move(ROOM, mika.id, float("nan"), 0)


def test_a_player_who_stands_moves():
    rooms = Rooms()
    mika, _ = two_players(rooms)

    assert rooms.move(ROOM, mika.id, 400, 150) is True
    assert (mika.x, mika.y) == (400, 150)


def test_leaving_frees_the_seat():
    rooms = Rooms()
    mika, noor = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    rooms.leave(ROOM, mika.id)

    assert rooms.sit(ROOM, noor.id, "computer-1") == SAT


def test_the_same_seat_name_in_another_room_is_another_seat():
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0)
    noor, _ = rooms.join(OTHER_ROOM, "Noor", 0, 0)

    assert rooms.sit(ROOM, mika.id, "computer-1") == SAT
    assert rooms.sit(OTHER_ROOM, noor.id, "computer-1") == SAT


def test_sitting_someone_who_is_not_there_is_refused():
    rooms = Rooms()
    two_players(rooms)

    assert rooms.sit(ROOM, "p_gone", "computer-1") == REFUSED
    assert rooms.stand(ROOM, "p_gone", 1, 2) is False


@pytest.mark.parametrize("station", ["a", "computer-1", "left-table-4", "0", "a" * 32])
def test_a_seat_name_of_the_right_form_is_accepted(station):
    rooms = Rooms()
    mika, _ = two_players(rooms)

    assert rooms.sit(ROOM, mika.id, station) == SAT


@pytest.mark.parametrize(
    "station",
    ["", "a" * 33, "Computer-1", "computer 1", "computer_1", "computer-1\n", "sofa-é", " sofa"],
    ids=["empty", "33 characters", "a capital", "a space", "an underscore", "a line break", "an accent", "a space in front"],
)
def test_a_seat_name_of_the_wrong_form_is_bad_input(station):
    rooms = Rooms()
    mika, _ = two_players(rooms)

    with pytest.raises(BadInput):
        rooms.sit(ROOM, mika.id, station)

    assert mika.station is None


def test_the_time_on_a_seat_is_sent_in_whole_seconds_counted_now():
    clock = Clock()
    rooms = Rooms(clock=clock)
    mika, _ = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")
    assert rooms.as_message(mika)["seated_for"] == 0

    clock.now += 59.9
    assert rooms.as_message(mika)["seated_for"] == 59

    clock.now += 660.2
    assert rooms.as_message(mika)["seated_for"] == 720


def test_a_player_who_stood_up_is_sent_without_a_seat_and_a_time():
    clock = Clock()
    rooms = Rooms(clock=clock)
    mika, _ = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")
    clock.now += 300

    rooms.stand(ROOM, mika.id, 140, 500)

    message = rooms.as_message(mika)
    assert (message["station"], message["seated_for"]) == (None, 0)


def test_sitting_down_again_starts_the_time_again():
    clock = Clock()
    rooms = Rooms(clock=clock)
    mika, _ = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")
    clock.now += 300
    rooms.stand(ROOM, mika.id, 140, 500)
    clock.now += 100

    rooms.sit(ROOM, mika.id, "computer-1")
    clock.now += 7

    assert rooms.as_message(mika)["seated_for"] == 7


# --- Status texts --------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("writing chapter 3", "writing chapter 3"),
        ("  reading  ", "reading"),
        ("", ""),
        ("   ", ""),
        ("a\tb", "a b"),
        ("first line\nsecond line", "first line second line"),
        ("windows\r\nline end", "windows line end"),
        ("\x00null\x1f and \x7fdelete\x9f", "null  and  delete"),
        ("\n\n\n", ""),
        ("x" * MAX_STATUS_LENGTH, "x" * MAX_STATUS_LENGTH),
        ("x" * (MAX_STATUS_LENGTH + 1), "x" * MAX_STATUS_LENGTH),
        ("  " + "x" * 50 + "  ", "x" * MAX_STATUS_LENGTH),
        ("x" * (MAX_STATUS_LENGTH - 1) + " y", "x" * (MAX_STATUS_LENGTH - 1)),
        ("\u8ad6\u6587\u3092\u66f8\u3044\u3066\u3044\u307e\u3059", "\u8ad6\u6587\u3092\u66f8\u3044\u3066\u3044\u307e\u3059"),
        ("tea \u2615 break", "tea \u2615 break"),
        ("Tea With Jun", "Tea With Jun"),
        # The neighbours of the two ranges of control characters stay.
        ("a~b\u00a0c", "a~b\u00a0c"),
        # White space at the ends is more than the plain space.
        ("\u00a0reading\u3000", "reading"),
        ("y" * 5000, "y" * MAX_STATUS_LENGTH),
    ],
)
def test_a_status_text_is_cleaned(typed, kept):
    assert clean_status(typed) == kept


def test_a_status_text_is_kept_cleaned_and_sent_with_the_player():
    rooms = Rooms()
    player, _ = rooms.join(ROOM, "Mika", 0, 0)

    assert rooms.set_status(ROOM, player.id, "  writing\tchapter 3 ") == "writing chapter 3"

    assert player.status == "writing chapter 3"
    assert rooms.as_message(player)["status"] == "writing chapter 3"


def test_a_very_long_status_text_is_cut_and_not_refused():
    rooms = Rooms()
    player, _ = rooms.join(ROOM, "Mika", 0, 0)

    assert rooms.set_status(ROOM, player.id, "y" * 5000) == "y" * MAX_STATUS_LENGTH


def test_an_empty_status_text_takes_the_old_one_away():
    rooms = Rooms()
    player, _ = rooms.join(ROOM, "Mika", 0, 0)
    rooms.set_status(ROOM, player.id, "reading")

    assert rooms.set_status(ROOM, player.id, "") == ""

    assert rooms.as_message(player)["status"] == ""


def test_a_status_text_stays_when_its_player_sits_down_stands_up_and_walks():
    rooms = Rooms()
    player, _ = rooms.join(ROOM, "Mika", 0, 0)
    rooms.set_status(ROOM, player.id, "reading")

    rooms.sit(ROOM, player.id, "red-sofa")
    rooms.stand(ROOM, player.id, 5, 5)
    rooms.move(ROOM, player.id, 6, 6)

    assert player.status == "reading"


def test_a_status_text_for_someone_who_is_not_here_is_nobodys():
    rooms = Rooms()

    assert rooms.set_status(ROOM, "p_0000", "hello") is None
    assert rooms.room_count() == 0


# --- Coming back ---------------------------------------------------------------

MIKAS_TOKEN = "11111111111111111111111111111111"
NOORS_TOKEN = "22222222222222222222222222222222"


def two_with_tokens(rooms: Rooms) -> tuple:
    mika, _ = rooms.join(ROOM, "Mika", 320, 280, MIKAS_TOKEN)
    noor, _ = rooms.join(ROOM, "Noor", 100, 200, NOORS_TOKEN)
    return mika, noor


def test_a_player_keeps_the_token_that_its_join_brought():
    rooms = Rooms()
    mika, noor = two_with_tokens(rooms)

    assert (mika.token, noor.token) == (MIKAS_TOKEN, NOORS_TOKEN)


@pytest.mark.parametrize(
    "token",
    [
        None,
        "",
        "1" * 31,
        "1" * 33,
        "A" * 32,
        "g" * 32,
        " " + "1" * 31,
        "1" * 32 + "\n",
        "\uff11" * 32,
    ],
    ids=[
        "none",
        "empty",
        "31 characters",
        "33 characters",
        "capitals",
        "not hex",
        "a space in front",
        "a line break at the end",
        "digits of another script",
    ],
)
def test_a_token_that_the_server_cannot_use_is_not_kept_and_not_refused(token):
    rooms = Rooms()

    player, _ = rooms.join(ROOM, "Mika", 0, 0, token)

    assert player.token == ""
    assert rooms.rejoin(ROOM, token, "Mika", 0, 0) is None
    assert rooms.players(ROOM) == [player]


def test_a_token_is_not_part_of_a_player_as_it_is_sent():
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0, MIKAS_TOKEN)

    assert MIKAS_TOKEN not in str(rooms.as_message(mika))


def test_coming_back_takes_over_the_seat_the_time_the_status_text_and_the_token():
    clock = Clock()
    rooms = Rooms(clock=clock)
    mika, noor = two_with_tokens(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")
    rooms.set_status(ROOM, mika.id, "reading")
    clock.now += 75

    new, others, old = rooms.rejoin(ROOM, MIKAS_TOKEN, " Mika again ", 5, 6)

    assert old is mika
    assert others == [noor]
    assert new.id != mika.id
    assert new.token == MIKAS_TOKEN
    assert rooms.as_message(new) == {
        "id": new.id,
        "name": "Mika again",
        "x": 5,
        "y": 6,
        "station": "computer-1",
        "seated_for": 75,
        "status": "reading",
        "dnd": False,
        "look": None,
    }
    assert rooms.players(ROOM) == [noor, new]


def test_the_seat_of_a_player_who_came_back_is_still_taken():
    rooms = Rooms()
    mika, noor = two_with_tokens(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")
    new, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0)

    assert rooms.sit(ROOM, noor.id, "computer-1") == REFUSED
    assert rooms.sit(ROOM, new.id, "computer-1") == KEPT

    rooms.stand(ROOM, new.id, 0, 0)
    assert rooms.sit(ROOM, noor.id, "computer-1") == SAT


def test_a_player_who_stood_comes_back_standing():
    rooms = Rooms()
    two_with_tokens(rooms)

    new, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 7, 8)

    message = rooms.as_message(new)
    assert (message["station"], message["seated_for"], message["status"]) == (None, 0, "")


def test_a_token_that_nobody_here_has_takes_nobodys_place():
    rooms = Rooms()
    mika, noor = two_with_tokens(rooms)

    assert rooms.rejoin(ROOM, "0" * 32, "Mika", 0, 0) is None
    # A token belongs to one room only.
    assert rooms.rejoin(OTHER_ROOM, MIKAS_TOKEN, "Mika", 0, 0) is None

    assert rooms.players(ROOM) == [mika, noor]
    assert rooms.room_count() == 1


def test_players_without_a_token_are_not_found_by_a_join_without_one():
    rooms = Rooms()
    mika, noor = two_players(rooms)

    assert (mika.token, noor.token) == ("", "")
    assert rooms.rejoin(ROOM, "", "Mika", 0, 0) is None
    assert rooms.rejoin(ROOM, None, "Mika", 0, 0) is None
    assert rooms.players(ROOM) == [mika, noor]


def test_coming_back_into_a_full_room_is_not_refused():
    rooms = Rooms()
    seven = [rooms.join(ROOM, f"Player {number}", 0, 0)[0] for number in range(MAX_PLAYERS - 1)]
    eighth, _ = rooms.join(ROOM, "Eighth", 0, 0, MIKAS_TOKEN)

    new, others, old = rooms.rejoin(ROOM, MIKAS_TOKEN, "Back", 0, 0)

    assert old is eighth
    assert others == seven
    assert len(rooms.players(ROOM)) == MAX_PLAYERS
    with pytest.raises(RoomFull):
        rooms.join(ROOM, "Ninth", 0, 0)


@pytest.mark.parametrize(
    ("room_id", "name", "x"),
    [
        (ROOM, "", 0),
        (ROOM, "x" * (MAX_NAME_LENGTH + 1), 0),
        (ROOM, "Mika", float("nan")),
        ("not a room", "Mika", 0),
    ],
    ids=["an empty name", "a long name", "a position that is not finite", "a bad room id"],
)
def test_coming_back_checks_what_it_brings_before_anything_changes(room_id, name, x):
    rooms = Rooms()
    mika, noor = two_with_tokens(rooms)

    with pytest.raises(BadInput):
        rooms.rejoin(room_id, MIKAS_TOKEN, name, x, 0)

    assert rooms.players(ROOM) == [mika, noor]


def test_the_id_of_a_player_who_came_back_is_never_the_old_one():
    ids = iter(["p_aaaa", "p_aaaa", "p_bbbb"])
    rooms = Rooms(make_id=lambda: next(ids))
    mika, _ = rooms.join(ROOM, "Mika", 0, 0, MIKAS_TOKEN)

    new, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0)

    assert (mika.id, new.id) == ("p_aaaa", "p_bbbb")


def test_a_page_whose_welcome_got_lost_comes_back_with_the_same_token():
    rooms = Rooms()
    mika, noor = two_with_tokens(rooms)
    first, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0)

    # The page never heard of "first". It joins once more with its token, and
    # finds the player that took the old one's place.
    second, others, old = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0)

    assert old is first
    assert others == [noor]
    assert second.token == MIKAS_TOKEN
    assert rooms.players(ROOM) == [noor, second]


def test_a_token_never_belongs_to_two_players_of_a_room():
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0, MIKAS_TOKEN)

    # main.py asks rejoin() first. If join() is called without that, the new
    # player gets no token.
    twin, _ = rooms.join(ROOM, "Twin", 0, 0, MIKAS_TOKEN)

    assert (mika.token, twin.token) == (MIKAS_TOKEN, "")
    # In another room the same token is another player's.
    elsewhere, _ = rooms.join(OTHER_ROOM, "Elsewhere", 0, 0, MIKAS_TOKEN)
    assert elsewhere.token == MIKAS_TOKEN


def test_coming_back_keeps_every_field_but_a_new_id_and_what_the_join_says():
    # A field that a later change adds to Player must be thought about here:
    # does a page that comes back keep it?
    clock = Clock()
    rooms = Rooms(clock=clock)
    mika, noor = two_with_tokens(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")
    rooms.set_status(ROOM, mika.id, "reading")

    new, _, old = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 5, 6)

    from_the_join = {"id", "name", "x", "y", "dnd", "look"}
    for field in dataclasses.fields(Player):
        if field.name not in from_the_join:
            assert getattr(new, field.name) == getattr(old, field.name), field.name


# --- Looks ---------------------------------------------------------------------
#
# A look is the number of the character that a player chose, from 0 to
# LOOKS - 1. A player without one gets the character that follows from its
# name, which every page works out by itself: the server never does.


def test_a_join_without_a_look_has_none():
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0)

    assert mika.look is None
    assert rooms.as_message(mika)["look"] is None


# The first look is 0, which must not be taken for "none".
@pytest.mark.parametrize("look", [0, 7, LOOKS - 1], ids=["the first", "one in the middle", "the last"])
def test_the_look_of_a_join_is_kept_and_sent_with_the_player(look):
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0, look=look)

    assert mika.look == look
    assert rooms.as_message(mika)["look"] == look


def test_there_are_twenty_looks_and_each_is_kept():
    assert LOOKS == 20
    rooms = Rooms()

    # A room of its own for each: one room does not hold twenty players.
    kept = [rooms.join(f"{look:032x}", "Mika", 0, 0, look=look)[0].look for look in range(LOOKS)]

    assert kept == list(range(LOOKS))


def test_the_page_and_the_art_count_as_many_looks_as_the_server():
    # Three numbers that nothing else ties together: the characters that
    # art/pack.py puts on the sheets, the looks that the page draws, and the
    # looks that the server keeps. The first two are read as text: the page
    # is TypeScript, and art/pack.py needs Pillow, which the backend does not
    # have. A type on the page's constant, a comment at a line's end and a
    # list over several lines are still read. The text of pack.py says only
    # how the list begins: what the sheets really hold is the next test's.
    repository = Path(__file__).resolve().parents[2]
    page = (repository / "frontend" / "src" / "net" / "protocol.ts").read_text(encoding="utf-8")
    art = (repository / "art" / "pack.py").read_text(encoding="utf-8")

    in_the_page = re.search(r"^export const LOOKS(?:: number)? = (\d+);[ \t]*(?://.*)?$", page, re.MULTILINE)
    in_the_art = re.search(r"^CHARACTERS = \[[^\]]+ in range\((\d+), (\d+)\)\s*\][ \t]*(?:#.*)?$", art, re.MULTILINE)

    assert in_the_page is not None, "frontend/src/net/protocol.ts no longer says LOOKS in this form"
    assert in_the_art is not None, "art/pack.py no longer makes CHARACTERS in this form"
    assert int(in_the_page.group(1)) == LOOKS
    assert int(in_the_art.group(2)) - int(in_the_art.group(1)) == LOOKS


def test_the_sheets_hold_one_character_for_each_look():
    # The pictures themselves: the three sheets that the page draws every
    # character from, as art/pack.py wrote them last. A character is a fixed
    # number of rows on each sheet, so a sheet's height says how many
    # characters it holds. The height stands in the first bytes of a PNG
    # file. How many rows a character has, and how high a row is, is read as
    # text from the page's code that cuts the sheets.
    repository = Path(__file__).resolve().parents[2]
    cutting = (repository / "frontend" / "src" / "entities" / "character.ts").read_text(encoding="utf-8")

    def said(pattern):
        found = re.search(pattern, cutting, re.MULTILINE)
        assert found is not None, f"frontend/src/entities/character.ts no longer says this: {pattern}"
        return found.group(1)

    row_height = int(said(r"^export const CHARACTER_FRAME\b[^;]*\bframeHeight: (\d+)"))
    seated_row_height = int(said(r"^export const SEATED_FRAME\b[^;]*\bframeHeight: (\d+)"))
    rows = len(re.findall(r"'[^']+'", said(r"^const POSES = \[([^\]]+)\]")))
    seated_rows = int(said(r"^const SEATED_ROWS(?:: number)? = (\d+);"))
    action_rows = int(said(r"^const ACTION_ROWS(?:: number)? = (\d+);"))
    one_character = {
        "characters.png": rows * row_height,
        "seated.png": seated_rows * seated_row_height,
        "actions.png": action_rows * row_height,
    }

    for sheet, height_of_one in one_character.items():
        header = (repository / "frontend" / "public" / "sprites" / sheet).read_bytes()[:24]
        assert header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b"IHDR", f"{sheet} is no PNG file"
        width, height = struct.unpack(">II", header[16:24])
        assert height_of_one > 0, f"no rows were read for {sheet}"
        assert height == LOOKS * height_of_one, (
            f"{sheet} is {width} x {height}: that is {height / height_of_one:g} characters "
            f"of {height_of_one} pixels each, and the server counts {LOOKS}"
        )


@pytest.mark.parametrize(
    "look",
    [-1, LOOKS, 99, 2**70, -(2**70)],
    ids=["one below", "one above", "far above", "a huge number", "a huge number below"],
)
def test_a_look_that_is_no_character_is_not_kept_and_not_refused(look):
    rooms = Rooms()

    mika, _ = rooms.join(ROOM, "Mika", 0, 0, MIKAS_TOKEN, look=look)
    assert mika.look is None
    assert rooms.as_message(mika)["look"] is None

    back, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0, look=look)
    assert back.look is None


def test_coming_back_takes_the_look_from_the_join():
    rooms = Rooms()
    rooms.join(ROOM, "Mika", 0, 0, MIKAS_TOKEN, look=7)

    other, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0, look=3)
    assert other.look == 3
    none, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0)
    assert none.look is None
    first, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0, look=0)
    assert first.look == 0


def test_two_players_of_a_room_can_have_the_same_look():
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0, look=7)
    noor, _ = rooms.join(ROOM, "Noor", 0, 0, look=7)

    assert (mika.look, noor.look) == (7, 7)


def test_nothing_that_a_player_does_changes_its_look():
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0, look=7)
    noor, _ = rooms.join(ROOM, "Noor", 0, 0)

    rooms.move(ROOM, mika.id, 5, 6)
    rooms.sit(ROOM, mika.id, "computer-1")
    rooms.set_status(ROOM, mika.id, "reading")
    rooms.set_dnd(ROOM, mika.id, True)
    rooms.stand(ROOM, mika.id, 7, 8)
    rooms.act(ROOM, noor.id, "wave", mika.id)

    assert (mika.look, noor.look) == (7, None)


# --- Actions -------------------------------------------------------------------


def test_an_action_at_another_player_is_passed_on():
    rooms = Rooms()
    mika, noor = two_players(rooms)

    assert rooms.act(ROOM, mika.id, "wave", noor.id) == ACTED
    assert rooms.act(ROOM, noor.id, "bonk", mika.id) == ACTED


def test_a_wave_at_the_whole_room_is_passed_on():
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0)

    assert rooms.act(ROOM, mika.id, "wave", None) == ACTED


def test_a_kind_the_server_does_not_know_is_passed_on_at_the_whole_room():
    # Only the exact kind "bonk" needs a person.
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0)

    assert rooms.act(ROOM, mika.id, "high-five", None) == ACTED


def test_a_bonk_at_the_whole_room_is_gone():
    # A bonk needs a person. A page sends none without one. Such a bonk from
    # a changed page would go to everyone, also to those who have "do not
    # disturb" on.
    rooms = Rooms()
    mika, noor = two_players(rooms)
    rooms.set_dnd(ROOM, noor.id, True)

    assert rooms.act(ROOM, mika.id, "bonk", None) == GONE
    assert rooms.act(ROOM, mika.id, "wave", None) == ACTED


def test_a_bonk_at_the_whole_room_from_a_seat_is_gone_not_seated():
    # GONE comes first, as for every other target that is not there.
    rooms = Rooms()
    mika, _ = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    assert rooms.act(ROOM, mika.id, "bonk", None) == GONE


@pytest.mark.parametrize("kind", ["wave", "bonk", "high-five", "a" * 32], ids=["wave", "bonk", "a hyphen", "32 characters"])
def test_any_kind_of_the_right_form_is_passed_on(kind):
    # A page ignores a kind it does not know, so the server need not know it.
    rooms = Rooms()
    mika, noor = two_players(rooms)

    assert rooms.act(ROOM, mika.id, kind, noor.id) == ACTED


def test_an_action_at_yourself_is_gone():
    rooms = Rooms()
    mika, _ = two_players(rooms)

    assert rooms.act(ROOM, mika.id, "bonk", mika.id) == GONE


# The ids that the actions' tests give out, and one that nobody has.
FIXED_IDS = ["p_aaaa", "p_bbbb", "p_cccc"]
NOBODY = "p_0000"


def test_an_action_at_someone_who_is_not_here_is_gone():
    rooms = Rooms(make_id=iter(FIXED_IDS).__next__)
    mika, _ = two_players(rooms)
    elsewhere, _ = rooms.join(OTHER_ROOM, "Elsewhere", 0, 0)

    assert rooms.act(ROOM, mika.id, "wave", NOBODY) == GONE
    assert rooms.act(ROOM, mika.id, "wave", elsewhere.id) == GONE


def test_an_action_at_someone_who_left_is_gone():
    rooms = Rooms()
    mika, noor = two_players(rooms)
    rooms.leave(ROOM, noor.id)

    assert rooms.act(ROOM, mika.id, "wave", noor.id) == GONE


def test_an_action_at_the_old_id_of_a_player_who_came_back_is_gone():
    rooms = Rooms()
    mika, noor = two_with_tokens(rooms)
    rooms.rejoin(ROOM, NOORS_TOKEN, "Noor", 0, 0)

    assert rooms.act(ROOM, mika.id, "wave", noor.id) == GONE


def test_an_action_from_someone_who_is_not_here_is_gone():
    rooms = Rooms()
    mika, noor = two_players(rooms)
    rooms.leave(ROOM, mika.id)

    assert rooms.act(ROOM, mika.id, "wave", noor.id) == GONE


def test_the_rooms_own_clock_never_runs_backwards():
    # The times on seats are differences of this clock. The time of day can
    # be set, forward or back; time.monotonic cannot.
    assert inspect.signature(Rooms.__init__).parameters["clock"].default is time.monotonic


def test_there_is_no_wait_between_two_actions():
    # The owner's rule (2026-11-22): no wait. The server passes on every
    # action that its checks let through. Before, a player waited 5 seconds
    # after an action. The clock stands still here, so every action comes in
    # the same moment as the one before it.
    clock = Clock()
    rooms = Rooms(clock=clock)
    mika, noor = two_players(rooms)

    for _ in range(20):
        assert rooms.act(ROOM, mika.id, "wave", noor.id) == ACTED
        assert rooms.act(ROOM, mika.id, "bonk", noor.id) == ACTED
        assert rooms.act(ROOM, mika.id, "wave", None) == ACTED
        assert rooms.act(ROOM, noor.id, "bonk", mika.id) == ACTED


def test_a_refusal_changes_nothing_for_the_next_action():
    rooms = Rooms(make_id=iter(FIXED_IDS).__next__)
    mika, noor = two_players(rooms)

    assert rooms.act(ROOM, mika.id, "bonk", NOBODY) == GONE
    assert rooms.act(ROOM, mika.id, "bonk", mika.id) == GONE
    assert rooms.act(ROOM, mika.id, "bonk", None) == GONE
    assert rooms.act(ROOM, mika.id, "bonk", noor.id) == ACTED


def test_a_player_keeps_exactly_these_fields():
    # Nothing about an action is kept in a player: a wait would need the time
    # of the last one, under whatever name. A field that a later change adds
    # must be thought about here, and in the test of coming back.
    assert {field.name for field in dataclasses.fields(Player)} == {
        "id",
        "name",
        "x",
        "y",
        "station",
        "sat_at",
        "status",
        "token",
        "dnd",
        "look",
    }


def test_a_player_who_came_back_can_act_at_once():
    rooms = Rooms()
    mika, noor = two_with_tokens(rooms)
    rooms.act(ROOM, mika.id, "wave", noor.id)

    new, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0)

    assert rooms.act(ROOM, new.id, "wave", noor.id) == ACTED


@pytest.mark.parametrize(
    "kind",
    ["", "Wave", "wave!", "a" * 33, "wave\n"],
    ids=["empty", "a capital", "a sign", "33 characters", "a line break at the end"],
)
def test_a_kind_of_the_wrong_form_is_bad_input(kind):
    rooms = Rooms()
    mika, noor = two_players(rooms)

    with pytest.raises(BadInput):
        rooms.act(ROOM, mika.id, kind, noor.id)


@pytest.mark.parametrize(
    "target",
    ["", "P_aaaa", "p_aaaaa", "p_aaa", "p_gggg", "Mika", "p_aaaa\n"],
    ids=["empty", "a capital", "5 characters", "3 characters", "not hex", "a name", "a line break at the end"],
)
def test_a_target_of_the_wrong_form_is_bad_input(target):
    rooms = Rooms()
    mika, _ = two_players(rooms)

    with pytest.raises(BadInput):
        rooms.act(ROOM, mika.id, "wave", target)

# --- Do not disturb -------------------------------------------------------------


def test_do_not_disturb_is_off_unless_the_join_says_so():
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0)
    noor, _ = rooms.join(ROOM, "Noor", 0, 0, dnd=True)

    assert (mika.dnd, noor.dnd) == (False, True)
    assert rooms.as_message(noor)["dnd"] is True


def test_set_dnd_switches_it_and_says_how_it_is_kept():
    rooms = Rooms()
    mika, _ = rooms.join(ROOM, "Mika", 0, 0)

    assert rooms.set_dnd(ROOM, mika.id, True) is True
    assert rooms.as_message(mika)["dnd"] is True
    assert rooms.set_dnd(ROOM, mika.id, False) is False
    assert rooms.set_dnd(ROOM, NOBODY, True) is None


def test_an_action_at_someone_with_do_not_disturb_is_busy():
    rooms = Rooms(make_id=iter(FIXED_IDS).__next__)
    mika, noor = two_players(rooms)
    rooms.set_dnd(ROOM, noor.id, True)

    assert rooms.act(ROOM, mika.id, "bonk", noor.id) == BUSY
    assert rooms.act(ROOM, mika.id, "wave", noor.id) == BUSY
    rooms.set_dnd(ROOM, noor.id, False)
    assert rooms.act(ROOM, mika.id, "wave", noor.id) == ACTED


def test_someone_with_do_not_disturb_cannot_act_either():
    rooms = Rooms(make_id=iter(FIXED_IDS).__next__)
    mika, noor = two_players(rooms)
    rooms.set_dnd(ROOM, mika.id, True)

    assert rooms.act(ROOM, mika.id, "bonk", noor.id) == QUIET
    assert rooms.act(ROOM, mika.id, "wave", None) == QUIET
    rooms.set_dnd(ROOM, mika.id, False)
    assert rooms.act(ROOM, mika.id, "wave", None) == ACTED


def test_a_wave_at_the_whole_room_is_never_busy():
    rooms = Rooms(make_id=iter(FIXED_IDS).__next__)
    mika, noor = two_players(rooms)
    rooms.set_dnd(ROOM, noor.id, True)

    assert rooms.act(ROOM, mika.id, "wave", None) == ACTED


# --- A bonk from a seat ---------------------------------------------------------------


def test_someone_who_sits_cannot_bonk():
    rooms = Rooms()
    mika, noor = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    assert rooms.act(ROOM, mika.id, "bonk", noor.id) == SEATED
    rooms.stand(ROOM, mika.id, 320, 280)
    assert rooms.act(ROOM, mika.id, "bonk", noor.id) == ACTED


@pytest.mark.parametrize("kind", ["wave", "high-five"], ids=["a wave", "a kind the server does not know"])
def test_someone_who_sits_can_do_anything_but_bonk(kind):
    rooms = Rooms()
    mika, noor = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    assert rooms.act(ROOM, mika.id, kind, noor.id) == ACTED


def test_someone_who_sits_can_wave_at_the_whole_room():
    rooms = Rooms()
    mika, _ = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    assert rooms.act(ROOM, mika.id, "wave", None) == ACTED


def test_someone_who_stands_can_bonk_someone_who_sits():
    rooms = Rooms()
    mika, noor = two_players(rooms)
    rooms.sit(ROOM, noor.id, "computer-1")

    assert rooms.act(ROOM, mika.id, "bonk", noor.id) == ACTED


def test_a_bonk_from_a_seat_is_checked_after_the_target():
    rooms = Rooms(make_id=iter(FIXED_IDS).__next__)
    mika, noor = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")

    assert rooms.act(ROOM, mika.id, "bonk", NOBODY) == GONE
    assert rooms.act(ROOM, mika.id, "wave", noor.id) == ACTED
    assert rooms.act(ROOM, mika.id, "bonk", noor.id) == SEATED


def test_a_bonk_from_a_seat_is_checked_before_do_not_disturb():
    rooms = Rooms(make_id=iter(FIXED_IDS).__next__)
    mika, noor = two_players(rooms)
    rooms.sit(ROOM, mika.id, "computer-1")
    rooms.set_dnd(ROOM, mika.id, True)
    rooms.set_dnd(ROOM, noor.id, True)

    assert rooms.act(ROOM, mika.id, "bonk", noor.id) == SEATED
    assert rooms.act(ROOM, mika.id, "wave", noor.id) == QUIET


def test_the_reasons_come_in_this_order_gone_quiet_busy():
    rooms = Rooms(make_id=iter(FIXED_IDS).__next__)
    mika, noor = two_players(rooms)
    assert rooms.act(ROOM, mika.id, "wave", noor.id) == ACTED
    rooms.set_dnd(ROOM, mika.id, True)
    rooms.set_dnd(ROOM, noor.id, True)

    assert rooms.act(ROOM, mika.id, "bonk", NOBODY) == GONE
    assert rooms.act(ROOM, mika.id, "bonk", noor.id) == QUIET
    rooms.set_dnd(ROOM, mika.id, False)
    assert rooms.act(ROOM, mika.id, "bonk", noor.id) == BUSY


def test_coming_back_takes_do_not_disturb_from_the_join():
    rooms = Rooms()
    rooms.join(ROOM, "Mika", 0, 0, MIKAS_TOKEN, dnd=True)

    off, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0, dnd=False)
    assert off.dnd is False
    on, _, _ = rooms.rejoin(ROOM, MIKAS_TOKEN, "Mika", 0, 0, dnd=True)
    assert on.dnd is True
