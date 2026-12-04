"""The WebSocket layer as deployed: the app under uvicorn, over real TCP.

The other tests reach the app without uvicorn, so none of them would notice if
uvicorn's WebSocket layer behaved differently, for example after an upgrade.
These start uvicorn as a subprocess with the options of render.yaml's start
command and talk to it the way a browser does. A small relay keeps its
connection to the server open after the browser's side has ended, as Render's
proxy does. (Render's proxy also answers a closing tab's close frame itself and
tells the server only 10 seconds later; the page's leave message, tested here
too, is what gets through at once: docs/DEVELOPMENT.md, section 4, "A closed
tab on the deployed site".)

There is no pytest-asyncio in the dev dependencies, so each test runs its
scenario with asyncio.run() (see run()), like the tests at the end of
test_ws_api.py. Every wait is bounded, so that a handshake that hangs fails a
test instead of the CI job. A test that fails shows what the server logged
while it ran.
"""

import asyncio
import base64
import json
import os
import re
import secrets
import shlex
import socket
import struct
import subprocess
import sys
import time
import urllib.request
import warnings
from pathlib import Path

import pytest
from uvicorn.config import Config
from uvicorn.server import ServerState

BACKEND = Path(__file__).resolve().parents[1]
RENDER_YAML = BACKEND.parent / "render.yaml"
# Seconds for anything that should happen at once. The close wait that
# app/ws_protocol.py shortens was 10 seconds.
PATIENCE = 5


def start_command_options() -> list[str]:
    """What render.yaml's start command gives uvicorn after the app, except
    where to listen: the test server listens on a port of its own."""
    text = RENDER_YAML.read_text(encoding="utf-8")
    command = re.search(r"^\s*startCommand:\s*(.+)$", text, re.MULTILINE).group(1)
    words = shlex.split(command)
    options = []
    skip = False
    for word in words[words.index("app.main:app") + 1:]:
        if skip:
            skip = False
        elif word in ("--host", "--port"):
            skip = True  # and the value after it
        elif not word.startswith(("--host=", "--port=")):
            options.append(word)
    return options


def start_command_flags() -> dict[str, str]:
    """The start command's options that take a value, by name."""
    options = start_command_options()
    return {
        name: value
        for name, value in zip(options, options[1:])
        if name.startswith("--") and not value.startswith("--")
    }


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start_uvicorn(log: Path, **environment: str) -> tuple[subprocess.Popen, int]:
    """Start the app under uvicorn with the options of render.yaml's start
    command, on a free port of its own, and wait until it listens. What it
    prints goes to the end of the log. Whoever calls this ends the process."""
    port = free_port()
    with log.open("ab") as output:
        process = subprocess.Popen(
            [sys.executable, "-B", "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(port), *start_command_options()],
            cwd=BACKEND, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **environment),
            stdout=output, stderr=subprocess.STDOUT,
        )
    deadline = time.monotonic() + 20
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            break
        except OSError:
            if time.monotonic() > deadline or process.poll() is not None:
                process.kill()
                raise RuntimeError("uvicorn did not start:\n" + log.read_text(errors="replace"))
            time.sleep(0.1)
    return process, port


@pytest.fixture(scope="module")
def uvicorn_server(tmp_path_factory):
    log = tmp_path_factory.mktemp("uvicorn") / "server.log"
    process, port = start_uvicorn(log)
    yield port, log
    process.kill()
    process.wait(10)


@pytest.fixture
def server_port(uvicorn_server):
    """The test server's port. Afterwards, what the server logged during the
    test: pytest shows that only for a test that failed."""
    port, log = uvicorn_server
    start = log.stat().st_size
    yield port
    with log.open("rb") as server_log:
        server_log.seek(start)
        print("uvicorn's log during this test:\n" + server_log.read().decode(errors="replace"))


# --- A browser: answers pings, echoes a close frame ------------------------------


