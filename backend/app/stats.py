"""The server's counts: how many rooms were opened and how many people came in, day by day.

They answer one question of the owner, "does anyone use the room?", without
any outside service. They are totals and nothing else: no name, no room id,
no address, no token and no time of a single visit is kept or shown.

Nothing here touches a WebSocket, and nothing here touches the disk: main.py
tells this file what happened, and hands what to_save() gives to a file
(store.py), so plain pytest can test every rule here.

The numbers are easy to push up. Anyone can open rooms, and a script that
opens a thousand of them is a thousand rooms here: nothing in a join says
whether a person sent it (docs/DEVELOPMENT.md, section 7, "The server's
counts").
"""

import re
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

# How many days are kept, today among them. An older day is forgotten.
KEEP_DAYS = 90

# What is counted for a day, and for the time since the server started.
ROOMS_OPENED = "rooms_opened"  # rooms that went from nobody to somebody
PEOPLE_ENTERED = "people_entered"  # joins that were let in: see Stats.entered()
PEAK_PEOPLE = "peak_people"  # the most people that were connected at one moment
PEAK_ROOMS = "peak_rooms"  # the most rooms that had someone in them at one moment
FIGURES = (ROOMS_OPENED, PEOPLE_ENTERED, PEAK_PEOPLE, PEAK_ROOMS)

# The form of what to_save() gives. A file of another version is not read.
VERSION = 1

# A day is written like 2026-12-04, and it is a day of UTC: the server does
# not know where anyone lives.
DAY_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# How many rooms, and how many pages, are remembered as counted today: see
# Stats.entered(). Beyond this many, one that comes back is counted again.
MAX_REMEMBERED = 20000


