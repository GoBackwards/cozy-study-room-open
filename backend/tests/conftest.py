"""Runs before any test file is read.

app/main.py opens the file that the variable BOARD_DB names as soon as it is
imported, and the tests import it. A BOARD_DB left over in a developer's shell
must not make them open that file: every test builds its own app and its own
store, in a folder that pytest makes and removes.

And what more than one test file needs: the server's log during a test.
"""

import logging
import os

import pytest

os.environ.pop("BOARD_DB", None)


@pytest.fixture
def log_lines():
    """What the board and its store wrote to the server's log during a test: each line with its level before it."""
    lines: list[str] = []

    class Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(f"{record.levelname} {record.getMessage()}")

    logger = logging.getLogger("uvicorn.error")
    collector = Collector()
    level = logger.level
    logger.addHandler(collector)
    logger.setLevel(logging.INFO)
    yield lines
    logger.removeHandler(collector)
    logger.setLevel(level)