def frame(opcode: int, payload: bytes) -> bytes:
    """One masked frame, as a browser sends it."""
    n = len(payload)
    if n < 126:
        header = struct.pack("!BB", 0x80 | opcode, 0x80 | n)
    elif n < 65536:
        header = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, n)
    else:
        header = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, n)
    key = os.urandom(4)
    return header + key + bytes(byte ^ key[i % 4] for i, byte in enumerate(payload))


def upgrade_request(room_id: str) -> bytes:
    key = base64.b64encode(os.urandom(16)).decode()
    return (
        f"GET /ws/rooms/{room_id} HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
    ).encode()


# Every browser and relay that the running scenario has opened: see run().
OPEN_BROWSERS: list["Browser"] = []
OPEN_RELAYS: list["StickyRelay"] = []


class Browser:
    async def open(self, port: int, room_id: str) -> None:
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", port)
        OPEN_BROWSERS.append(self)
        self.writer.write(upgrade_request(room_id))
        head = await asyncio.wait_for(self.reader.readuntil(b"\r\n\r\n"), PATIENCE)
        assert b" 101 " in head.split(b"\r\n")[0]
        self.messages: asyncio.Queue = asyncio.Queue()
        self.close_frame = None
        self.task = asyncio.create_task(self._read())

    async def _read(self) -> None:
        try:
            while True:
                b0, b1 = await self.reader.readexactly(2)
                n = b1 & 0x7F
                if n == 126:
                    n = struct.unpack("!H", await self.reader.readexactly(2))[0]
                elif n == 127:
                    n = struct.unpack("!Q", await self.reader.readexactly(8))[0]
                payload = await self.reader.readexactly(n)
                opcode = b0 & 0x0F
                if opcode == 0x1:
                    self.messages.put_nowait(json.loads(payload))
                elif opcode == 0x9:
                    self.writer.write(frame(0xA, payload))
                elif opcode == 0x8:
                    code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else None
                    self.close_frame = (code, payload[2:].decode())
                    self.writer.write(frame(0x8, payload[:2]))
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            # As a browser does once the server has closed its side.
            self.writer.close()

    def send(self, message: dict) -> None:
        self.writer.write(frame(0x1, json.dumps(message).encode()))

    async def next(self) -> dict:
        return await asyncio.wait_for(self.messages.get(), PATIENCE)

    async def join(self, name: str) -> str:
        self.send({"type": "join", "name": name, "x": 10, "y": 10})
        welcome = await self.next()
        assert welcome["type"] == "welcome"
        return welcome["you"]

    async def closed(self) -> None:
        """Waits until the server has closed the connection."""
        await asyncio.wait_for(asyncio.shield(self.task), PATIENCE)


class StickyRelay:
    """Passes every byte both ways, close frames and pings too, and never
    closes its connection to the server: the server must close it. Only the
    held-open connection is like Render's proxy, which answers a closing tab's
    close frame itself (see the top of this file)."""

    async def start(self, upstream_port: int) -> int:
        self.upstream_port = upstream_port
        self.writers = []
        self.pumps = []  # the event loop keeps no reference to a task
        self.listener = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        OPEN_RELAYS.append(self)
        return self.listener.sockets[0].getsockname()[1]

    async def _handle(self, client_reader, client_writer) -> None:
        server_reader, server_writer = await asyncio.open_connection("127.0.0.1", self.upstream_port)
        self.writers += [client_writer, server_writer]

        async def pump(reader, writer, towards_browser: bool) -> None:
            try:
                while data := await reader.read(65536):
                    if not writer.is_closing():
                        writer.write(data)
            except (ConnectionError, OSError):
                pass
            if towards_browser:
                writer.close()  # the server ended: the browser's side ends too
            # The browser's side ended: the side towards the server stays open.

        self.pumps += [
            asyncio.create_task(pump(client_reader, server_writer, False)),
            asyncio.create_task(pump(server_reader, client_writer, True)),
        ]

    def close(self) -> None:
        for writer in self.writers:
            writer.close()
        self.listener.close()


def a_room() -> str:
    return secrets.token_hex(16)


