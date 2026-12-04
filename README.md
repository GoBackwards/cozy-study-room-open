<p align="center">
  <a href="https://cozy-study-room.vercel.app">
    <img src="docs/images/hero-room.gif" alt="A short film of the study room, a pixel-art room seen from above with seven small characters in it: some sit at computers and at a study table, one runs on a treadmill, one punches a bag. One of them says hi, walks to a computer and sits down, and later bonks a friend, who flashes red while three stars circle over her head." width="100%">
  </a>
  <br>
  <sub>Lea says hi and sits down at a computer. Mika, at the study table, looks at what Noor is working on. Then Lea bonks Aiko and leaves. Art: <a href="https://limezu.itch.io/moderninteriors">Modern Interiors</a> by LimeZu.</sub>
</p>

# Cozy Study Room

A small online room where friends keep each other company while each of them does their own thing: you open a link, walk in as a pixel character, sit down somewhere, and say in a few words what you are working on.

## Try it live

**[cozy-study-room.vercel.app](https://cozy-study-room.vercel.app)**

No account and nothing to install. Type a name, pick a character, and you are in a room of your own. A few honest things to know before you click:

- **You need a keyboard.** The room is played with W A S D and a few letter keys, on a desktop or laptop browser. Phones are not supported yet: the page opens and a notice at its top says so, but you cannot walk.
- **A room holds up to 8 people.** The site's plain address starts a new, empty room every time. To be in a room together, one person presses "Copy invite link" and sends that link to the others.
- **It is one small server.** All rooms live in the memory of a single process, on the smallest paid plan of its host. It is meant for a handful of friends, not for a crowd, and a restart of the server empties the rooms and the whiteboards.
- **Alone? Open the link twice.** The same room link in a second window, under another name, lets you try a wave and a bonk on yourself.

## What you can do

The film at the top shows most of it, as Mika sees it from a chair at the study table: Lea waves from the door and a "hi" pops up over her head, she walks to a free computer and sits down (its monitor lights up), Mika looks at Noor's status, and Lea gets up and bonks Aiko twice, so that Aiko flinches and three stars circle over her head.

| Key | What it does |
|---|---|
| **W A S D** | Walk. |
| **E** | Sit down on the seat next to you, and stand up again. The room has 28 seats: study tables, computers, sofas, bean bags, a bench, two treadmills and two punching bags. On a treadmill your character walks, and at a punching bag it punches. |
| **F** | Look at the status of the person next to you, in a speech bubble that only you see. Press again for the next person in reach. |
| **H** | Wave. A "hi" pops up over your head on everyone's screen. |
| **B** | Bonk the person next to you. They flinch, and three stars circle over their head. Nobody can bonk from a seat. |
| **R** | Read the whiteboard, when you stand in front of it. |

And without keys:

- **A status.** A text field beside the room takes up to 40 characters ("chapter 4, slowly"). Everyone sees it in the list of people, next to where you sit and for how long.
- **An invite link.** "Copy invite link" copies this room's address. Whoever opens it joins you.
- **A whiteboard.** Pin short notes (80 characters, 20 notes per room) for whoever comes later. Anyone in the room can read and erase them.
- **Do not disturb.** One button, and nobody can wave at you or bonk you. A small moon beside your name says so.
- **Twenty characters.** Choose one in the name form, or let your name pick one for you.
- **English and Chinese.** The page follows your browser's language, and one button under the room switches between English and 中文 without a reload. Each person sees the room in their own language.

## A few pictures

| The whiteboard, open beside the room | The Chinese page, with someone's status in a bubble |
|---|---|
| <img src="docs/images/whiteboard.png" alt="The room with the whiteboard's panel open, showing four pinned notes."> | <img src="docs/images/room-chinese.png" alt="The same room on the Chinese page, with a status bubble open over one person."> |

These pictures show the game as it looks on the live site, which is drawn with a bought art pack. A fresh clone of this repository looks simpler: see [Get the real look](#get-the-real-look).

## How it works

```mermaid
flowchart LR
    V["Vercel<br/>static files"] -.->|"serves the page"| A
    A["Your browser<br/>Phaser + TypeScript"] <-->|"WebSocket<br/>small JSON messages"| S["One server process on Render<br/>FastAPI + Python"]
    B["A friend's browser"] <-->|"WebSocket"| S
    S --- M[("Rooms: in memory<br/>Whiteboard notes: in memory,<br/>or one SQLite file")]
```

- **The browser draws, the server decides.** The page is a [Phaser](https://phaser.io/) game written in TypeScript. It asks ("I would like this seat"), the server checks, and then the server tells everyone in the room. Who is in the room, who sits where, every status, every note and every wave go that way.
- **Walking is the exception.** Each browser reports where its own character is, and the server passes that on to the others without checking it.
- **One WebSocket per person**, open for as long as the tab is, carrying small JSON messages. The server sends no words, only names of seats and codes, so each page writes them in its own language.
- **No database for the rooms.** A room is a Python object in the server's memory, and it is forgotten when its last person leaves. That is why the backend must stay a single process. The whiteboard's notes can be kept in one SQLite file instead, if you give the server a disk.
- **No accounts.** A room's link, with its 32 random characters, is its key. A name is whatever someone typed.

[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) is the long version: every message, every rule, and the reasons behind each decision.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/) for the backend (it fetches Python 3.12 by itself) and [Node.js](https://nodejs.org/) 22.12 or newer for the frontend (20.19 or a later 20 works too; CI uses 22). Clone the repository, and use two terminals.

The backend, from the `backend` folder:

```bash
uv sync
uv run uvicorn app.main:app --reload
```

It listens on http://127.0.0.1:8000, and http://127.0.0.1:8000/health answers `{"status":"ok","service":"cozy-study-room-backend","board":"memory"}`.

The frontend, from the `frontend` folder:

```bash
npm ci
npm run dev
```

Open the address that Vite prints, usually http://localhost:5173. The page makes a room and asks for your name. To be two people on one computer, copy the address with its `?room=...` into a second window.

The page looks for the backend at http://127.0.0.1:8000. If yours listens somewhere else, copy `frontend/.env.example` to `frontend/.env`, write that address into `VITE_BACKEND_URL`, and start `npm run dev` again.

The clone runs at once, with placeholder art: simple drawings of its own that `art/placeholder.py` makes without any art pack, in the places and sizes the game counts on. Everything works with them. It only looks simpler than the pictures above.

## Get the real look

The room and its characters on the live site are drawn with the full version of **[Modern Interiors](https://limezu.itch.io/moderninteriors) by LimeZu**. The pack is sold on that page for a small price. Its license allows using the art in any project, but not passing its files on, so **the pack is not in this repository and may not be shared**, and neither may the sprite sheets that `art/pack.py` makes from it. If you buy it, your clone can look like the live site:

1. Buy the full version on [limezu.itch.io/moderninteriors](https://limezu.itch.io/moderninteriors) and download `moderninteriors-win.zip`.
2. Make the folder `art/source/moderninteriors-win/` and unpack the zip into it (the zip has no folder of its own, and its 16x16 part is enough), so that `art/source/moderninteriors-win/1_Interiors/`, `2_Characters/`, `3_Animated_objects/` and `4_User_Interface_Elements/` exist. Git ignores `art/source/`.
3. From the top folder of the repository, run:

   ```bash
   git update-index --skip-worktree frontend/public/tilesets/study_room.png frontend/public/sprites/characters.png frontend/public/sprites/seated.png frontend/public/sprites/animated.png frontend/public/sprites/actions.png frontend/public/sprites/signs.png
   uv run art/write_map.py
   uv run art/pack.py
   ```

   The first line tells git to overlook what happens to the six pictures from now on, so that no `git add` or `git commit -a` takes the pack's art along by accident.

   `write_map.py` writes the room's map from its description in `art/study_room.py` (in a fresh clone it says that nothing was written: the map in the repository is already that one), and `pack.py` cuts the tiles, characters and animated objects that the room uses out of the pack and writes them over the placeholders under `frontend/public`.
4. Reload the page.

Some things to know:

- **Do not commit the packed pictures** to a public repository, and do not pass them on. Without the `git update-index` line above, `git status` shows the six PNGs as changed after `pack.py`; leave them that way. To go back, `uv run art/placeholder.py` draws the placeholders again (its note about five cells that share a tile is expected), and the same `git update-index` line with `--no-skip-worktree` makes git look at the six files again.
- **Newer versions of the pack may differ.** The room was built from the download of 2026-11-17, and the zip's name carries no version. `pack.py` checks the size of every sheet it reads and the pieces it cuts, and stops with a message, before it writes anything, when something is not as it was. Section 7 of [the guide](docs/DEVELOPMENT.md) gives the size and SHA-256 of the zip that was used, and explains each check.
- **To change the room**, edit `art/study_room.py` and run `write_map.py` and `pack.py` again. This needs the pack: both scripts read its sheets, and `placeholder.py` draws only the room as it is in the repository. The same section says how the map is read: layers, collision rectangles, seats, animated objects.

## Deploy your own

The live site is two free-standing halves, and both deploy from this repository:

- **Backend on [Render](https://render.com/).** New > Blueprint > your copy of this repository. `render.yaml` holds every setting. It names the Starter plan (about $7 a month), which never sleeps; write `plan: free` there for a server that costs nothing and falls asleep after 15 minutes without visitors. Choose the `region` in that file before you create the service.
- **Frontend on [Vercel](https://vercel.com/).** Import the repository with `frontend` as the root directory (when Vercel offers to deploy backend and frontend as one project, choose "Import single project" next to `frontend`), set the Node.js version to 22.x in the project's settings, and set the environment variable `VITE_BACKEND_URL` to your Render address (`https://<your-service>.onrender.com`). Vite writes it into the build, so a change needs a redeploy. Set `VITE_FEEDBACK_EMAIL` there as well if you want the link "Feedback" under the room: it opens a mail to that address, and without the variable the page shows no such link. The address can be read in the built page, so take one that may be public.

Then open `https://<your-service>.onrender.com/health`, and your Vercel address should say "Connected" in the room. `https://<your-service>.onrender.com/stats` shows how many rooms were opened and how many people came in, day by day: totals only, with nothing about anyone, and open to whoever knows the address. Section 7 of [the guide](docs/DEVELOPMENT.md), "Deploying", has every step, what to check afterwards, what the server costs, and how to keep the whiteboard's notes on a disk.

A link to your site that is pasted into a chat app shows a card with the name "Cozy Study Room" and one sentence about it, and no picture: the working site's picture shows the bought art, so it is not in this repository. To have one, take a picture of your own room (1200 × 630 pixels), save it as `frontend/public/link-preview.png`, and add the picture's tags to the head of `frontend/index.html`, after `og:locale`: `<meta property="og:image" content="__SITE_URL__/link-preview.png" />`, then `og:image:type` (`image/png`), `og:image:width` (`1200`), `og:image:height` (`630`) and `og:image:alt` with a sentence that says what the picture shows; and change `twitter:card` from `summary` to `summary_large_image`. The build writes your site's address in place of `__SITE_URL__`, so set `VITE_SITE_URL` to your own address (`frontend/.env.example`). Do not skip that: without it the build writes the working site's address there, and your card asks that site for its picture. Section 2 of the guide, "A pasted link shows a card", has the reasons. Any host for static files and any host that runs one long-lived Python process will do as well.

## Tests and CI

```bash
# in backend/
uv run pytest

# in frontend/
npx tsc --noEmit
npm run build
```

The backend's tests cover the rooms' rules without a network, the WebSocket endpoint, the whiteboard and its store, the server's counts, and a real uvicorn server that is started and killed. The frontend has no unit tests: the compiler and the build are its checks. `.github/workflows/ci.yml` runs all of the above on every push and pull request, with Python 3.12 and Node 22.

## Project layout

```text
├── README.md
├── LICENSE                      MIT, for the code
├── render.yaml                  how Render builds and starts the backend
├── .github/workflows/ci.yml     the checks on every push and pull request
├── docs/
│   ├── DEVELOPMENT.md           the working guide: how it works, the messages, the decisions
│   ├── closed-tab-delay.md      the record of one bug hunt
│   └── images/                  the pictures in this README
├── art/
│   ├── study_room.py            the room, piece by piece: tiles, walls, seats, animated objects
│   ├── write_map.py             writes the Tiled map from that description
│   ├── study_room.tmj           the room as a Tiled map
│   ├── pack.py                  makes the game's pictures from the bought pack
│   └── placeholder.py           draws the placeholder pictures, without any pack
├── backend/
│   ├── app/                     main.py (the endpoint), protocol.py (message shapes),
│   │                            rooms.py (the rules), board.py and store.py (the whiteboard),
│   │                            stats.py (the counts behind /stats),
│   │                            ws_protocol.py (a shorter wait after a close)
│   └── tests/
└── frontend/
    ├── index.html
    ├── public/                  the map, and the pictures the game shows (placeholders here)
    └── src/
        ├── scenes/              the room itself, in Phaser
        ├── entities/            characters, seats, signs
        ├── net/                 the WebSocket and its messages; knows nothing of Phaser
        ├── ui/                  the name form, the list, the whiteboard's panel, the buttons
        └── words/               every text of the page, in English and in Chinese
```

## License

- **The code** is under the [MIT license](LICENSE).
- **The placeholder pictures** in `frontend/public`, and `art/placeholder.py` that draws them, are under the same MIT license. Nothing in them comes from an art pack.
- **The pictures in this README** (`docs/images/`) are screenshots and a short film of the game as it looks on the live site, and show art from [Modern Interiors](https://limezu.itch.io/moderninteriors) by [LimeZu](https://limezu.itch.io/). That art is LimeZu's and is not covered by the MIT license. It is shown here, with credit, as it appears in the running game. Please do not cut it out of these pictures for use elsewhere; the pack is on LimeZu's page.
- **Pictures that you make with `art/pack.py`** are the pack's art, under the pack's license: use them in your own game, give credit, and do not pass the files on. The notes named `*-LICENSE.txt` beside the pictures say this for each file.

The line under the room says "Art by LimeZu", with a link. With the pack's art that credit is required, so it is built in. If you run your own copy with the placeholders only, the credit does not describe what your page shows, and you may want to change it in `frontend/index.html` and `frontend/src/words/`.

## Credits

- Art on the live site and in the pictures of this README: [Modern Interiors](https://limezu.itch.io/moderninteriors) by [LimeZu](https://limezu.itch.io/).
- The game is drawn with [Phaser](https://phaser.io/), built with [Vite](https://vite.dev/) and [TypeScript](https://www.typescriptlang.org/), and served by [FastAPI](https://fastapi.tiangolo.com/) and [uvicorn](https://www.uvicorn.org/).
- The room's map is in the format of [Tiled](https://www.mapeditor.org/).
