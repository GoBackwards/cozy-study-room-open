"""The web server: /health, /stats, and the WebSocket endpoint that a room is shared over.

This is the only file that touches a WebSocket. The message shapes live in
protocol.py and the rules in rooms.py and board.py; this file accepts
connections and passes messages along. It also tells stats.py who came and
went, and now and then hands its counts to their file.
"""

import asyncio
import json
import logging
import os
import time
from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response, WebSocket, WebSocketDisconnect

from app import protocol
from app.board import ERASED, UNSAVED, Board
from app.rooms import ACTED, KEPT, SAT, BadInput, RoomFull, Rooms
from app.stats import Stats
from app.store import CountsFile, open_counts, open_store

# uvicorn's own logger: the server shows its lines.
log = logging.getLogger("uvicorn.error")

# How many messages may wait for one browser. In a full room where everyone
# walks, a browser is sent about 70 messages a second, so one that is this far
# behind has stopped reading.
OUTBOX_SIZE = 256

# Seconds between two looks at the counts (stats.py), where they have a file:
# what changed since the last look is saved then. A server that is killed
# loses the counts of this long at most; one that is stopped saves them first.
SAVE_COUNTS_EVERY = 60.0


class BadMessage(Exception):
    """The browser sent something that is not a valid message at this point."""


class Connection:
    """One joined browser: its socket, and an outbox of messages on their way to it.

    Nobody sends to a joined browser directly. A message is put in the
    browser's outbox, and that browser's own writer task sends it. Why:

    1. Queueing never waits. Telling a room about a join, a move or a leave is
       therefore one step with no await in the middle: welcome is always
       first, and nothing can slip in between a change and the news about it.
    2. A browser that is slow, asleep or in the middle of closing cannot hold
       up anyone else. A direct send to a socket that is closing would suspend
       the sender until the connection is torn down, which can take seconds.
    3. A send that fails does so in the writer of the browser it was meant
       for, never inside the handler of the player who caused the message.

    A connection is ended by cancelling its handler, the task that reads this
    browser's messages: when it can no longer be written to, and when a newer
    connection of the same page takes its player's place. The handler then
    cleans up, like at any other end of a connection.
    """

    def __init__(
        self, websocket: WebSocket, handler: asyncio.Task, outbox_size: int = OUTBOX_SIZE
    ) -> None:
        self._websocket = websocket
        self._handler = handler
        self._outbox: asyncio.Queue[dict] = asyncio.Queue(maxsize=outbox_size)
        self._writer: asyncio.Task | None = None

    def send(self, message: dict) -> None:
        """Queue a message for this browser. Never waits."""
        try:
            self._outbox.put_nowait(message)
        except asyncio.QueueFull:
            # This browser stopped reading long ago. Once it has been made to
            # leave, it can reconnect and get a fresh welcome.
            self._handler.cancel()

    def end(self) -> None:
        """End this connection. Never waits: the handler stops when it next waits."""
        self._handler.cancel()

    def start_writer(self) -> None:
        self._writer = asyncio.create_task(self._write_outbox())

    async def stop_writer(self) -> None:
        self._writer.cancel()
        # gather() takes whatever the writer ended with, a cancellation or a
        # failed send, so asyncio never has an unretrieved exception to report.
        await asyncio.gather(self._writer, return_exceptions=True)

    async def _write_outbox(self) -> None:
        try:
            while True:
                message = await self._outbox.get()
                await self._websocket.send_json(message)
        except WebSocketDisconnect:
            # The browser is gone. After a failed send Starlette refuses to
            # read from the socket as well, so the handler must not go on
            # reading: a message that was still on its way in would end it
            # with a RuntimeError and a traceback in the server log.
            self._handler.cancel()


async def read_message(websocket: WebSocket) -> protocol.BrowserMessage:
    """Wait for the browser's next message. Anything unexpected is a BadMessage."""
    try:
        text = await websocket.receive_text()
    except KeyError:
        # A binary frame carries no "text", and receive_text() trips over that.
        raise BadMessage("a frame that is not text") from None
    message = protocol.parse(text)
    if message is None:
        raise BadMessage("text that is not a valid message")
    return message


async def say_goodbye(websocket: WebSocket) -> None:
    """Close the socket of a page that said it is leaving, as an ordinary end (code 1000)."""
    try:
        await websocket.close(1000)
    except (WebSocketDisconnect, RuntimeError):
        pass  # The page is already gone.


