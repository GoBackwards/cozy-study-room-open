"""The WebSocket endpoint.

Most tests here talk to the app through Starlette's TestClient. Two things
about it shape every one of them:

- All the sockets of a test come from ONE client, and that client is used as
  "with TestClient(...)". Only then do the sockets share one event loop, like
  the connections of a real server. Without the "with", every socket gets a
  thread and a loop of its own, and tests hang at random.
- receive_json() waits forever when nothing comes. So no test waits for a
  message that should NOT come. To show that a browser was told nothing, a
  test makes something else happen afterwards and checks that this is the
  very next message the browser receives.

The tests at the end use no TestClient: they run the outbox, and then the
whole app, on an event loop of their own.
"""

import asyncio
import inspect
import json
import re
import sqlite3
import time
from contextlib import ExitStack

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from app import protocol
from app.board import MAX_NOTE_LENGTH, MAX_NOTES, Board
from app.main import OUTBOX_SIZE, Connection, create_app
from app.rooms import MAX_NAME_LENGTH, MAX_PLAYERS, MAX_STATUS_LENGTH, Rooms
from app.store import MemoryStore, StoreError, open_store

ROOM = "0123456789abcdef0123456789abcdef"
OTHER_ROOM = "fedcba9876543210fedcba9876543210"

# How many seconds the tests at the end wait before they give up.
PATIENCE = 5