def run(scenario) -> None:
    """asyncio.run() for one scenario. Every browser it opens stays open until
    the scenario ends: the event loop keeps no reference to a task, so a
    browser that nothing refers to any more could be collected, and its player
    would leave the room in the middle of the test. Then all of them close, and
    so do the relays, also when the scenario failed."""

    async def main() -> None:
        try:
            await scenario()
        finally:
            relays = OPEN_RELAYS[:]
            OPEN_RELAYS.clear()
            for relay in relays:
                relay.close()
            browsers = OPEN_BROWSERS[:]
            OPEN_BROWSERS.clear()
            for browser in browsers:
                browser.writer.close()
            tasks = [browser.task for browser in browsers if hasattr(browser, "task")]
            if tasks:
                await asyncio.wait(tasks, timeout=PATIENCE)

    asyncio.run(main())


# --- Tests -----------------------------------------------------------------------


def test_a_lost_connection_is_still_noticed_after_30_to_50_seconds():
    """Up to one ping interval to the next ping, then the ping timeout, then
    the close wait. A page that comes back within that time keeps its seat
    (section 4, "Coming back"). Measuring it takes up to 50 seconds, so this
    adds up the numbers: the flags, and the close wait of the object that
    uvicorn builds for each connection from --ws."""
    flags = start_command_flags()
    assert flags.get("--ws") == "app.ws_protocol:QuickCloseWebSocketProtocol"
    interval = float(flags.get("--ws-ping-interval", 20))  # uvicorn's default
    timeout = float(flags.get("--ws-ping-timeout", 20))

    async def close_wait() -> float:
        config = Config("app.main:app", ws=flags["--ws"], log_config=None)
        config.load()
        protocol = config.ws_protocol_class(config=config, server_state=ServerState(), app_state={})
        return protocol.close_timeout

    with warnings.catch_warnings():
        # websockets calls the protocol that the class builds on deprecated.
        warnings.simplefilter("ignore", DeprecationWarning)
        wait = asyncio.run(close_wait())
    assert (timeout + wait, interval + timeout + wait) == (30, 50)


def test_a_close_is_seen_within_two_seconds_when_the_connection_is_held_open(server_port):
    async def scenario():
        room_id = a_room()
        watcher = Browser()
        await watcher.open(server_port, room_id)
        await watcher.join("Watcher")
        relay = StickyRelay()
        tab = Browser()
        await tab.open(await relay.start(server_port), room_id)
        tab_id = await tab.join("Tab")
        assert (await watcher.next())["type"] == "player_joined"

        started = time.monotonic()
        tab.writer.write(frame(0x8, struct.pack("!H", 1001)))  # the tab closes: "going away"
        tab.writer.close()

        assert await watcher.next() == {"type": "player_left", "id": tab_id}
        assert time.monotonic() - started < 2

    run(scenario)


def test_a_page_that_says_it_leaves_is_seen_to_leave_at_once_behind_a_proxy(server_port):
    """What a closing page sends on pagehide. Render's proxy tells the server
    about a closed tab's close only 10 seconds later, but passes this message
    on at once, as this relay does."""

    async def scenario():
        room_id = a_room()
        watcher = Browser()
        await watcher.open(server_port, room_id)
        await watcher.join("Watcher")
        relay = StickyRelay()
        tab = Browser()
        await tab.open(await relay.start(server_port), room_id)
        tab_id = await tab.join("Tab")
        assert (await watcher.next())["type"] == "player_joined"

        started = time.monotonic()
        tab.send({"type": "leave"})

        assert await watcher.next() == {"type": "player_left", "id": tab_id}
        assert time.monotonic() - started < 0.5
        await tab.closed()
        assert tab.close_frame == (1000, "")

    run(scenario)