async def refuse(websocket: WebSocket, code: str) -> None:
    """Tell the browser why it is turned away, then close the socket.

    The close matters. A socket that simply ends reaches the browser as code
    1006, which it cannot tell from a network drop, so it would reconnect and
    run into the same error again.
    """
    try:
        await websocket.send_json(protocol.error(code))
        await websocket.close(protocol.CLOSE_CODES[code], reason=code)
    except (WebSocketDisconnect, RuntimeError):
        pass  # The browser is already gone, so there is nobody left to tell.


def create_app(
    clock: Callable[[], float] = time.monotonic,
    board: Board | None = None,
    counts: CountsFile | None = None,
    time_of_day: Callable[[], float] = time.time,
    save_counts_every: float = SAVE_COUNTS_EVERY,
) -> FastAPI:
    # The boards of the rooms. Without one, the notes live in this app's
    # memory: every test gets empty boards, and none of them needs a disk.
    board = board if board is not None else Board()
    # The server's counts. Without a file they live in this app's memory;
    # with one they go on from the days that the file holds. A test can say
    # what day it is.
    saved = counts.read() if counts is not None else None
    stats = Stats(now=time_of_day, saved=saved)
    if saved is not None and stats.days_taken == 0:
        # The file is JSON and holds no day that can be used: another
        # version's file after a roll back, for example. It is kept, under
        # another name, and not written over.
        counts.set_aside("has another form than this server's counts")
    saved_version = stats.version  # the stats.version that the file holds

    async def save_counts() -> None:
        """Save the counts, if they changed since they were last saved.

        The write runs in a thread of its own: no room waits for the disk.
        What is written was taken in one step before it, so the thread
        touches nothing that the rooms change.
        """
        nonlocal saved_version
        to_save, version = stats.to_save(), stats.version
        if version != saved_version and await asyncio.to_thread(counts.write, to_save):
            saved_version = version

    async def save_counts_now_and_then(stopping: asyncio.Event) -> None:
        """Save the counts every while, and a last time when the server stops.

        Every save is made here, one after the other, and none is cut off:
        a write that was cut off would go on in its thread, and could then
        put its older counts over the last save.
        """
        while True:
            try:
                await asyncio.wait_for(stopping.wait(), save_counts_every)
            except asyncio.TimeoutError:
                pass
            # Asked before the save and not after it: the server may stop
            # while a save is in its thread, and that save is not the last.
            last = stopping.is_set()
            try:
                await save_counts()
            except Exception:
                # Nothing that is known to end up here: CountsFile.write()
                # raises nothing. But this task must outlive whatever does.
                log.exception("counts: saving them failed")
            if last:
                return

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        stopping = asyncio.Event()
        saver = None if counts is None else asyncio.create_task(save_counts_now_and_then(stopping))
        yield
        # The server stops. The saver ends the write that is under way, if
        # there is one, and then saves the counts a last time.
        try:
            if saver is not None:
                stopping.set()
                await saver
        except Exception:
            # Nothing that is known to end up here. But the board's file is
            # closed below whatever the counts do.
            log.exception("counts: saving them at the end failed")
        # A store in a file is closed, so that SQLite folds its log into the
        # file. The notes do not depend on it: a server that is killed loses
        # none that it had told the room about.
        board.store.close()

    application = FastAPI(lifespan=lifespan)

    # Made here and not at module level, so that every test gets an empty app.
    # A test can also hand in its own clock, to say how long someone has sat.
    rooms = Rooms(clock=clock)
    connections: dict[str, dict[str, Connection]] = {}  # room id -> player id -> Connection

    def count(happened: Callable[..., None], *what: object) -> None:
        """Tell the counts what happened, and how many people and rooms there are now.

        Never raises: a count is never worth a join. add_player() and
        remove_player() call this with the room changed already, and an
        error out of them would leave a player in the room without a
        connection, for ever.
        """
        try:
            happened(*what, sum(len(room) for room in connections.values()), len(connections))
        except Exception:
            log.exception("counts: one could not be counted")

    def broadcast(room_id: str, message: dict, skip: str | None = None) -> None:
        """Queue a message for everyone in a room, except the player to skip."""
        for player_id, connection in connections.get(room_id, {}).items():
            if player_id != skip:
                connection.send(message)

    def add_player(
        room_id: str, join: protocol.Join, websocket: WebSocket
    ) -> tuple[str, Connection]:
        """Let a player into the room and tell everyone.

        A plain def, not an async one: it cannot await, so no other message is
        handled between the room changing and the news about it going out.
        """
        came_back = rooms.rejoin(room_id, join.token, join.name, join.x, join.y, join.dnd, join.look)
        if came_back is None:
            player, others = rooms.join(room_id, join.name, join.x, join.y, join.token, join.dnd, join.look)
        else:
            # This page was here a moment ago, and the server has not yet
            # noticed that its old connection is dead. The old player goes
            # and its connection ends, in this same step: the others never
            # see the same person twice.
            player, others, old = came_back
            connections[room_id].pop(old.id).end()
            broadcast(room_id, protocol.player_left(old.id))

        connection = Connection(websocket, asyncio.current_task())
        me = rooms.as_message(player)
        # The board is read in this same step: welcome holds every note that
        # was posted before it, and every later one comes as note_posted, so
        # nothing is lost or doubled in between. Neither call raises: with a
        # store in trouble the board is sent empty (board.py). A player that
        # is in the room without a connection would stay there for ever.
        board.visit(room_id, rooms.room_ids())
        notes = board.notes(room_id)
        connection.send(protocol.welcome(me, [rooms.as_message(other) for other in others], notes))
        broadcast(room_id, protocol.player_joined(me))
        opened = room_id not in connections
        connections.setdefault(room_id, {})[player.id] = connection
        connection.start_writer()
        if came_back is None:
            # Someone new, and not a page that took its old place: there
            # nobody came, and the room was never empty (stats.py).
            count(stats.entered, room_id, player.token, opened)
        return player.id, connection

    def remove_player(room_id: str, player_id: str, connection: Connection) -> None:
        """Take a player out of the room and tell the others. Also a plain def.

        Does nothing for a connection whose player's place a newer connection
        took: that player has left already, and the others were told.
        """
        if connections.get(room_id, {}).get(player_id) is not connection:
            return
        rooms.leave(room_id, player_id)
        del connections[room_id][player_id]
        if not connections[room_id]:
            del connections[room_id]
        broadcast(room_id, protocol.player_left(player_id))
        count(stats.left)

    async def handle_messages(
        room_id: str, player_id: str, connection: Connection, websocket: WebSocket
    ) -> bool:
        """Pass a joined player's messages along until the connection ends.

        Each message is handled in one step with no await in it: the room
        changes and the news about it goes out before another message is read.
        Returns True when the page said that it is leaving.
        """
        try:
            while True:
                message = await read_message(websocket)
                if isinstance(message, protocol.Move):
                    # Not passed on for a player who sits: see Rooms.move().
                    if rooms.move(room_id, player_id, message.x, message.y):
                        moved = protocol.player_moved(player_id, message.x, message.y)
                        broadcast(room_id, moved, skip=player_id)
                elif isinstance(message, protocol.Sit):
                    outcome = rooms.sit(room_id, player_id, message.station)
                    sat = protocol.player_sat(player_id, message.station)
                    if outcome == SAT:
                        # Also to the player who asked: this is its answer.
                        broadcast(room_id, sat)
                    elif outcome == KEPT:
                        connection.send(sat)
                    else:
                        connection.send(protocol.sit_refused(message.station))
                elif isinstance(message, protocol.Stand):
                    if rooms.stand(room_id, player_id, message.x, message.y):
                        stood = protocol.player_stood(player_id, message.x, message.y)
                    else:
                        # Standing up without a seat is a move.
                        stood = protocol.player_moved(player_id, message.x, message.y)
                    broadcast(room_id, stood, skip=player_id)
                elif isinstance(message, protocol.SetStatus):
                    status = rooms.set_status(room_id, player_id, message.status)
                    if status is not None:
                        # Also to the sender: it shows the text as the room keeps it.
                        broadcast(room_id, protocol.player_status(player_id, status))
                elif isinstance(message, protocol.SetDnd):
                    dnd = rooms.set_dnd(room_id, player_id, message.dnd)
                    if dnd is not None:
                        # Also to the sender: this is its answer.
                        broadcast(room_id, protocol.player_dnd(player_id, dnd))
                elif isinstance(message, protocol.Act):
                    outcome = rooms.act(room_id, player_id, message.kind, message.target)
                    if outcome == ACTED:
                        # Also to the player who acted: this is its answer.
                        acted = protocol.player_acted(player_id, message.kind, message.target)
                        broadcast(room_id, acted)
                    else:
                        refused = protocol.act_refused(message.kind, message.target, outcome)
                        connection.send(refused)
                elif isinstance(message, protocol.PostNote):
                    # The board has the note before anyone is told, in this
                    # same step: Board.post() saves it and does not await.
                    # A note needs its writer's name, so a player whom the
                    # room does not have is refused like a note that was not
                    # saved.
                    name = rooms.name_of(room_id, player_id)
                    posted = UNSAVED if name is None else board.post(room_id, name, message.text)
                    if isinstance(posted, dict):
                        # Also to the player who wrote it: this is its answer.
                        broadcast(room_id, protocol.note_posted(player_id, posted))
                    else:
                        connection.send(protocol.note_refused(posted))
                elif isinstance(message, protocol.EraseNote):
                    outcome = board.erase(room_id, message.id)
                    if outcome == ERASED:
                        # Also to the player who erased it: this is its answer.
                        broadcast(room_id, protocol.note_erased(player_id, message.id))
                    else:
                        connection.send(protocol.erase_refused(message.id, outcome))
                elif isinstance(message, protocol.Ping):
                    connection.send(protocol.pong())
                elif isinstance(message, protocol.Leave):
                    # The page is going away. Its connection would end soon
                    # anyway, but behind Render's proxy the end of a closed
                    # tab arrives only 10 seconds later, and this message at
                    # once. Ending here is an ordinary exit: the player leaves.
                    return True
                else:
                    raise BadMessage("join may only be sent once")
        except asyncio.CancelledError:
            # The Connection cancelled this handler: the browser stopped
            # reading, it is gone, or a newer connection of the same page took
            # its player's place. Each is an ordinary way for a connection to
            # end, so return quietly: letting the cancellation out of the
            # endpoint would only put a traceback in the server log.
            return False

    @application.get("/health")
    def health():
        # "board" says where the notes live: "file", or "memory" when the
        # server was given no file that it can use. Notes in memory are lost
        # when the server stops, and nothing else on the site shows it.
        return {"status": "ok", "service": "cozy-study-room-backend", "board": board.store.kind}

    @application.get("/stats")
    async def stats_now():
        # How much the room is used, in totals: today, the days before it,
        # now, and since this process started (stats.py). Nothing about a
        # person or a room. "kept" says where the days live: "file", or
        # "memory", where they start at nothing with every start.
        # An async def, unlike health(): FastAPI runs a plain def in a
        # thread, and this reads what the rooms change. Here it is one step
        # on the event loop, like the handling of a message. The answer is
        # written as JSON here, and not left to FastAPI: its own way through
        # 90 days cost ten times as much of the event loop's time, which a
        # flood of questions takes from the rooms.
        answer = {**stats.report(), "kept": "memory" if counts is None else "file"}
        return Response(json.dumps(answer), media_type="application/json")

    @application.websocket("/ws/rooms/{room_id}")
    async def room_socket(websocket: WebSocket, room_id: str) -> None:
        player_id = None
        connection = None
        error = None
        left = False
        try:
            await websocket.accept()
            join = await read_message(websocket)
            if not isinstance(join, protocol.Join):
                raise BadMessage("the first message must be join")
            player_id, connection = add_player(room_id, join, websocket)
            left = await handle_messages(room_id, player_id, connection, websocket)
        except (BadMessage, BadInput):
            error = protocol.BAD_MESSAGE
        except RoomFull:
            error = protocol.ROOM_FULL
        except WebSocketDisconnect:
            pass  # The browser closed the socket, or its connection dropped.
        finally:
            # Every exit is a leave, however the connection ended. The player
            # is out of the room and the others are told before anything waits.
            if connection is not None:
                remove_player(room_id, player_id, connection)
                await connection.stop_writer()
        if error is not None:
            await refuse(websocket, error)
        elif left:
            await say_goodbye(websocket)

    return application


# The server's own app. BOARD_DB names the file that keeps the notes; without
# it, or where the file cannot be used, they live in memory (store.py). The
# file is opened here, once, before the server listens. Where the notes have
# a file, the server's counts have one beside it (store.py, open_counts()).
_store = open_store(os.environ.get("BOARD_DB"))
app = create_app(board=Board(_store), counts=open_counts(_store, os.environ.get("BOARD_DB")))