class Clock:
    """The server's clock, set by hand. It stands still unless a test moves it."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def client(clock):
    with TestClient(create_app(clock=clock)) as client:
        yield client


def connect(client, room_id=ROOM):
    return client.websocket_connect(f"/ws/rooms/{room_id}")


def join_message(name, x=320, y=280):
    return {"type": "join", "name": name, "x": x, "y": y}


def join(socket, name, x=320, y=280):
    """Join the room and return the welcome."""
    socket.send_json(join_message(name, x, y))
    welcome = socket.receive_json()
    assert welcome["type"] == "welcome"
    return welcome


def standing(player_id, name, x, y):
    """A player who stands, as browsers are sent it."""
    return {
        "id": player_id,
        "name": name,
        "x": x,
        "y": y,
        "station": None,
        "seated_for": 0,
        "status": "",
        "dnd": False,
        "look": None,
    }


def sit(socket, station):
    socket.send_json({"type": "sit", "station": station})


def expect_refusal(socket, code, close_code):
    """The server names the error, then closes the socket with the matching code."""
    assert socket.receive_json() == {"type": "error", "code": code}
    with pytest.raises(WebSocketDisconnect) as closed:
        socket.receive_json()
    assert (closed.value.code, closed.value.reason) == (close_code, code)


def fill_room(client, stack, players=MAX_PLAYERS):
    """Open sockets until the room holds this many players.

    Returns the sockets and the player ids. Every socket has read what it was
    sent on the way: its welcome, and a player_joined for each later player.
    """
    sockets, ids = [], []
    for number in range(players):
        socket = stack.enter_context(connect(client))
        ids.append(join(socket, f"Player {number}")["you"])
        for earlier in sockets:
            assert earlier.receive_json()["type"] == "player_joined"
        sockets.append(socket)
    return sockets, ids


# --- Joining -----------------------------------------------------------------


def test_join_is_answered_with_welcome(client):
    with connect(client) as mika:
        mika.send_json({"type": "join", "name": "Mika", "x": 320, "y": 280})
        welcome = mika.receive_json()

    assert re.fullmatch(r"p_[0-9a-f]{4}", welcome["you"])
    assert welcome == {
        "type": "welcome",
        "you": welcome["you"],
        "players": [],
        "station": None,
        "seated_for": 0,
        "status": "",
        "dnd": False,
        "look": None,
        "accepts": ["move", "ping", "sit", "stand", "set_status", "act", "set_dnd", "leave", "post_note", "erase_note"],
        "notes": [],
    }


def test_the_second_player_and_the_first_are_told_about_each_other(client):
    with connect(client) as mika, connect(client) as noor:
        mika_id = join(mika, "Mika", x=320, y=280)["you"]

        welcome = join(noor, "Noor", x=100, y=200)

        assert welcome["players"] == [standing(mika_id, "Mika", 320, 280)]
        assert welcome["you"] != mika_id
        assert mika.receive_json() == {
            "type": "player_joined",
            "player": standing(welcome["you"], "Noor", 100, 200),
        }


def test_a_socket_that_never_joins_tells_nobody(client):
    with connect(client) as mika:
        mika_id = join(mika, "Mika")["you"]

        with connect(client):
            pass  # connects to the room, then closes without a join

        with connect(client) as noor:
            welcome = join(noor, "Noor")

            # The silent socket never was a player...
            assert [player["id"] for player in welcome["players"]] == [mika_id]
            # ...and Mika heard nothing of it: her next message is Noor's arrival.
            assert mika.receive_json()["player"]["id"] == welcome["you"]


def test_extra_fields_are_ignored(client):
    with connect(client) as mika:
        mika.send_json({**join_message("Mika"), "colour": "green"})
        welcome = mika.receive_json()
        assert welcome["type"] == "welcome"

        mika.send_json({"type": "ping", "sent_at": 12345, "note": ["anything", None]})
        assert mika.receive_json() == {"type": "pong"}

        mika.send_json({"type": "sit", "station": "red-sofa", "id": "p_0000", "seated_for": 9})
        assert mika.receive_json()["type"] == "player_sat"

        # A stand is not echoed, so the pong shows that it was taken.
        mika.send_json({"type": "stand", "x": 1, "y": 2, "station": "red-sofa"})
        mika.send_json({"type": "ping"})
        assert mika.receive_json() == {"type": "pong"}

        # The id in the answer is the server's, not the one in the message.
        mika.send_json({"type": "set_status", "status": "tea", "id": "someone-else", "note": 1})
        told = {"type": "player_status", "id": welcome["you"], "status": "tea"}
        assert mika.receive_json() == told


# --- Moving ------------------------------------------------------------------


def test_a_move_reaches_the_others_but_is_not_echoed(client):
    with connect(client) as mika, connect(client) as noor:
        mika_id = join(mika, "Mika")["you"]
        noor_id = join(noor, "Noor")["you"]
        assert mika.receive_json()["type"] == "player_joined"

        mika.send_json({"type": "move", "x": 321.5, "y": 280})
        assert noor.receive_json() == {"type": "player_moved", "id": mika_id, "x": 321.5, "y": 280}

        # An echo of Mika's own move would be her next message. It is Noor's move.
        noor.send_json({"type": "move", "x": 50, "y": 60})
        assert mika.receive_json() == {"type": "player_moved", "id": noor_id, "x": 50, "y": 60}


def test_a_later_joiner_is_told_where_everyone_is_now(client):
    with connect(client) as mika, connect(client) as noor, connect(client) as ravi:
        mika_id = join(mika, "Mika", x=320, y=280)["you"]
        noor_id = join(noor, "Noor", x=100, y=200)["you"]

        mika.send_json({"type": "move", "x": 400, "y": 150})
        assert noor.receive_json()["type"] == "player_moved"  # the server has seen the move

        welcome = join(ravi, "Ravi")

        assert welcome["players"] == [
            standing(mika_id, "Mika", 400, 150),
            standing(noor_id, "Noor", 100, 200),
        ]


def test_rooms_do_not_hear_each_other(client):
    with ExitStack() as stack:
        mika, noor = (stack.enter_context(connect(client, ROOM)) for _ in range(2))
        ravi, sana = (stack.enter_context(connect(client, OTHER_ROOM)) for _ in range(2))
        mika_id = join(mika, "Mika")["you"]
        join(noor, "Noor")
        ravi_welcome = join(ravi, "Ravi")
        join(sana, "Sana")

        assert ravi_welcome["players"] == []  # the other room started empty

        ravi.send_json({"type": "move", "x": 7, "y": 8})
        assert sana.receive_json() == {
            "type": "player_moved",
            "id": ravi_welcome["you"],
            "x": 7,
            "y": 8,
        }

        # Ravi's move stayed in his room: the next move Noor hears of is Mika's.
        mika.send_json({"type": "move", "x": 1, "y": 2})
        assert noor.receive_json() == {"type": "player_moved", "id": mika_id, "x": 1, "y": 2}


# --- Leaving -----------------------------------------------------------------


def test_closing_a_socket_tells_the_others(client):
    with connect(client) as mika:
        join(mika, "Mika")

        with connect(client) as noor:
            noor_id = join(noor, "Noor")["you"]
            assert mika.receive_json()["type"] == "player_joined"

        assert mika.receive_json() == {"type": "player_left", "id": noor_id}


def test_leave_takes_the_player_out_at_once_and_ends_the_connection(client):
    with connect(client) as mika, connect(client) as noor:
        join(mika, "Mika")
        noor_id = join(noor, "Noor")["you"]
        assert mika.receive_json()["type"] == "player_joined"

        noor.send_json({"type": "leave"})

        # The leave does not wait for Noor's socket to end. The server then
        # closes it, as an ordinary end.
        assert mika.receive_json() == {"type": "player_left", "id": noor_id}
        with pytest.raises(WebSocketDisconnect) as closed:
            noor.receive_json()
        assert closed.value.code == 1000


# --- Sitting -----------------------------------------------------------------


def two_in_a_room(mika, noor):
    """Mika and Noor join; both have read everything they were sent on the way."""
    mika_id = join(mika, "Mika", x=320, y=280)["you"]
    noor_id = join(noor, "Noor", x=100, y=200)["you"]
    assert mika.receive_json()["type"] == "player_joined"
    return mika_id, noor_id


def test_sitting_down_is_told_to_everyone_also_to_the_player_who_asked(client):
    with connect(client) as mika, connect(client) as noor:
        mika_id, _ = two_in_a_room(mika, noor)

        sit(mika, "computer-1")

        told = {"type": "player_sat", "id": mika_id, "station": "computer-1"}
        assert mika.receive_json() == told
        assert noor.receive_json() == told


def test_the_second_to_ask_for_a_seat_is_refused_and_nobody_else_hears_of_it(client):
    with connect(client) as mika, connect(client) as noor:
        _, noor_id = two_in_a_room(mika, noor)
        sit(mika, "computer-1")
        assert mika.receive_json()["type"] == "player_sat"
        assert noor.receive_json()["type"] == "player_sat"

        sit(noor, "computer-1")
        assert noor.receive_json() == {"type": "sit_refused", "station": "computer-1"}

        # Mika heard nothing of it: her next message is Noor sitting down elsewhere.
        sit(noor, "computer-2")
        assert mika.receive_json() == {"type": "player_sat", "id": noor_id, "station": "computer-2"}


def test_asking_for_the_seat_you_have_is_answered_to_you_alone(client):
    with connect(client) as mika, connect(client) as noor:
        mika_id, _ = two_in_a_room(mika, noor)
        sit(mika, "computer-1")
        assert mika.receive_json()["type"] == "player_sat"
        assert noor.receive_json()["type"] == "player_sat"

        sit(mika, "computer-1")
        assert mika.receive_json() == {"type": "player_sat", "id": mika_id, "station": "computer-1"}

        # Noor heard nothing of it: her next message is Mika standing up.
        mika.send_json({"type": "stand", "x": 140, "y": 500})
        assert noor.receive_json()["type"] == "player_stood"


def test_a_player_who_sits_is_refused_another_seat(client):
    with connect(client) as mika, connect(client) as noor:
        two_in_a_room(mika, noor)
        sit(mika, "computer-1")
        assert mika.receive_json()["type"] == "player_sat"
        assert noor.receive_json()["type"] == "player_sat"

        sit(mika, "computer-2")
        assert mika.receive_json() == {"type": "sit_refused", "station": "computer-2"}

        # The seat she asked for is still free: Noor gets it.
        sit(noor, "computer-2")
        assert noor.receive_json()["type"] == "player_sat"


def test_standing_up_is_told_to_the_others_but_is_not_echoed(client):
    with connect(client) as mika, connect(client) as noor:
        mika_id, noor_id = two_in_a_room(mika, noor)
        sit(mika, "computer-1")
        assert mika.receive_json()["type"] == "player_sat"
        assert noor.receive_json()["type"] == "player_sat"

        mika.send_json({"type": "stand", "x": 140, "y": 500})
        assert noor.receive_json() == {"type": "player_stood", "id": mika_id, "x": 140, "y": 500}

        # An echo of Mika's own standing up would be her next message. It is Noor's move.
        noor.send_json({"type": "move", "x": 50, "y": 60})
        assert mika.receive_json() == {"type": "player_moved", "id": noor_id, "x": 50, "y": 60}


def test_a_seat_is_free_again_once_its_player_has_stood_up(client):
    with connect(client) as mika, connect(client) as noor:
        _, noor_id = two_in_a_room(mika, noor)
        sit(mika, "computer-1")
        assert mika.receive_json()["type"] == "player_sat"
        assert noor.receive_json()["type"] == "player_sat"
        mika.send_json({"type": "stand", "x": 140, "y": 500})
        assert noor.receive_json()["type"] == "player_stood"

        sit(noor, "computer-1")

        assert noor.receive_json() == {"type": "player_sat", "id": noor_id, "station": "computer-1"}


def test_a_move_from_a_player_who_sits_is_ignored(client):
    with connect(client) as mika, connect(client) as noor, connect(client) as ravi:
        mika_id, noor_id = two_in_a_room(mika, noor)
        sit(mika, "computer-1")
        assert mika.receive_json()["type"] == "player_sat"
        assert noor.receive_json()["type"] == "player_sat"

        # The place where her character came to rest, sent a moment too late.
        mika.send_json({"type": "move", "x": 999, "y": 999})

        # Noor heard nothing of it: her next message is Ravi's arrival.
        welcome = join(ravi, "Ravi")
        assert noor.receive_json()["type"] == "player_joined"

        # And the server still has the last position it got before she sat down.
        assert welcome["players"][0] == {
            **standing(mika_id, "Mika", 320, 280),
            "station": "computer-1",
        }
        assert welcome["players"][1] == standing(noor_id, "Noor", 100, 200)


def test_standing_up_without_a_seat_is_a_move(client):
    with connect(client) as mika, connect(client) as noor:
        mika_id, _ = two_in_a_room(mika, noor)

        mika.send_json({"type": "stand", "x": 140, "y": 500})

        assert noor.receive_json() == {"type": "player_moved", "id": mika_id, "x": 140, "y": 500}

        # Mika was told nothing: her next message is Noor's move.
        noor.send_json({"type": "move", "x": 1, "y": 2})
        assert mika.receive_json()["type"] == "player_moved"


def test_a_later_joiner_is_told_who_sits_where_and_for_how_long(client, clock):
    with connect(client) as mika, connect(client) as noor, connect(client) as ravi:
        mika_id, noor_id = two_in_a_room(mika, noor)
        sit(mika, "computer-1")
        assert noor.receive_json()["type"] == "player_sat"  # the server has seen it

        clock.now += 754.9
        welcome = join(ravi, "Ravi")

        assert welcome["players"] == [
            {**standing(mika_id, "Mika", 320, 280), "station": "computer-1", "seated_for": 754},
            standing(noor_id, "Noor", 100, 200),
        ]


def test_closing_a_socket_frees_its_seat(client):
    with connect(client) as mika:
        mika_id = join(mika, "Mika")["you"]

        with connect(client) as noor:
            join(noor, "Noor")
            assert mika.receive_json()["type"] == "player_joined"
            sit(noor, "computer-1")
            assert mika.receive_json()["type"] == "player_sat"

        assert mika.receive_json()["type"] == "player_left"

        sit(mika, "computer-1")
        assert mika.receive_json() == {"type": "player_sat", "id": mika_id, "station": "computer-1"}


def test_a_seat_that_no_map_has_is_still_a_seat_for_the_server(client):
    with connect(client) as mika:
        mika_id = join(mika, "Mika")["you"]

        sit(mika, "no-such-seat")

        assert mika.receive_json() == {"type": "player_sat", "id": mika_id, "station": "no-such-seat"}


# --- Status texts --------------------------------------------------------------


def test_a_status_text_is_told_to_everyone_also_to_the_player_who_set_it(client):
    with connect(client) as mika, connect(client) as noor:
        mika_id = join(mika, "Mika")["you"]
        join(noor, "Noor")
        mika.receive_json()  # player_joined for Noor

        mika.send_json({"type": "set_status", "status": "writing chapter 3"})

        told = {"type": "player_status", "id": mika_id, "status": "writing chapter 3"}
        assert mika.receive_json() == told
        assert noor.receive_json() == told

        # Once each: what either of them gets next is the answer to its own ping.
        for socket in (mika, noor):
            socket.send_json({"type": "ping"})
            assert socket.receive_json() == {"type": "pong"}


def test_everyone_gets_the_cleaned_text_not_the_typed_one(client):
    with connect(client) as mika, connect(client) as noor:
        mika_id = join(mika, "Mika")["you"]
        join(noor, "Noor")
        mika.receive_json()

        mika.send_json({"type": "set_status", "status": "  pasted\ttext\n" + "x" * 100})

        kept = ("pasted text " + "x" * 100)[:40]
        assert mika.receive_json() == {"type": "player_status", "id": mika_id, "status": kept}
        assert noor.receive_json() == {"type": "player_status", "id": mika_id, "status": kept}


def test_a_status_text_with_any_control_character_or_of_any_length_is_not_refused(client):
    with connect(client) as mika:
        mika_id = join(mika, "Mika")["you"]

        mika.send_json({"type": "set_status", "status": "a\x00b\x7fc\x9fd"})
        assert mika.receive_json() == {"type": "player_status", "id": mika_id, "status": "a b c d"}

        mika.send_json({"type": "set_status", "status": "y" * 5000})
        assert mika.receive_json() == {"type": "player_status", "id": mika_id, "status": "y" * 40}


def test_the_same_status_text_again_is_told_again(client):
    with connect(client) as mika:
        mika_id = join(mika, "Mika")["you"]
        told = {"type": "player_status", "id": mika_id, "status": "reading"}

        mika.send_json({"type": "set_status", "status": "reading"})
        assert mika.receive_json() == told
        # The ping after it: if nothing is told, the pong comes first and the
        # test fails, where it would otherwise wait for ever.
        mika.send_json({"type": "set_status", "status": "reading"})
        mika.send_json({"type": "ping"})
        assert mika.receive_json() == told
        assert mika.receive_json() == {"type": "pong"}


def test_an_empty_status_text_is_told_too(client):
    with connect(client) as mika:
        mika_id = join(mika, "Mika")["you"]
        mika.send_json({"type": "set_status", "status": "reading"})
        mika.receive_json()

        mika.send_json({"type": "set_status", "status": ""})
        mika.send_json({"type": "ping"})  # see the test above

        assert mika.receive_json() == {"type": "player_status", "id": mika_id, "status": ""}
        assert mika.receive_json() == {"type": "pong"}


def test_a_later_joiner_is_told_every_status_text(client):
    with connect(client) as mika, connect(client) as noor:
        mika_id = join(mika, "Mika", x=10, y=20)["you"]
        mika.send_json({"type": "set_status", "status": "reading"})
        mika.receive_json()

        welcome = join(noor, "Noor")

        assert welcome["players"] == [{**standing(mika_id, "Mika", 10, 20), "status": "reading"}]


def test_a_status_text_does_not_reach_another_room(client):
    with connect(client) as mika, connect(client, OTHER_ROOM) as noor:
        join(mika, "Mika")
        join(noor, "Noor")

        mika.send_json({"type": "set_status", "status": "reading"})
        mika.receive_json()

        # Noor heard nothing of it: her own ping is answered next.
        noor.send_json({"type": "ping"})
        assert noor.receive_json() == {"type": "pong"}


# --- Coming back ---------------------------------------------------------------
#
# A page sends its token with every join. While the server still has the
# player of an earlier join with that token, the new player takes its place.
# These tests never read from the old socket after that: the server ends it
# without a word. The end of this file shows that end.

MIKAS_TOKEN = "11111111111111111111111111111111"


def join_with_token(socket, name, token, x=320, y=280):
    """Join with a token, and return the welcome."""
    socket.send_json({**join_message(name, x, y), "token": token})
    welcome = socket.receive_json()
    assert welcome["type"] == "welcome"
    return welcome


def test_a_token_is_never_sent_to_anyone(client):
    with connect(client) as mika, connect(client) as noor:
        mika_welcome = join_with_token(mika, "Mika", MIKAS_TOKEN)
        noor_welcome = join(noor, "Noor")
        joined = mika.receive_json()

        for message in (mika_welcome, noor_welcome, joined):
            assert MIKAS_TOKEN not in json.dumps(message)
            assert "token" not in json.dumps(message)


def test_coming_back_takes_the_old_players_place_in_one_step(client, clock):
    with connect(client) as old, connect(client) as noor, connect(client) as new:
        old_welcome = join_with_token(old, "Mika", MIKAS_TOKEN, x=320, y=280)
        noor_id = join(noor, "Noor", x=100, y=200)["you"]
        sit(old, "computer-1")
        old.send_json({"type": "set_status", "status": "reading"})
        assert noor.receive_json()["type"] == "player_sat"
        assert noor.receive_json()["type"] == "player_status"
        clock.now += 90

        welcome = join_with_token(new, "Mika", MIKAS_TOKEN, x=330, y=290)

        assert welcome == {
            "type": "welcome",
            "you": welcome["you"],
            "players": [standing(noor_id, "Noor", 100, 200)],
            "station": "computer-1",
            "seated_for": 90,
            "status": "reading",
            "dnd": False,
            "look": None,
            "accepts": welcome["accepts"],
            "notes": [],
        }
        assert welcome["you"] != old_welcome["you"]
        # Noor is told that the old player went and that the new one came,
        # and the new one sits already.
        assert noor.receive_json() == {"type": "player_left", "id": old_welcome["you"]}
        assert noor.receive_json() == {
            "type": "player_joined",
            "player": {
                **standing(welcome["you"], "Mika", 330, 290),
                "station": "computer-1",
                "seated_for": 90,
                "status": "reading",
            },
        }


def test_coming_back_is_not_refused_by_a_full_room(client):
    with ExitStack() as stack:
        sockets, _ = fill_room(client, stack, players=MAX_PLAYERS - 1)
        eighth = stack.enter_context(connect(client))
        join_with_token(eighth, "Eighth", MIKAS_TOKEN)
        for socket in sockets:
            assert socket.receive_json()["type"] == "player_joined"

        back = stack.enter_context(connect(client))
        welcome = join_with_token(back, "Eighth", MIKAS_TOKEN)
        assert len(welcome["players"]) == MAX_PLAYERS - 1

        # The room is as full as it was.
        stranger = stack.enter_context(connect(client))
        stranger.send_json(join_message("Stranger"))
        expect_refusal(stranger, "room_full", 4001)


@pytest.mark.parametrize(
    "token",
    ["0" * 32, "", None, "not a token", "1" * 33, "A" * 32],
    ids=["a token that nobody has", "an empty token", "null", "words", "33 characters", "capitals"],
)
def test_a_token_that_takes_nobodys_place_makes_an_ordinary_join(client, token):
    with connect(client) as mika, connect(client) as noor:
        mika_id = join_with_token(mika, "Mika", MIKAS_TOKEN)["you"]

        welcome = join_with_token(noor, "Noor", token)

        assert [player["id"] for player in welcome["players"]] == [mika_id]
        assert (welcome["station"], welcome["seated_for"], welcome["status"]) == (None, 0, "")
        # Mika hears of one more player, and of nobody who left.
        assert mika.receive_json()["type"] == "player_joined"


def test_a_token_from_another_room_takes_nobodys_place(client):
    with connect(client) as mika, connect(client, OTHER_ROOM) as elsewhere:
        join_with_token(mika, "Mika", MIKAS_TOKEN)

        welcome = join_with_token(elsewhere, "Mika", MIKAS_TOKEN)

        assert welcome["players"] == []
        # Mika is still in her room and heard nothing: her ping is answered next.
        mika.send_json({"type": "ping"})
        assert mika.receive_json() == {"type": "pong"}


def test_a_page_whose_welcome_got_lost_comes_back_with_the_same_token(client):
    with ExitStack() as stack:
        lost, watcher, second, third = (stack.enter_context(connect(client)) for _ in range(4))
        watcher_id = join(watcher, "Watcher")["you"]
        # An ordinary join, the first of its page. Its welcome is the one that
        # gets lost: the page never hears of this player.
        first = join_with_token(lost, "Mika", MIKAS_TOKEN)
        assert watcher.receive_json()["type"] == "player_joined"

        again = join_with_token(second, "Mika", MIKAS_TOKEN)

        assert watcher.receive_json() == {"type": "player_left", "id": first["you"]}
        joined = watcher.receive_json()
        assert (joined["type"], joined["player"]["id"]) == ("player_joined", again["you"])
        assert [player["id"] for player in again["players"]] == [watcher_id]

        # The welcome of a join that took a place can get lost too.
        once_more = join_with_token(third, "Mika", MIKAS_TOKEN)

        assert watcher.receive_json() == {"type": "player_left", "id": again["you"]}
        joined = watcher.receive_json()
        assert (joined["type"], joined["player"]["id"]) == ("player_joined", once_more["you"])
        assert [player["id"] for player in once_more["players"]] == [watcher_id]


def test_coming_back_with_a_bad_name_is_refused_and_the_old_player_stays(client):
    with connect(client) as old, connect(client) as watcher, connect(client) as new:
        welcome = join_with_token(old, "Mika", MIKAS_TOKEN)
        join(watcher, "Watcher")
        assert old.receive_json()["type"] == "player_joined"

        new.send_json({**join_message(""), "token": MIKAS_TOKEN})

        expect_refusal(new, "bad_message", 4000)
        # The watcher heard nothing of it, and the old player is still served.
        # The ping after the move: if the old player is gone, the pong comes
        # first and the test fails, where it would otherwise wait for ever.
        old.send_json({"type": "move", "x": 1, "y": 2})
        watcher.send_json({"type": "ping"})
        assert watcher.receive_json() == {
            "type": "player_moved",
            "id": welcome["you"],
            "x": 1,
            "y": 2,
        }
        assert watcher.receive_json() == {"type": "pong"}


@pytest.mark.parametrize(
    "token", [5, True, ["token"], {"a": 1}], ids=["a number", "true", "a list", "an object"]
)
def test_join_with_a_token_that_is_not_text_is_refused(client, token):
    with connect(client) as socket:
        socket.send_json({**join_message("Mika"), "token": token})
        expect_refusal(socket, "bad_message", 4000)


@pytest.mark.parametrize("dnd", [None, 1, "true"], ids=["null", "a number", "a string"])
def test_join_with_a_dnd_that_is_not_true_or_false_is_refused(client, dnd):
    with connect(client) as socket:
        socket.send_json({**join_message("Mika"), "dnd": dnd})
        expect_refusal(socket, "bad_message", 4000)


def test_coming_back_takes_do_not_disturb_from_the_join(client):
    with ExitStack() as stack:
        old, watcher, new, newer = (stack.enter_context(connect(client)) for _ in range(4))
        old.send_json({**join_message("Mika"), "token": MIKAS_TOKEN, "dnd": True})
        first = old.receive_json()
        seen = join(watcher, "Watcher")["players"]
        assert first["dnd"] is True
        assert seen == [{**standing(first["you"], "Mika", 320, 280), "dnd": True}]

        # Back with it on: the watcher sees one step, with the moon all along.
        new.send_json({**join_message("Mika"), "token": MIKAS_TOKEN, "dnd": True})
        on = new.receive_json()

        assert on["dnd"] is True
        assert watcher.receive_json() == {"type": "player_left", "id": first["you"]}
        joined = watcher.receive_json()
        assert (joined["type"], joined["player"]["id"], joined["player"]["dnd"]) == ("player_joined", on["you"], True)

        # Back with it off: the join decides, not the player before.
        newer.send_json({**join_message("Mika"), "token": MIKAS_TOKEN, "dnd": False})
        off = newer.receive_json()

        assert off["dnd"] is False
        assert watcher.receive_json() == {"type": "player_left", "id": on["you"]}
        joined = watcher.receive_json()
        assert (joined["type"], joined["player"]["id"], joined["player"]["dnd"]) == ("player_joined", off["you"], False)


# --- Looks ---------------------------------------------------------------------
#
# A join can name the character that its person chose, a number from 0 to 19.
# The welcome says what the server keeps of it, and every player that the
# server sends carries it: a page draws a person by that word, and by the
# person's name where it is None.


def looks_of(players):
    """Who has which look, among players as browsers are sent them."""
    return [(player["id"], player["look"]) for player in players]


# The first look is 0, which must not be taken for "none".
@pytest.mark.parametrize("look", [0, 7, 19], ids=["the first", "one in the middle", "the last"])
def test_a_join_with_a_look_shows_it_in_welcome_and_to_the_others(client, look):
    with connect(client) as mika, connect(client) as noor, connect(client) as kai:
        mika_id = join(mika, "Mika")["you"]

        noor.send_json({**join_message("Noor"), "look": look})
        welcome = noor.receive_json()

        assert (welcome["type"], welcome["look"]) == ("welcome", look)
        assert looks_of(welcome["players"]) == [(mika_id, None)]
        joined = mika.receive_json()
        assert (joined["type"], looks_of([joined["player"]])) == ("player_joined", [(welcome["you"], look)])
        # A newcomer is told both: the look that was chosen, and none.
        assert looks_of(join(kai, "Kai")["players"]) == [(mika_id, None), (welcome["you"], look)]


def test_a_join_without_a_look_or_with_null_is_an_ordinary_join(client):
    # A page from before the choice sends no look, and a page whose person
    # did not choose sends null. Both get the character of their name.
    with connect(client) as old_page, connect(client) as new_page:
        assert join(old_page, "Mika")["look"] is None

        new_page.send_json({**join_message("Noor"), "look": None})
        welcome = new_page.receive_json()

        assert (welcome["type"], welcome["look"]) == ("welcome", None)
        assert old_page.receive_json()["player"]["look"] is None


@pytest.mark.parametrize("look", [-1, 20, 99, 10**30], ids=["one below", "one above", "far above", "a huge number"])
def test_a_join_with_a_look_that_is_no_character_is_not_refused(client, look):
    # A refused join ends the page, and a page that remembered such a number
    # would be refused again after every reload. The server keeps none.
    with connect(client) as mika, connect(client) as noor:
        join(mika, "Mika")

        noor.send_json({**join_message("Noor"), "look": look})
        welcome = noor.receive_json()

        assert (welcome["type"], welcome["look"]) == ("welcome", None)
        assert mika.receive_json()["player"]["look"] is None


# As the raw text of the frame: json.dumps would write 7.0 for a float, and a
# page never writes a whole number that way.
LOOKS_OF_THE_WRONG_KIND = {
    "a string": '"7"',
    "a number with a fraction": "7.5",
    "a whole number written with a fraction": "7.0",
    "a number with an exponent": "1e1",
    "true": "true",
    "false": "false",
    "a list": "[7]",
    "an object": '{"look": 7}',
}


@pytest.mark.parametrize("look", LOOKS_OF_THE_WRONG_KIND.values(), ids=LOOKS_OF_THE_WRONG_KIND.keys())
def test_join_with_a_look_that_is_not_a_whole_number_is_refused(client, look):
    with connect(client) as socket:
        socket.send_text('{"type": "join", "name": "Mika", "x": 320, "y": 280, "look": ' + look + "}")
        expect_refusal(socket, "bad_message", 4000)


def test_join_with_a_look_of_more_digits_than_the_reader_takes_does_not_break_the_server(client):
    # The server's JSON reader is pydantic's. Today it takes a whole number of
    # up to 4300 digits, whatever Python's own limit for such numbers is set
    # to, and the server keeps none for one that is no character. A longer
    # number still fits a frame. Today's reader does not take it, and the join
    # ends like any bad message. A later reader may take it: then the server
    # keeps none for it and says welcome, which is just as right. What must
    # not happen is an error of the server's own.
    with connect(client) as watcher, connect(client) as socket:
        join(watcher, "Watcher")

        socket.send_text('{"type": "join", "name": "Mika", "x": 320, "y": 280, "look": ' + "9" * 4300 + "}")
        assert socket.receive_json()["look"] is None
        assert watcher.receive_json()["player"]["look"] is None

    with connect(client) as socket:
        socket.send_text('{"type": "join", "name": "Mika", "x": 320, "y": 280, "look": ' + "9" * 4301 + "}")
        answer = socket.receive_json()
        if answer["type"] == "welcome":
            assert answer["look"] is None
        else:
            assert answer == {"type": "error", "code": "bad_message"}
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_json()
            assert (closed.value.code, closed.value.reason) == (4000, "bad_message")


def test_coming_back_takes_the_look_from_the_join(client):
    with ExitStack() as stack:
        old, watcher, new, newer = (stack.enter_context(connect(client)) for _ in range(4))
        old.send_json({**join_message("Mika"), "token": MIKAS_TOKEN, "look": 7})
        first = old.receive_json()
        assert first["look"] == 7
        assert looks_of(join(watcher, "Watcher")["players"]) == [(first["you"], 7)]

        # Back with another look: the watcher sees one step, a leave and a join.
        new.send_json({**join_message("Mika"), "token": MIKAS_TOKEN, "look": 3})
        other = new.receive_json()

        assert other["look"] == 3
        assert watcher.receive_json() == {"type": "player_left", "id": first["you"]}
        joined = watcher.receive_json()
        assert (joined["type"], looks_of([joined["player"]])) == ("player_joined", [(other["you"], 3)])

        # Back without one: the join decides, not the player before.
        newer.send_json({**join_message("Mika"), "token": MIKAS_TOKEN})
        none = newer.receive_json()

        assert none["look"] is None
        assert watcher.receive_json() == {"type": "player_left", "id": other["you"]}
        joined = watcher.receive_json()
        assert (joined["type"], looks_of([joined["player"]])) == ("player_joined", [(none["you"], None)])


def test_a_look_changes_nothing_else_in_the_welcome(client):
    with connect(client) as plain, connect(client, OTHER_ROOM) as chosen:
        without = join(plain, "Mika")
        chosen.send_json({**join_message("Mika"), "look": 19})
        with_look = chosen.receive_json()

    assert (without["look"], with_look["look"]) == (None, 19)
    for welcome in (without, with_look):
        del welcome["you"], welcome["look"]
    assert with_look == without


def test_the_longest_join_of_a_page_is_still_a_small_frame(client):
    # 20 emoji as the name, a place at the far corner of a room twice as big
    # as today's, and the last look (docs/DEVELOPMENT.md, section 4, "Frames
    # are small").
    longest = {**join_message("\U0001f600" * 20, 1920, 1280), "token": "f" * 32, "dnd": False, "look": 19}
    assert len(json.dumps(longest, ensure_ascii=False).encode()) < 300

    with connect(client) as socket:
        socket.send_json(longest)
        assert socket.receive_json()["look"] == 19


# --- Actions -------------------------------------------------------------------


def act(socket, kind, target):
    socket.send_json({"type": "act", "kind": kind, "target": target})


def two_who_know_each_other(client, stack):
    """Mika and Noor in one room. Both have read everything they were sent."""
    mika = stack.enter_context(connect(client))
    noor = stack.enter_context(connect(client))
    mika_id = join(mika, "Mika")["you"]
    noor_id = join(noor, "Noor")["you"]
    assert mika.receive_json()["type"] == "player_joined"
    return mika, mika_id, noor, noor_id


def test_an_action_is_told_to_everyone_also_to_the_player_who_acted(client):
    with ExitStack() as stack:
        mika, mika_id, noor, noor_id = two_who_know_each_other(client, stack)
        kai = stack.enter_context(connect(client))
        join(kai, "Kai")
        for socket in (mika, noor):
            assert socket.receive_json()["type"] == "player_joined"

        act(mika, "wave", noor_id)

        told = {"type": "player_acted", "id": mika_id, "kind": "wave", "target": noor_id}
        for socket in (mika, noor, kai):
            assert socket.receive_json() == told


def test_a_wave_at_the_whole_room_is_told_to_everyone(client):
    with ExitStack() as stack:
        mika, mika_id, noor, _ = two_who_know_each_other(client, stack)

        act(mika, "wave", None)

        told = {"type": "player_acted", "id": mika_id, "kind": "wave", "target": None}
        assert mika.receive_json() == told
        assert noor.receive_json() == told


def test_an_action_at_someone_who_is_not_here_is_refused_to_the_sender_only(client):
    with ExitStack() as stack:
        mika, mika_id, noor, noor_id = two_who_know_each_other(client, stack)
        # An id of the right form that neither of them drew.
        nobody = next(i for i in ("p_0000", "p_0001", "p_0002") if i not in (mika_id, noor_id))

        act(mika, "bonk", nobody)

        assert mika.receive_json() == {
            "type": "act_refused",
            "kind": "bonk",
            "target": nobody,
            "reason": "gone",
        }
        # Noor was told nothing: her next message is Mika's status text. And
        # the refusal changes nothing for Mika: her wave goes out at once.
        # Mika's own answers are read first: a server that refused the wave
        # would answer only her, and a read of Noor would wait for ever.
        mika.send_json({"type": "set_status", "status": "here"})
        assert noor.receive_json()["type"] == "player_status"
        act(mika, "wave", noor_id)
        assert mika.receive_json()["type"] == "player_status"
        assert mika.receive_json()["type"] == "player_acted"
        assert noor.receive_json()["type"] == "player_acted"


def test_a_bonk_at_the_whole_room_is_refused_to_the_sender_only(client):
    with ExitStack() as stack:
        mika, mika_id, noor, _ = two_who_know_each_other(client, stack)

        act(mika, "bonk", None)

        assert mika.receive_json() == {"type": "act_refused", "kind": "bonk", "target": None, "reason": "gone"}
        # Noor was told nothing: Mika's wave at the whole room is the next
        # message of both.
        act(mika, "wave", None)
        told = {"type": "player_acted", "id": mika_id, "kind": "wave", "target": None}
        assert mika.receive_json() == told
        assert noor.receive_json() == told


def test_the_servers_own_clock_never_runs_backwards():
    # The time on a seat is a difference of this clock. The time of day can
    # be set, forward or back; time.monotonic cannot.
    assert inspect.signature(create_app).parameters["clock"].default is time.monotonic


def test_an_action_at_yourself_is_refused(client):
    with ExitStack() as stack:
        mika, mika_id, _, _ = two_who_know_each_other(client, stack)

        act(mika, "bonk", mika_id)

        assert mika.receive_json()["reason"] == "gone"


def test_actions_in_a_row_are_all_passed_on(client):
    # There is no wait between two actions (the owner's rule of 2026-11-22).
    # The clock of these tests stands still, so each action comes in the
    # same moment as the one before it. The sender's socket is read first:
    # a server that refused one would answer only her.
    with ExitStack() as stack:
        mika, mika_id, noor, noor_id = two_who_know_each_other(client, stack)

        for kind, target in [("wave", noor_id), ("bonk", noor_id), ("wave", None), ("bonk", noor_id)] * 3:
            act(mika, kind, target)
            told = {"type": "player_acted", "id": mika_id, "kind": kind, "target": target}
            assert mika.receive_json() == told
            assert noor.receive_json() == told


def test_the_welcome_names_no_wait(client):
    # A server from before the wait was taken out sent "act_wait", and a page
    # waits as long as the welcome says: a welcome without it means no wait.
    with connect(client) as mika:
        assert "act_wait" not in join(mika, "Mika")


# --- Do not disturb -------------------------------------------------------------


def test_do_not_disturb_is_told_to_everyone_also_to_the_player_who_switched_it(client):
    with ExitStack() as stack:
        mika, mika_id, noor, _ = two_who_know_each_other(client, stack)

        mika.send_json({"type": "set_dnd", "dnd": True})

        told = {"type": "player_dnd", "id": mika_id, "dnd": True}
        assert mika.receive_json() == told
        assert noor.receive_json() == told


def test_a_join_with_do_not_disturb_shows_it_in_welcome_and_to_the_others(client):
    with connect(client) as mika, connect(client) as noor:
        mika_id = join(mika, "Mika")["you"]

        noor.send_json({**join_message("Noor", 100, 200), "dnd": True})
        welcome = noor.receive_json()

        assert welcome["dnd"] is True
        assert mika.receive_json() == {
            "type": "player_joined",
            "player": {**standing(welcome["you"], "Noor", 100, 200), "dnd": True},
        }
        assert welcome["players"] == [standing(mika_id, "Mika", 320, 280)]


def test_a_newcomer_sees_in_welcome_who_has_do_not_disturb_on(client):
    with ExitStack() as stack:
        mika, mika_id, noor, noor_id = two_who_know_each_other(client, stack)
        mika.send_json({"type": "set_dnd", "dnd": True})
        for socket in (mika, noor):
            assert socket.receive_json()["type"] == "player_dnd"

        kai = stack.enter_context(connect(client))

        assert join(kai, "Kai")["players"] == [
            {**standing(mika_id, "Mika", 320, 280), "dnd": True},
            standing(noor_id, "Noor", 320, 280),
        ]


def test_player_dnd_goes_to_everyone_also_when_nothing_changed(client):
    with ExitStack() as stack:
        mika, mika_id, noor, _ = two_who_know_each_other(client, stack)

        # Off already. A move and a ping follow, so that a missing player_dnd
        # shows as the wrong next message instead of a test that waits.
        mika.send_json({"type": "set_dnd", "dnd": False})
        mika.send_json({"type": "move", "x": 1, "y": 2})
        mika.send_json({"type": "ping"})

        told = {"type": "player_dnd", "id": mika_id, "dnd": False}
        assert mika.receive_json() == told
        assert noor.receive_json() == told


def test_an_action_at_someone_with_do_not_disturb_is_refused_to_the_sender_only(client):
    with ExitStack() as stack:
        mika, _, noor, noor_id = two_who_know_each_other(client, stack)
        noor.send_json({"type": "set_dnd", "dnd": True})
        for socket in (mika, noor):
            assert socket.receive_json()["type"] == "player_dnd"

        act(mika, "bonk", noor_id)

        assert mika.receive_json() == {"type": "act_refused", "kind": "bonk", "target": noor_id, "reason": "busy"}
        # Noor was told nothing: her next message is Mika's status text.
        mika.send_json({"type": "set_status", "status": "sorry"})
        assert noor.receive_json()["type"] == "player_status"


def test_someone_with_do_not_disturb_is_refused_as_quiet(client):
    with ExitStack() as stack:
        mika, _, noor, noor_id = two_who_know_each_other(client, stack)
        mika.send_json({"type": "set_dnd", "dnd": True})
        for socket in (mika, noor):
            assert socket.receive_json()["type"] == "player_dnd"

        act(mika, "wave", None)

        assert mika.receive_json() == {"type": "act_refused", "kind": "wave", "target": None, "reason": "quiet"}


def test_a_bonk_from_a_seat_is_refused_to_the_sender_only(client):
    with ExitStack() as stack:
        mika, mika_id, noor, noor_id = two_who_know_each_other(client, stack)
        sit(mika, "computer-1")
        for socket in (mika, noor):
            assert socket.receive_json() == {"type": "player_sat", "id": mika_id, "station": "computer-1"}

        act(mika, "bonk", noor_id)

        assert mika.receive_json() == {"type": "act_refused", "kind": "bonk", "target": noor_id, "reason": "seated"}
        # Noor was told nothing: Mika's wave from the seat is Noor's next
        # message.
        act(mika, "wave", noor_id)
        told = {"type": "player_acted", "id": mika_id, "kind": "wave", "target": noor_id}
        assert mika.receive_json() == told
        assert noor.receive_json() == told


def test_someone_who_stands_can_bonk_someone_who_sits(client):
    with ExitStack() as stack:
        mika, mika_id, noor, noor_id = two_who_know_each_other(client, stack)
        sit(noor, "computer-1")
        for socket in (mika, noor):
            assert socket.receive_json()["type"] == "player_sat"

        act(mika, "bonk", noor_id)

        told = {"type": "player_acted", "id": mika_id, "kind": "bonk", "target": noor_id}
        assert mika.receive_json() == told
        assert noor.receive_json() == told


# One message of every type that a joined browser may send, but leave, with
# what the server answers the sender. A type that is added to the parser is
# listed in welcome, so it must be added here too, and then the server must
# take it: none of these ends the connection.
EXAMPLES = {
    "move": ({"type": "move", "x": 1, "y": 2}, None),
    "ping": ({"type": "ping"}, "pong"),
    "sit": ({"type": "sit", "station": "computer-1"}, "player_sat"),
    "stand": ({"type": "stand", "x": 1, "y": 2}, None),
    "set_status": ({"type": "set_status", "status": "here"}, "player_status"),
    "act": ({"type": "act", "kind": "wave", "target": None}, "player_acted"),
    "set_dnd": ({"type": "set_dnd", "dnd": False}, "player_dnd"),
    "post_note": ({"type": "post_note", "text": "back at nine"}, "note_posted"),
    # No note has this id: a refusal is an answer too, and ends nothing.
    "erase_note": ({"type": "erase_note", "id": "n_00000000"}, "erase_refused"),
}


def test_welcome_lists_every_message_that_a_joined_browser_may_send_and_the_server_takes_each(client):
    assert set(protocol.ACCEPTS) == {*EXAMPLES, "leave"}
    with connect(client) as mika:
        assert join(mika, "Mika")["accepts"] == protocol.ACCEPTS

        for message, _ in EXAMPLES.values():
            mika.send_json(message)
        mika.send_json({"type": "leave"})

        answers = [answer for _, answer in EXAMPLES.values() if answer is not None]
        assert [mika.receive_json()["type"] for _ in answers] == answers
        with pytest.raises(WebSocketDisconnect) as closed:
            mika.receive_json()
        assert closed.value.code == 1000


# --- The board -----------------------------------------------------------------
#
# The notes that people leave for each other. tests/test_board.py tests the
# rules alone. The board goes by the time of day and makes the notes' ids, so
# these tests set a second clock by hand and hand out ids in a known order.

FACE = chr(0x1F600)  # one emoji: one character for the server, four bytes on the wire


@pytest.fixture
def time_of_day():
    """The time of day, which the board goes by. It stands still unless a test moves it."""
    time_of_day = Clock()
    time_of_day.now = 1_796_083_200.0  # 2026-12-01, 00:00 UTC
    return time_of_day


def numbered_ids():
    """Makes the note ids n_00000000, n_00000001 and so on."""
    return (f"n_{number:08x}" for number in range(10_000)).__next__


@pytest.fixture
def board_client(clock, time_of_day):
    with TestClient(create_app(clock=clock, board=Board(now=time_of_day, make_id=numbered_ids()))) as client:
        yield client


def post(socket, text):
    socket.send_json({"type": "post_note", "text": text})


def erase(socket, note_id):
    socket.send_json({"type": "erase_note", "id": note_id})


def posted(socket, text):
    """Post a note, wait for the answer, and return the note as the server told it.

    The wait matters where a test goes on with another socket or moves a
    clock: only then has the server handled the note.
    """
    post(socket, text)
    told = socket.receive_json()
    assert told["type"] == "note_posted"
    return told["note"]


def test_a_new_room_has_an_empty_board_and_welcome_lists_the_two_messages(board_client):
    with connect(board_client) as mika:
        welcome = join(mika, "Mika")

    assert welcome["notes"] == []
    assert {"post_note", "erase_note"} <= set(welcome["accepts"])


def test_a_note_is_told_to_everyone_also_to_the_player_who_wrote_it(board_client):
    with ExitStack() as stack:
        mika, mika_id, noor, _ = two_who_know_each_other(board_client, stack)

        post(mika, "exam on Friday at nine")

        told = {
            "type": "note_posted",
            "by": mika_id,
            "note": {"id": "n_00000000", "name": "Mika", "text": "exam on Friday at nine", "age": 0},
        }
        assert mika.receive_json() == told
        assert noor.receive_json() == told

        # Once each: what either of them gets next is the answer to its own ping.
        for socket in (mika, noor):
            socket.send_json({"type": "ping"})
            assert socket.receive_json() == {"type": "pong"}


def test_everyone_gets_the_cleaned_note_not_the_typed_one(board_client):
    with ExitStack() as stack:
        mika, _, noor, _ = two_who_know_each_other(board_client, stack)

        post(mika, "  pasted\ttext\n" + "x" * 100)

        kept = ("pasted text " + "x" * 100)[:MAX_NOTE_LENGTH]
        assert mika.receive_json()["note"]["text"] == kept
        assert noor.receive_json()["note"]["text"] == kept


def test_a_note_with_any_control_character_or_of_any_length_is_not_refused(board_client):
    with connect(board_client) as mika:
        join(mika, "Mika")

        assert posted(mika, "a\x00b\x7fc\x9fd")["text"] == "a b c d"
        assert posted(mika, "y" * 5000)["text"] == "y" * MAX_NOTE_LENGTH


def test_a_note_and_a_name_in_any_script_come_back_unchanged(board_client):
    with connect(board_client) as writer:
        join(writer, "小明")

        for text in ("周五九点考试，别迟到", "tea " + FACE, FACE * MAX_NOTE_LENGTH, "<b>not bold</b>"):
            note = posted(writer, text)
            assert (note["name"], note["text"]) == ("小明", text)


def test_a_note_carries_what_the_server_has_not_what_the_message_says(board_client):
    with connect(board_client) as mika:
        mika_id = join(mika, "  Mika  ")["you"]  # the room keeps the name without the spaces around it

        mika.send_json(
            {"type": "post_note", "text": "hello", "id": "n_ffffffff", "name": "Noor", "age": 99, "by": "p_0000"}
        )

        assert mika.receive_json() == {
            "type": "note_posted",
            "by": mika_id,
            "note": {"id": "n_00000000", "name": "Mika", "text": "hello", "age": 0},
        }


def test_an_empty_note_is_refused_to_the_writer_alone(board_client):
    with ExitStack() as stack:
        mika, _, noor, noor_id = two_who_know_each_other(board_client, stack)

        post(noor, " \n\t ")

        assert noor.receive_json() == {"type": "note_refused", "reason": "empty"}
        # Mika was told nothing of it: her next message is Noor's move. And
        # the refusal ends nothing for Noor: her next note goes on the board.
        noor.send_json({"type": "move", "x": 1, "y": 2})
        assert mika.receive_json() == {"type": "player_moved", "id": noor_id, "x": 1, "y": 2}
        post(noor, "hello")
        assert noor.receive_json()["type"] == "note_posted"
        assert mika.receive_json()["type"] == "note_posted"


def test_the_21st_note_is_refused_to_the_writer_alone_until_someone_erases_a_note(board_client):
    with ExitStack() as stack:
        mika, _, noor, noor_id = two_who_know_each_other(board_client, stack)
        for number in range(MAX_NOTES):
            post(mika, f"note {number}")
            for socket in (mika, noor):
                assert socket.receive_json()["type"] == "note_posted"

        post(noor, "one more")
        assert noor.receive_json() == {"type": "note_refused", "reason": "full"}

        # Mika was told nothing of the refusal: her next message is the note
        # that Noor erases to make room.
        erase(noor, "n_00000000")
        told = {"type": "note_erased", "by": noor_id, "id": "n_00000000"}
        assert noor.receive_json() == told
        assert mika.receive_json() == told
        post(noor, "one more")
        for socket in (noor, mika):
            assert socket.receive_json()["note"]["text"] == "one more"


def test_a_newcomer_gets_the_whole_board_in_welcome_oldest_first_with_the_age_of_each_note(board_client, time_of_day):
    with ExitStack() as stack:
        mika, _, noor, _ = two_who_know_each_other(board_client, stack)
        posted(mika, "first")
        time_of_day.now += 60.5
        posted(noor, "second")
        time_of_day.now += 3600
        posted(mika, "third")
        time_of_day.now += 5

        kai = stack.enter_context(connect(board_client))
        welcome = join(kai, "Kai")

        assert welcome["notes"] == [
            {"id": "n_00000000", "name": "Mika", "text": "first", "age": 3665},
            {"id": "n_00000001", "name": "Noor", "text": "second", "age": 3605},
            {"id": "n_00000002", "name": "Mika", "text": "third", "age": 5},
        ]


def test_the_notes_are_still_there_when_everyone_has_left_and_someone_comes(board_client, time_of_day):
    with connect(board_client) as mika:
        join(mika, "Mika")
        note = posted(mika, "back tomorrow")
    # Nobody is in the room now, and the server has forgotten the room.
    time_of_day.now += 3 * 86400 + 5

    with connect(board_client) as noor:
        welcome = join(noor, "Noor")

    assert welcome["players"] == []
    assert welcome["notes"] == [{**note, "age": 3 * 86400 + 5}]


def test_a_player_who_came_back_gets_the_board_like_anyone(board_client):
    with connect(board_client) as old, connect(board_client) as new:
        join_with_token(old, "Mika", MIKAS_TOKEN)
        note = posted(old, "hello")

        welcome = join_with_token(new, "Mika", MIKAS_TOKEN)

        assert welcome["notes"] == [note]


def test_erasing_is_told_to_everyone_and_anyone_can_erase_any_note(board_client):
    with ExitStack() as stack:
        mika, _, noor, noor_id = two_who_know_each_other(board_client, stack)
        note = posted(mika, "hello")
        assert noor.receive_json()["type"] == "note_posted"

        erase(noor, note["id"])  # Noor did not write it

        told = {"type": "note_erased", "by": noor_id, "id": note["id"]}
        assert noor.receive_json() == told
        assert mika.receive_json() == told
        # The note is off the board: a newcomer's welcome has none.
        kai = stack.enter_context(connect(board_client))
        assert join(kai, "Kai")["notes"] == []


def test_erasing_a_note_that_is_gone_is_refused_to_the_asker_alone(board_client):
    with ExitStack() as stack:
        mika, mika_id, noor, _ = two_who_know_each_other(board_client, stack)
        note = posted(mika, "hello")
        assert noor.receive_json()["type"] == "note_posted"
        erase(noor, note["id"])
        for socket in (noor, mika):
            assert socket.receive_json()["type"] == "note_erased"

        erase(mika, note["id"])  # Noor was faster

        assert mika.receive_json() == {"type": "erase_refused", "id": note["id"], "reason": "gone"}
        # Noor was told nothing of it: her next message is Mika's move.
        mika.send_json({"type": "move", "x": 1, "y": 2})
        assert noor.receive_json() == {"type": "player_moved", "id": mika_id, "x": 1, "y": 2}


def test_a_note_does_not_reach_another_room(board_client):
    with connect(board_client) as mika, connect(board_client, OTHER_ROOM) as noor:
        join(mika, "Mika")
        join(noor, "Noor")

        note = posted(mika, "hello")

        # Noor heard nothing of it: her own ping is answered next.
        noor.send_json({"type": "ping"})
        assert noor.receive_json() == {"type": "pong"}
        # From her room she cannot erase it either...
        erase(noor, note["id"])
        assert noor.receive_json() == {"type": "erase_refused", "id": note["id"], "reason": "gone"}
        # ...and whoever joins her room finds an empty board, while the note
        # is still on the board of Mika's room.
        with connect(board_client, OTHER_ROOM) as kai, connect(board_client) as lena:
            assert join(kai, "Kai")["notes"] == []
            assert join(lena, "Lena")["notes"] == [note]


def test_a_join_is_a_visit_and_a_board_that_nobody_visits_for_90_days_is_removed(board_client, time_of_day):
    day = 86400
    visited, forgotten, lived_in = ROOM, OTHER_ROOM, "a" * 32
    with connect(board_client, lived_in) as stays:
        join(stays, "Kai")
        kai_note = posted(stays, "I never leave this room")
        for room_id in (visited, forgotten):
            with connect(board_client, room_id) as mika:
                join(mika, "Mika")
                posted(mika, "hello")

        # Two months later someone looks into the first room, and writes nothing.
        time_of_day.now += 60 * day
        with connect(board_client, visited) as noor:
            assert len(join(noor, "Noor")["notes"]) == 1

        # Two more months. The day's first join, into any room, also removes
        # the boards that nobody visited for 90 days.
        time_of_day.now += 60 * day
        with connect(board_client, "b" * 32) as lena:
            assert join(lena, "Lena")["notes"] == []
        # The board of a room that has someone in it stays, however long ago
        # its last join was: Kai joined 120 days ago and is still there.
        with connect(board_client, lived_in) as noor:
            assert join(noor, "Noor")["notes"] == [{**kai_note, "age": 120 * day}]
        # The first room was visited 60 days ago: its board is still there.
        with connect(board_client, visited) as noor:
            assert [note["age"] for note in join(noor, "Noor")["notes"]] == [120 * day]
        # The second was not visited for 120 days: its board is gone.
        with connect(board_client, forgotten) as noor:
            assert join(noor, "Noor")["notes"] == []


class BrokenStore(MemoryStore):
    """A store whose disk is in trouble: every call fails."""

    def _fail(self, *args, **kwargs):
        raise StoreError("the disk is in trouble")

    notes = seen = add = remove = touch = count = sweep = _fail


def test_with_a_store_in_trouble_the_room_goes_on(clock):
    with TestClient(create_app(clock=clock, board=Board(BrokenStore()))) as client, ExitStack() as stack:
        mika = stack.enter_context(connect(client))
        noor = stack.enter_context(connect(client))
        # The board cannot be read: it is sent empty, and the join works.
        assert join(mika, "Mika")["notes"] == []
        noor_welcome = join(noor, "Noor")
        assert noor_welcome["notes"] == []
        assert mika.receive_json()["type"] == "player_joined"

        post(mika, "hello")
        assert mika.receive_json() == {"type": "note_refused", "reason": "unsaved"}
        erase(mika, "n_00000000")
        assert mika.receive_json() == {"type": "erase_refused", "id": "n_00000000", "reason": "unsaved"}

        # Noor was told nothing of either, and everything else works as
        # ever: Mika's seat is the next message of both.
        sit(mika, "computer-1")
        for socket in (mika, noor):
            assert socket.receive_json()["type"] == "player_sat"
        noor.send_json({"type": "move", "x": 1, "y": 2})
        assert mika.receive_json() == {"type": "player_moved", "id": noor_welcome["you"], "x": 1, "y": 2}


def test_a_note_from_a_player_whom_the_room_does_not_have_is_refused_as_unsaved(monkeypatch):
    # It cannot happen: a connection whose player has left handles no more
    # messages. If it ever did, the note would have no writer's name to carry.
    class Nameless(Rooms):
        def name_of(self, room_id, player_id):
            return None

    monkeypatch.setattr("app.main.Rooms", Nameless)
    with TestClient(create_app()) as client, connect(client) as mika:
        join(mika, "Mika")

        post(mika, "hello")

        assert mika.receive_json() == {"type": "note_refused", "reason": "unsaved"}
        # Nothing went on the board: the next join finds it empty.
        with connect(client) as noor:
            assert join(noor, "Noor")["notes"] == []


def test_the_welcome_of_a_full_room_with_a_full_board_of_the_longest_notes_is_one_small_frame(
    board_client, clock, time_of_day
):
    # A welcome is one message in a browser's outbox, however many notes it
    # holds. This is the biggest one: seven others with the longest names,
    # status texts and seat names, and a board full of the longest notes, in
    # emoji, which take four bytes each. With 30 notes on a board it would
    # be over 16 KiB.
    with ExitStack() as stack:
        for number in range(MAX_PLAYERS - 1):
            socket = stack.enter_context(connect(board_client))
            join(socket, FACE * MAX_NAME_LENGTH, x=1234, y=1234)
            socket.send_json({"type": "set_status", "status": FACE * MAX_STATUS_LENGTH})
            assert socket.receive_json()["type"] == "player_status"
            sit(socket, f"{number}".ljust(32, "a"))
            assert socket.receive_json()["type"] == "player_sat"
            if number == 0:
                for _ in range(MAX_NOTES):
                    posted(socket, FACE * MAX_NOTE_LENGTH)
        # Long ago, so that every time takes the most digits.
        clock.now += 90 * 86400
        time_of_day.now += 90 * 86400

        last = stack.enter_context(connect(board_client))
        last.send_json(join_message("Late"))
        frame = last.receive_text()

    welcome = json.loads(frame)
    assert (welcome["type"], len(welcome["players"]), len(welcome["notes"])) == ("welcome", MAX_PLAYERS - 1, MAX_NOTES)
    assert welcome["notes"][0] == {
        "id": "n_00000000",
        "name": FACE * MAX_NAME_LENGTH,
        "text": FACE * MAX_NOTE_LENGTH,
        "age": 90 * 86400,
    }
    assert len(frame.encode()) < 16 * 1024


# The same board with its notes in a SQLite file (tests/test_store.py tests
# the store alone). A store in trouble answers "unsaved" and fails no test by
# itself, so these put notes into a file through the endpoint and find them
# again. An app closes its file when its TestClient ends: that is the app's
# lifespan, and Windows cannot remove a file that is still open.


def file_app(path, clock, time_of_day):
    """An app that keeps its notes in this file, as the server's own app does with the file that BOARD_DB names."""
    return create_app(clock=clock, board=Board(open_store(str(path)), now=time_of_day, make_id=numbered_ids()))


