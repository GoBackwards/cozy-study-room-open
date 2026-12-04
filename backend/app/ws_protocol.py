"""The WebSocket layer the deployed server runs: uvicorn's default, with a 1-second close wait.

uvicorn 0.47 runs WebSockets on the legacy protocol of the websockets library.
After a close that protocol waits up to close_timeout for the other end to close
the TCP connection, and only then tells the app that the socket has closed.
uvicorn leaves the library's default of 10 seconds. After a frame over 64 KiB
the layer has stopped reading, so the wait always runs out, also with no proxy
in between; after a refusal or a shutdown it runs out when the other end's
close does not come in time. With CLOSE_TIMEOUT it is 1 second (on the deployed
site a frame over 64 KiB now leaves after 1.09 seconds). Everything else about
the layer stays as it is. It was meant for closed tabs, but Render's proxy
answers a closing tab's close frame itself and tells the server only 10 seconds
later; the page's leave message takes care of those (docs/DEVELOPMENT.md,
section 4).

render.yaml picks this class with --ws app.ws_protocol:QuickCloseWebSocketProtocol.
The same wait is part of the time in which the server notices a connection
that was lost without a word, so render.yaml raises --ws-ping-timeout by what
the wait lost: docs/DEVELOPMENT.md, section 4, "Staying connected".
"""

from uvicorn.protocols.websockets.websockets_impl import WebSocketProtocol

# Seconds. --ws-ping-timeout in render.yaml and this wait add up to 30, and
# tests/test_ws_layer.py checks that they still do.
CLOSE_TIMEOUT = 1.0


class QuickCloseWebSocketProtocol(WebSocketProtocol):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        # websockets reads this attribute each time it waits during a close.
        self.close_timeout = CLOSE_TIMEOUT