class Stats:
    """The counts of this server. Every call is one short step that waits for nobody, and none needs the disk."""

    def __init__(self, now: Callable[[], float] = time.time, saved: object = None) -> None:
        # The time of day, like the board's: a day is a day of the calendar.
        # Replaceable, so that a test can say what day it is.
        self._now = now
        # A day -> its four figures. What a file gave is taken only as far as
        # it has the right form: see _usable().
        self._days: dict[str, dict[str, int]] = _usable(saved)
        # How many days the file gave. None of a file that was read means
        # that the file has another form (main.py says so in the log).
        self.days_taken = len(self._days)
        self._today = self._day()
        self._days.setdefault(self._today, _nothing())
        self._people = 0  # connected now
        self._rooms = 0  # with someone in them now
        self._started_at = int(self._now())
        self._since_start = _nothing()
        # The rooms and the pages that today's figures count already, so that
        # a page that lost its connection and comes back is not a second
        # person, and its room not a second room. Kept as Python's own hashes
        # of the room id and the token, which mean nothing outside this
        # process; in memory only, never saved, never shown, and emptied when
        # the day ends.
        self._counted_rooms: set[int] = set()
        self._counted_pages: set[int] = set()
        # Goes up whenever a figure changes that to_save() gives: main.py
        # saves only what it has not saved yet.
        self.version = 0
        self._forget_old_days()

    def entered(self, room_id: str, token: str, opened: bool, people: int, rooms: int) -> None:
        """Someone was let into a room. people and rooms are how many there are now, this one counted.

        Not called for a join that takes its old player's place (rooms.py,
        rejoin()): nobody new came, and the room was never empty.

        A join after the server took the old player out is an ordinary join.
        It is still the same page when it brings the token that an earlier
        join in this room brought today: such a join is not counted again,
        and a room that the same day already counted is not opened again.
        So a laptop that sleeps and wakes five times is one person and one
        room. A page that loads again has a new token and is a new person:
        the server cannot know better without keeping something about people.
        A join without a token is always counted.
        """
        self._roll()
        if opened and _first_time(self._counted_rooms, hash(room_id)):
            self._add(ROOMS_OPENED)
        if not token or _first_time(self._counted_pages, hash((room_id, token))):
            self._add(PEOPLE_ENTERED)
        self._there_are(people, rooms)

    def left(self, people: int, rooms: int) -> None:
        """Someone left a room. people and rooms are how many there are now."""
        self._roll()
        self._there_are(people, rooms)

    def report(self) -> dict:
        """What /stats shows: now, today, the days before it (newest first), and since the server started."""
        self._roll()
        earlier = sorted((day for day in self._days if day != self._today), reverse=True)
        return {
            "now": {"people": self._people, "rooms": self._rooms},
            "today": {"day": self._today, **self._days[self._today]},
            "days": [{"day": day, **self._days[day]} for day in earlier],
            "since_start": {"started_at": _moment(self._started_at), **self._since_start},
        }

    def to_save(self) -> dict:
        """The days as a file keeps them. What __init__ takes as saved."""
        self._roll()
        return {"version": VERSION, "days": {day: dict(figures) for day, figures in sorted(self._days.items())}}

    def _day(self) -> str:
        return datetime.fromtimestamp(self._now(), timezone.utc).date().isoformat()

    def _add(self, figure: str) -> None:
        self._days[self._today][figure] += 1
        self._since_start[figure] += 1
        self.version += 1

    def _there_are(self, people: int, rooms: int) -> None:
        self._people, self._rooms = people, rooms
        for figures in (self._days[self._today], self._since_start):
            for figure, value in ((PEAK_PEOPLE, people), (PEAK_ROOMS, rooms)):
                if value > figures[figure]:
                    figures[figure] = value
                    if figures is not self._since_start:
                        self.version += 1

    def _roll(self) -> None:
        """Start a new day when the calendar has. Called first by everything above.

        A clock that was set back starts none: the counting goes on in the
        day that it was in.
        """
        day = self._day()
        if day <= self._today:
            return
        # The days in between, and the new one. Nothing happened in them,
        # or this would have been called: whoever is connected now was
        # connected through all of them, and that is their peak.
        first = max(date.fromisoformat(self._today) + timedelta(days=1), date.fromisoformat(day) - timedelta(days=KEEP_DAYS - 1))
        for number in range((date.fromisoformat(day) - first).days + 1):
            passed = (first + timedelta(days=number)).isoformat()
            self._days[passed] = {**_nothing(), PEAK_PEOPLE: self._people, PEAK_ROOMS: self._rooms}
        self._today = day
        self._counted_rooms.clear()
        self._counted_pages.clear()
        self._forget_old_days()
        self.version += 1

    def _forget_old_days(self) -> None:
        oldest = (date.fromisoformat(self._today) - timedelta(days=KEEP_DAYS - 1)).isoformat()
        for day in [day for day in self._days if day < oldest]:
            del self._days[day]


def _nothing() -> dict[str, int]:
    return dict.fromkeys(FIGURES, 0)


def _first_time(counted: set[int], mark: int) -> bool:
    """Whether a mark is new here. It is remembered, while there is room for it."""
    if mark in counted:
        return False
    if len(counted) < MAX_REMEMBERED:
        counted.add(mark)
    return True


def _moment(seconds: int) -> str:
    """A moment as /stats writes it: 2026-12-04T08:15:00Z."""
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _usable(saved: object) -> dict[str, dict[str, int]]:
    """The days of what a file gave, as far as they have the right form. Never raises.

    A file can hold anything: a person may have changed it by hand. A day
    that is no day, or whose figures are not four whole numbers from 0 up,
    is left out, and so is everything in a file of another version.
    """
    if not isinstance(saved, dict) or saved.get("version") != VERSION or not isinstance(saved.get("days"), dict):
        return {}
    days: dict[str, dict[str, int]] = {}
    for day, figures in saved["days"].items():
        if not isinstance(day, str) or not DAY_PATTERN.match(day) or not isinstance(figures, dict):
            continue
        try:
            date.fromisoformat(day)
        except ValueError:
            continue  # 2026-13-45
        values = [figures.get(figure) for figure in FIGURES]
        # A bool is an int for Python, and true is no count.
        if all(type(value) is int and 0 <= value < 2**53 for value in values):
            days[day] = dict(zip(FIGURES, values))
    return days