def test_the_notes_in_a_file_are_still_there_when_the_server_has_started_again(tmp_path, clock, time_of_day):
    path = tmp_path / "board.db"
    with TestClient(file_app(path, clock, time_of_day)) as client, connect(client) as mika:
        join(mika, "小明")
        first = posted(mika, "back tomorrow")
        time_of_day.now += 60
        second = posted(mika, "周五九点考试 " + FACE)
        erased = posted(mika, "a note that is erased again")
        erase(mika, erased["id"])
        assert mika.receive_json()["type"] == "note_erased"
    # That server has stopped, and all that it kept in memory went with it.
    # An hour later another one starts on the same file, with a clock of its
    # own: only the time of day tells it how old a note is.
    time_of_day.now += 3600

    with TestClient(file_app(path, Clock(), time_of_day)) as client, connect(client) as noor:
        welcome = join(noor, "Noor")

        assert welcome["players"] == []
        assert welcome["notes"] == [{**first, "age": 3660}, {**second, "age": 3600}]
        # The new server makes its ids from the start again, and gives out
        # none that is on the board.
        assert (first["id"], second["id"]) == ("n_00000000", "n_00000001")
        assert posted(noor, "found them")["id"] == "n_00000002"


def test_health_says_where_the_notes_live(tmp_path):
    def board_of(app):
        with TestClient(app) as client:
            return client.get("/health").json()["board"]

    assert board_of(create_app()) == "memory"
    assert board_of(create_app(board=Board(open_store(str(tmp_path / "board.db"))))) == "file"
    # A file that the server cannot use: the notes live in memory, they are
    # lost when the server stops, and only this answer and the log say so.
    assert board_of(create_app(board=Board(open_store(str(tmp_path / "no such disk" / "board.db"))))) == "memory"