@pytest.mark.parametrize("more_frames", [0, 50])
@pytest.mark.parametrize(("kind", "close_code"), [("bad_message", 4000), ("room_full", 4001)])
def test_a_refusal_reaches_the_browser_with_its_close_code(server_port, kind, close_code, more_frames):
    async def scenario():
        room_id = a_room()
        if kind == "room_full":
            for number in range(8):
                other = Browser()
                await other.open(server_port, room_id)
                await other.join(f"P{number}")
        browser = Browser()
        await browser.open(server_port, room_id)
        if kind == "bad_message":
            browser.send({"type": "move", "x": 1, "y": 2})  # a move before a join
        else:
            browser.send({"type": "join", "name": "Ninth", "x": 1, "y": 2})
        # Frames that were already on their way. More than the 32 messages
        # uvicorn queues: the server reads the browser's close reply only after
        # them, so it closes the connection when its close wait runs out.
        for step in range(more_frames):
            browser.send({"type": "move", "x": step, "y": 0})
        assert await browser.next() == {"type": "error", "code": kind}
        await browser.closed()
        assert browser.close_frame == (close_code, kind)

    run(scenario)


def test_a_frame_over_64_kib_closes_with_1009_and_the_others_see_a_leave_within_two_seconds(server_port):
    async def scenario():
        room_id = a_room()
        watcher = Browser()
        await watcher.open(server_port, room_id)
        await watcher.join("Watcher")
        big = Browser()
        await big.open(server_port, room_id)
        big_id = await big.join("Big")
        assert (await watcher.next())["type"] == "player_joined"

        started = time.monotonic()
        big.writer.write(frame(0x1, json.dumps({"type": "set_status", "status": "x" * 70_000}).encode()))

        assert await watcher.next() == {"type": "player_left", "id": big_id}
        assert time.monotonic() - started < 2
        await big.closed()
        assert big.close_frame[0] == 1009

    run(scenario)


def test_a_burst_from_one_browser_does_not_push_out_another(server_port):
    async def scenario():
        room_id = a_room()
        watcher = Browser()
        await watcher.open(server_port, room_id)
        await watcher.join("Watcher")
        mover = Browser()
        await mover.open(server_port, room_id)
        mover_id = await mover.join("Mover")
        assert (await watcher.next())["type"] == "player_joined"

        # More moves than an outbox holds (main.py, OUTBOX_SIZE), in one write,
        # so that they arrive in one read: what a page sends after a network
        # stall. uvicorn's layer hands the app at most 32 at a time, and the
        # watcher's outbox empties in between.
        mover.writer.write(b"".join(frame(0x1, json.dumps({"type": "move", "x": step, "y": 0}).encode())
                                    for step in range(300)))

        for step in range(300):
            assert await watcher.next() == {"type": "player_moved", "id": mover_id, "x": step, "y": 0}

    run(scenario)


def test_a_burst_of_actions_from_one_browser_puts_nobody_out(server_port):
    async def scenario():
        room_id = a_room()
        watcher = Browser()
        await watcher.open(server_port, room_id)
        await watcher.join("Watcher")
        waver = Browser()
        await waver.open(server_port, room_id)
        waver_id = await waver.join("Waver")
        assert (await watcher.next())["type"] == "player_joined"

        # There is no wait after an action, so the server passes every one on.
        # An action also goes back to its sender, where a move does not: more
        # waves than an outbox holds, in one write, must reach the watcher and
        # the sender, who both read.
        wave = frame(0x1, json.dumps({"type": "act", "kind": "wave", "target": None}).encode())
        waver.writer.write(wave * 300)

        told = {"type": "player_acted", "id": waver_id, "kind": "wave", "target": None}
        for browser in (waver, watcher):
            for _ in range(300):
                assert await browser.next() == told

    run(scenario)