def test_the_file_is_closed_when_the_server_stops(tmp_path):
    path = tmp_path / "board.db"
    store = open_store(str(path))
    with TestClient(create_app(board=Board(store))) as client, connect(client) as mika:
        join(mika, "Mika")
        posted(mika, "hello")
        # The note is in SQLite's log, which lies beside the file.
        assert (tmp_path / "board.db-wal").stat().st_size > 0

    # Closed, SQLite has folded its log into the file and removed the log.
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["board.db"]
    with pytest.raises(StoreError):
        store.notes(ROOM)


def test_while_the_file_cannot_be_written_notes_are_refused_and_the_room_goes_on(tmp_path, clock, time_of_day):
    path = tmp_path / "board.db"
    with TestClient(file_app(path, clock, time_of_day)) as client, ExitStack() as stack:
        mika, _, noor, _ = two_who_know_each_other(client, stack)
        note = posted(mika, "hello")
        assert noor.receive_json()["type"] == "note_posted"
        # Someone else is in the middle of a change to the file: the owner,
        # with the sqlite3 shell. The server waits a fifth of a second for
        # the file, and then answers.
        owner = sqlite3.connect(path, isolation_level=None)
        stack.callback(owner.close)
        owner.execute("BEGIN IMMEDIATE")

        post(mika, "one more")
        assert mika.receive_json() == {"type": "note_refused", "reason": "unsaved"}
        erase(mika, note["id"])
        assert mika.receive_json() == {"type": "erase_refused", "id": note["id"], "reason": "unsaved"}

        # The board can still be read: a newcomer gets it. And Noor was told
        # nothing of the two refusals: the newcomer is her next message.
        kai = stack.enter_context(connect(client))
        assert join(kai, "Kai")["notes"] == [note]
        for socket in (mika, noor):
            assert socket.receive_json()["type"] == "player_joined"

        # The file is free again, and so is the board.
        owner.execute("ROLLBACK")
        post(mika, "one more")
        for socket in (mika, noor, kai):
            assert socket.receive_json()["note"]["text"] == "one more"


# --- Ping --------------------------------------------------------------------


def test_ping_is_answered_with_pong_to_the_sender_only(client):
    with connect(client) as mika, connect(client) as noor:
        join(mika, "Mika")
        noor_id = join(noor, "Noor")["you"]
        assert mika.receive_json()["type"] == "player_joined"

        noor.send_json({"type": "ping"})
        assert noor.receive_json() == {"type": "pong"}

        # Mika was not sent the pong: her next message is Noor's move.
        noor.send_json({"type": "move", "x": 1, "y": 2})
        assert mika.receive_json() == {"type": "player_moved", "id": noor_id, "x": 1, "y": 2}


# --- Bad messages ------------------------------------------------------------


@pytest.mark.parametrize(
    "first",
    [
        {"type": "move", "x": 1, "y": 2},
        {"type": "ping"},
        {"type": "sit", "station": "computer-1"},
        {"type": "stand", "x": 1, "y": 2},
        {"type": "set_status", "status": "early"},
        {"type": "act", "kind": "wave", "target": None},
        {"type": "set_dnd", "dnd": True},
        {"type": "leave"},
        {"type": "post_note", "text": "early"},
        {"type": "erase_note", "id": "n_00000000"},
    ],
    ids=["move", "ping", "sit", "stand", "set_status", "act", "set_dnd", "leave", "post_note", "erase_note"],
)
def test_the_first_message_must_be_join(client, first):
    with connect(client) as socket:
        socket.send_json(first)
        expect_refusal(socket, "bad_message", 4000)