def test_a_browser_that_stops_reading_is_made_to_leave(server_port):
    async def scenario():
        room_id = a_room()
        watcher = Browser()
        await watcher.open(server_port, room_id)
        await watcher.join("Watcher")
        mover = Browser()
        await mover.open(server_port, room_id)
        await mover.join("Mover")
        assert (await watcher.next())["type"] == "player_joined"

        # A browser that joins and then never reads again, with a small receive
        # buffer so that the server's sends back up soon.
        stuck = socket.socket()
        try:
            stuck.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            stuck.settimeout(PATIENCE)
            stuck.connect(("127.0.0.1", server_port))
            stuck.sendall(upgrade_request(room_id))
            head = b""
            while b"\r\n\r\n" not in head:
                byte = stuck.recv(1)
                assert byte, f"the server ended the stuck browser's handshake: {head!r}"
                head += byte
            assert b" 101 " in head.split(b"\r\n")[0], head
            stuck.sendall(frame(0x1, json.dumps({"type": "join", "name": "Stuck", "x": 1, "y": 1}).encode()))
            stuck_id = (await watcher.next())["player"]["id"]

            # The mover walks fast until the server gives up on the stuck
            # browser: its outbox fills, because uvicorn's sends to it wait.
            # 40 seconds: a keepalive cannot end a connection in under 49 (20 to
            # the first ping, 29 for the answer), so within 40 only the outbox
            # can have removed it.
            started = time.monotonic()
            step = 0
            while time.monotonic() - started < 40:
                mover.writer.write(b"".join(frame(0x1, json.dumps({"type": "move", "x": step + i, "y": 0}).encode())
                                            for i in range(200)))
                step += 200
                await asyncio.sleep(0.01)
                while not watcher.messages.empty():
                    if watcher.messages.get_nowait() == {"type": "player_left", "id": stuck_id}:
                        return
                if watcher.task.done():
                    raise AssertionError(
                        f"the server ended the watcher's connection too (close frame {watcher.close_frame}): "
                        "the flood pushed it out, so this run says nothing about the stuck browser")
            raise AssertionError("the server kept a browser that stopped reading for 40 s")
        finally:
            stuck.close()

    run(scenario)


# --- The board: where the server's own app keeps the notes -------------------------


def health(port: int) -> dict:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=PATIENCE) as answer:
        return json.loads(answer.read())


def test_without_board_db_the_server_keeps_the_notes_in_memory(server_port):
    """As on the deployed site until it gets a disk: tests/conftest.py takes
    BOARD_DB out of the environment that the test server starts with."""
    assert health(server_port)["board"] == "memory"


def test_a_note_is_still_on_the_board_after_the_server_was_killed_and_started_again(tmp_path):
    """The only test that goes through the variable BOARD_DB and the module's
    own app, and the only one that needs a server to end the hard way: no
    shutdown runs, and nothing closes the file. The note was in the file
    before the room was told (section 4, "The board"), so the next server
    must find it."""
    board_db = tmp_path / "board.db"
    log = tmp_path / "server.log"
    room_id = a_room()
    seen = {}

    async def mika_writes_a_note():
        mika = Browser()
        await mika.open(port, room_id)
        await mika.join("Mika")
        mika.send({"type": "post_note", "text": "back tomorrow"})
        seen["told"] = await mika.next()

    async def noor_joins():
        noor = Browser()
        await noor.open(port, room_id)
        noor.send({"type": "join", "name": "Noor", "x": 10, "y": 10})
        seen["welcome"] = await noor.next()

    try:
        for visit in (mika_writes_a_note, noor_joins):
            process, port = start_uvicorn(log, BOARD_DB=str(board_db))
            try:
                assert health(port)["board"] == "file"
                run(visit)
            finally:
                process.kill()
                process.wait(10)
    finally:
        print("uvicorn's log during this test:\n" + log.read_text(errors="replace"))

    assert seen["told"]["type"] == "note_posted"
    note = seen["told"]["note"]
    assert (note["name"], note["text"], note["age"]) == ("Mika", "back tomorrow", 0)
    welcome = seen["welcome"]
    assert (welcome["type"], welcome["players"], len(welcome["notes"])) == ("welcome", [], 1)
    # The same note, but for its age: the time of day went on meanwhile.
    found = welcome["notes"][0]
    assert {**found, "age": 0} == note
    assert 0 <= found["age"] < 60