@pytest.mark.parametrize(
    "name",
    ["", "x" * 21, 5],
    ids=["empty", "21 characters", "not a string"],
)
def test_join_with_a_bad_name_is_refused(client, name):
    with connect(client) as socket:
        socket.send_json(join_message(name))
        expect_refusal(socket, "bad_message", 4000)


def test_join_with_half_an_emoji_in_the_name_is_refused(client):
    # JSON allows this escape, but the server's JSON reader does not take a
    # surrogate without its partner. The browser never sends one.
    with connect(client) as socket:
        socket.send_text('{"type": "join", "name": "Mi\\ud83d", "x": 0, "y": 0}')
        expect_refusal(socket, "bad_message", 4000)


@pytest.mark.parametrize(
    "room_id",
    ["not-a-room-id", ROOM.upper(), ROOM[:-1]],
    ids=["words", "upper case", "31 characters"],
)
def test_join_into_a_malformed_room_id_is_refused(client, room_id):
    with connect(client, room_id) as socket:
        socket.send_json(join_message("Mika"))
        expect_refusal(socket, "bad_message", 4000)


# What a joined player must not send, as the raw text of the frame.
BAD_MESSAGES = {
    "not JSON": "hello",
    "a JSON array": '["move", 1, 2]',
    "an unknown type": '{"type": "dance"}',
    "a missing x": '{"type": "move", "y": 0}',
    "x as a string": '{"type": "move", "x": "12", "y": 0}',
    "x as true": '{"type": "move", "x": true, "y": 0}',
    "x as null": '{"type": "move", "x": null, "y": 0}',
    "x too large to be finite": '{"type":"move","x":1e999,"y":0}',
    "x as NaN": '{"type": "move", "x": NaN, "y": 0}',
    "a second join": '{"type": "join", "name": "Again", "x": 0, "y": 0}',
    "sit without a seat name": '{"type": "sit"}',
    "a seat name as a number": '{"type": "sit", "station": 5}',
    "a seat name as null": '{"type": "sit", "station": null}',
    "an empty seat name": '{"type": "sit", "station": ""}',
    "a seat name with a capital": '{"type": "sit", "station": "Computer-1"}',
    "a seat name of 33 characters": '{"type": "sit", "station": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}',
    "stand without a position": '{"type": "stand"}',
    "stand without y": '{"type": "stand", "x": 1}',
    "stand with x as a string": '{"type": "stand", "x": "1", "y": 2}',
    "stand with x as NaN": '{"type": "stand", "x": NaN, "y": 0}',
    "set_status without a text": '{"type": "set_status"}',
    "a status text as a number": '{"type": "set_status", "status": 5}',
    "a status text as null": '{"type": "set_status", "status": null}',
    "a status text as a list": '{"type": "set_status", "status": ["reading"]}',
    # See test_join_with_half_an_emoji_in_the_name_is_refused. If the reader
    # ever takes this text, the server keeps a text that it cannot send on.
    "half an emoji in a status text": '{"type": "set_status", "status": "tea \\ud83d"}',
    "act without a kind": '{"type": "act", "target": null}',
    "a kind as a number": '{"type": "act", "kind": 5, "target": null}',
    "a kind as null": '{"type": "act", "kind": null, "target": null}',
    "a kind with a capital": '{"type": "act", "kind": "Wave", "target": null}',
    "a kind of 33 characters": '{"type": "act", "kind": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "target": null}',
    "act without a target": '{"type": "act", "kind": "wave"}',
    "a target as a number": '{"type": "act", "kind": "wave", "target": 5}',
    "a target as a list": '{"type": "act", "kind": "wave", "target": ["p_aaaa"]}',
    "a target of the wrong form": '{"type": "act", "kind": "wave", "target": "Mika"}',
    "set_dnd without dnd": '{"type": "set_dnd"}',
    "dnd as a number": '{"type": "set_dnd", "dnd": 1}',
    "dnd as a string": '{"type": "set_dnd", "dnd": "true"}',
    "dnd as null": '{"type": "set_dnd", "dnd": null}',
    "post_note without a text": '{"type": "post_note"}',
    "a note as a number": '{"type": "post_note", "text": 5}',
    "a note as null": '{"type": "post_note", "text": null}',
    "a note as a list": '{"type": "post_note", "text": ["hello"]}',
    # As for a status text: the page mends half an emoji before it sends.
    "half an emoji in a note": '{"type": "post_note", "text": "tea \\ud83d"}',
    "erase_note without an id": '{"type": "erase_note"}',
    "a note id as a number": '{"type": "erase_note", "id": 5}',
    "a note id as null": '{"type": "erase_note", "id": null}',
    "a note id as a list": '{"type": "erase_note", "id": ["n_3f9a2c1b"]}',
    "a player id in place of a note id": '{"type": "erase_note", "id": "p_3f9a"}',
    "a note id with capitals": '{"type": "erase_note", "id": "n_3F9A2C1B"}',
    "a note id of 9 hex characters": '{"type": "erase_note", "id": "n_3f9a2c1b0"}',
    "an empty note id": '{"type": "erase_note", "id": ""}',
}


@pytest.mark.parametrize("text", BAD_MESSAGES.values(), ids=BAD_MESSAGES.keys())
def test_a_bad_message_ends_the_connection_and_the_others_see_a_leave(client, text):
    with connect(client) as watcher, connect(client) as sender:
        join(watcher, "Watcher")
        sender_id = join(sender, "Sender")["you"]
        assert watcher.receive_json()["type"] == "player_joined"

        sender.send_text(text)

        expect_refusal(sender, "bad_message", 4000)
        assert watcher.receive_json() == {"type": "player_left", "id": sender_id}


def test_a_binary_frame_is_a_bad_message(client):
    with connect(client) as watcher, connect(client) as sender:
        join(watcher, "Watcher")
        sender_id = join(sender, "Sender")["you"]
        assert watcher.receive_json()["type"] == "player_joined"

        sender.send_bytes(b'{"type": "ping"}')  # a fine message, in the wrong kind of frame

        expect_refusal(sender, "bad_message", 4000)
        assert watcher.receive_json() == {"type": "player_left", "id": sender_id}


def test_a_binary_frame_as_the_first_message_is_a_bad_message(client):
    with connect(client) as socket:
        socket.send_bytes(json.dumps(join_message("Mika")).encode())
        expect_refusal(socket, "bad_message", 4000)


# --- A full room -------------------------------------------------------------


def test_the_ninth_player_is_refused_and_the_eight_hear_nothing(client):
    with ExitStack() as stack:
        sockets, ids = fill_room(client, stack)

        with connect(client) as ninth:
            ninth.send_json(join_message("Ninth"))
            expect_refusal(ninth, "room_full", 4001)

        # Had the eight been told anything about the ninth, it would be their
        # next message. Their next message is a move that came afterwards.
        sockets[0].send_json({"type": "move", "x": 1, "y": 2})
        for socket in sockets[1:]:
            assert socket.receive_json() == {"type": "player_moved", "id": ids[0], "x": 1, "y": 2}
        sockets[1].send_json({"type": "move", "x": 3, "y": 4})
        assert sockets[0].receive_json() == {"type": "player_moved", "id": ids[1], "x": 3, "y": 4}


def test_a_new_player_can_join_once_one_of_the_eight_has_left(client):
    with ExitStack() as stack:
        sockets, ids = fill_room(client, stack, players=MAX_PLAYERS - 1)

        with connect(client) as eighth:
            eighth_id = join(eighth, "Eighth")["you"]
            for socket in sockets:
                assert socket.receive_json()["type"] == "player_joined"

        for socket in sockets:
            assert socket.receive_json() == {"type": "player_left", "id": eighth_id}

        with connect(client) as newcomer:
            welcome = join(newcomer, "Newcomer")
            assert [player["id"] for player in welcome["players"]] == ids


def test_a_socket_that_has_not_joined_does_not_count_towards_the_eight(client):
    with ExitStack() as stack:
        stack.enter_context(connect(client))  # connected to the room, but never joins

        fill_room(client, stack)  # all eight still get their welcome


# --- The outbox, without a network -------------------------------------------
#
# A Connection needs a socket to write to and a handler task to cancel. These
# stand in for the two.


class FakeSocket:
    """Remembers what was sent to it."""

    def __init__(self):
        self.sent = []

    async def send_json(self, message):
        self.sent.append(message)


class BrokenSocket:
    """Every send to it fails with the error it was given."""

    def __init__(self, error):
        self.error = error

    async def send_json(self, message):
        raise self.error


async def wait_for_a_message():
    """Stands in for a handler: an endpoint that waits for its browser's next message."""
    await asyncio.Event().wait()


async def until(condition):
    """Let the other tasks run until the condition holds. Gives up instead of hanging."""
    async with asyncio.timeout(PATIENCE):
        while not condition():
            await asyncio.sleep(0)


def test_the_writer_sends_queued_messages_in_order():
    async def scenario():
        socket = FakeSocket()
        connection = Connection(socket, asyncio.current_task())

        for number in range(5):
            connection.send({"number": number})
        assert socket.sent == []  # send() only queues: nothing has gone out yet

        connection.start_writer()
        await until(lambda: len(socket.sent) == 5)
        await connection.stop_writer()
        return socket.sent

    assert asyncio.run(scenario()) == [{"number": number} for number in range(5)]


def test_a_full_outbox_cancels_its_own_handler_and_nobody_elses():
    async def scenario():
        stuck_handler = asyncio.create_task(wait_for_a_message())
        other_handler = asyncio.create_task(wait_for_a_message())
        # No writer is started for "stuck": like the outbox of a browser that
        # has stopped reading, nothing empties it.
        stuck = Connection(FakeSocket(), stuck_handler, outbox_size=2)
        other_socket = FakeSocket()
        other = Connection(other_socket, other_handler, outbox_size=2)
        other.start_writer()

        for number in range(3):  # one more than the outbox holds
            stuck.send({"number": number})
        other.send({"number": 0})

        await until(stuck_handler.done)
        await until(lambda: other_socket.sent == [{"number": 0}])
        assert stuck_handler.cancelled()
        assert not other_handler.done()
        await other.stop_writer()

    asyncio.run(scenario())


def test_a_socket_that_fails_does_not_affect_another_connection():
    async def scenario():
        broken_handler = asyncio.create_task(wait_for_a_message())
        other_handler = asyncio.create_task(wait_for_a_message())
        broken = Connection(BrokenSocket(RuntimeError("boom")), broken_handler)
        other_socket = FakeSocket()
        other = Connection(other_socket, other_handler)
        broken.start_writer()
        other.start_writer()

        for connection in (broken, other):  # the same news for both, like a broadcast
            connection.send({"type": "pong"})

        await until(lambda: other_socket.sent == [{"type": "pong"}])
        assert not other_handler.done()
        await broken.stop_writer()  # takes the failure with it: nothing is raised here
        await other.stop_writer()

    asyncio.run(scenario())


def test_a_socket_whose_browser_is_gone_cancels_its_own_handler():
    async def scenario():
        handler = asyncio.create_task(wait_for_a_message())
        # WebSocketDisconnect is how Starlette reports a send to a lost connection.
        connection = Connection(BrokenSocket(WebSocketDisconnect(1006)), handler)
        connection.start_writer()

        connection.send({"type": "pong"})

        await until(handler.done)
        assert handler.cancelled()
        await connection.stop_writer()

    asyncio.run(scenario())


# --- Browsers the TestClient cannot play -------------------------------------
#
# The TestClient takes every message the server sends at once. It cannot be a
# browser that has stopped reading, or one whose connection has died.
# FakeBrowser can: it talks to the app the way uvicorn does (ASGI: the app is
# given one function to receive with and one to send with), with no network
# in between.


class FakeBrowser:
    def __init__(self, reads=True, connected=True):
        self.reads = reads  # False: nothing the server sends is ever taken
        self.connected = connected  # False: everything the server sends fails
        self.task = None  # the app, serving this browser
        self._to_server = asyncio.Queue()
        self._from_server = asyncio.Queue()

    async def open(self, app, room_id=ROOM):
        """Connect to a room and wait until the server has accepted the socket."""
        scope = {
            "type": "websocket",
            "path": f"/ws/rooms/{room_id}",
            "headers": [],
            "query_string": b"",
        }
        self._to_server.put_nowait({"type": "websocket.connect"})
        self.task = asyncio.create_task(app(scope, self._to_server.get, self._take))
        assert (await self._next())["type"] == "websocket.accept"

    def say(self, message):
        self._to_server.put_nowait({"type": "websocket.receive", "text": json.dumps(message)})

    def hang_up(self):
        self._to_server.put_nowait({"type": "websocket.disconnect", "code": 1000})

    async def hear(self):
        """The next message from the server."""
        return json.loads((await self._next())["text"])

    async def closed(self):
        """Wait until the app has stopped serving this browser.

        Fails if the app still serves it after PATIENCE seconds. Raises what
        the app raised, if it did. A server would log that as an error, so a
        test that gets past this line saw a quiet end.
        """
        # asyncio.wait() and not asyncio.wait_for(): wait_for() cancels the
        # task when the time is up, and the app takes a cancellation as an
        # ordinary end. The wait itself would then end the connection.
        done, _ = await asyncio.wait({self.task}, timeout=PATIENCE)
        assert done, "the app still serves this browser"
        self.task.result()

    def heard_nothing_more(self):
        """True when the server has sent nothing that a test has not taken yet."""
        return self._from_server.empty()

    async def _next(self):
        return await asyncio.wait_for(self._from_server.get(), PATIENCE)

    async def _take(self, message):
        """What the app calls to send this browser something."""
        if message["type"] == "websocket.send":
            if not self.reads:
                await asyncio.Event().wait()  # never returns
            if not self.connected:
                raise OSError("connection lost")  # how uvicorn reports it
        self._from_server.put_nowait(message)


def only_this_test_is_still_running():
    """True when no task is left over: every writer has been stopped."""
    return asyncio.all_tasks() == {asyncio.current_task()}


def test_a_browser_that_stops_reading_is_made_to_leave():
    async def scenario():
        app = create_app()
        mover, sleeper = FakeBrowser(), FakeBrowser(reads=False)
        await mover.open(app)
        mover.say(join_message("Mover"))
        assert (await mover.hear())["type"] == "welcome"
        await sleeper.open(app)
        sleeper.say(join_message("Sleeper"))
        sleeper_id = (await mover.hear())["player"]["id"]

        # Nothing takes the sleeper's messages, so they pile up in its outbox
        # until one does not fit any more.
        for step in range(OUTBOX_SIZE + 10):
            mover.say({"type": "move", "x": step, "y": 0})

        assert await mover.hear() == {"type": "player_left", "id": sleeper_id}
        await sleeper.closed()
        mover.hang_up()
        await mover.closed()
        assert only_this_test_is_still_running()

    asyncio.run(scenario())


def test_a_browser_whose_connection_died_leaves_quietly():
    async def scenario():
        app = create_app()
        watcher, gone = FakeBrowser(), FakeBrowser(connected=False)
        await watcher.open(app)
        watcher.say(join_message("Watcher"))
        assert (await watcher.hear())["type"] == "welcome"
        await gone.open(app)
        gone.say(join_message("Gone"))
        gone_id = (await watcher.hear())["player"]["id"]

        # The welcome cannot be delivered, and that ends the connection.
        assert await watcher.hear() == {"type": "player_left", "id": gone_id}
        await gone.closed()
        watcher.hang_up()
        await watcher.closed()
        assert only_this_test_is_still_running()

    asyncio.run(scenario())


def test_an_error_that_cannot_be_delivered_is_dropped_quietly():
    async def scenario():
        app = create_app()
        watcher, sender = FakeBrowser(), FakeBrowser()
        await watcher.open(app)
        watcher.say(join_message("Watcher"))
        assert (await watcher.hear())["type"] == "welcome"
        await sender.open(app)
        sender.say(join_message("Sender"))
        sender_id = (await sender.hear())["you"]
        assert (await watcher.hear())["type"] == "player_joined"

        sender.connected = False  # the connection dies...
        sender.say({"type": "dance"})  # ...with a bad message still on its way in

        assert await watcher.hear() == {"type": "player_left", "id": sender_id}
        await sender.closed()
        watcher.hang_up()
        await watcher.closed()
        assert only_this_test_is_still_running()

    asyncio.run(scenario())


def test_coming_back_ends_the_old_connection_without_a_word():
    async def scenario():
        app = create_app()
        watcher, old, new = FakeBrowser(), FakeBrowser(), FakeBrowser()
        await watcher.open(app)
        watcher.say(join_message("Watcher"))
        assert (await watcher.hear())["type"] == "welcome"
        await old.open(app)
        old.say({**join_message("Mika"), "token": MIKAS_TOKEN})
        old_welcome = await old.hear()
        assert (await watcher.hear())["type"] == "player_joined"

        # The page comes back while the server still serves its old connection.
        await new.open(app)
        new.say({**join_message("Mika"), "token": MIKAS_TOKEN})
        new_welcome = await new.hear()

        assert await watcher.hear() == {"type": "player_left", "id": old_welcome["you"]}
        joined = await watcher.hear()
        assert (joined["type"], joined["player"]["id"]) == ("player_joined", new_welcome["you"])
        # The server stopped serving the old connection, and sent it nothing more.
        await old.closed()
        assert old.heard_nothing_more()

        # That end took nobody out of the room and told nobody anything: the
        # new player is still served, and its move is the watcher's next message.
        new.say({"type": "move", "x": 5, "y": 6})
        assert await watcher.hear() == {
            "type": "player_moved",
            "id": new_welcome["you"],
            "x": 5,
            "y": 6,
        }

        for browser in (new, watcher):
            browser.hang_up()
            await browser.closed()
        assert only_this_test_is_still_running()

    asyncio.run(scenario())


def test_the_late_end_of_an_old_connection_takes_out_nobody_else(monkeypatch):
    # Player ids are given out again. The handler of an old connection ends a
    # moment after its player's place was taken. Whoever has drawn the old
    # player's id by then must stay in the room.
    ids = iter(["p_0001", "p_aaaa", "p_bbbb", "p_aaaa"])
    monkeypatch.setattr(
        "app.main.Rooms", lambda clock: Rooms(make_id=lambda: next(ids), clock=clock)
    )

    async def scenario():
        app = create_app()
        watcher, old, new, stranger = (FakeBrowser() for _ in range(4))
        await watcher.open(app)
        watcher.say(join_message("Watcher"))
        assert (await watcher.hear())["you"] == "p_0001"
        await old.open(app)
        old.say({**join_message("Mika"), "token": MIKAS_TOKEN})
        assert (await old.hear())["you"] == "p_aaaa"
        assert (await watcher.hear())["type"] == "player_joined"
        await new.open(app)
        await stranger.open(app)

        # In one turn of the loop: the join that takes the old player's place
        # (the old handler is cancelled, but has not run yet), and a
        # stranger's join that draws the old player's id.
        new.say({**join_message("Mika"), "token": MIKAS_TOKEN})
        stranger.say(join_message("Stranger"))
        assert (await new.hear())["you"] == "p_bbbb"
        assert (await stranger.hear())["you"] == "p_aaaa"
        await old.closed()

        told = [await watcher.hear() for _ in range(3)]
        assert [message["type"] for message in told] == [
            "player_left",
            "player_joined",
            "player_joined",
        ]
        # The stranger is still served: its move is the watcher's next message.
        stranger.say({"type": "move", "x": 9, "y": 9})
        assert await watcher.hear() == {"type": "player_moved", "id": "p_aaaa", "x": 9, "y": 9}

        for browser in (new, stranger, watcher):
            browser.hang_up()
            await browser.closed()
        assert only_this_test_is_still_running()

    asyncio.run(scenario())
