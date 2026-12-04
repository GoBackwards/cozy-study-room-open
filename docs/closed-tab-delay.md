# The closed tab that stayed for 10 seconds

Written on 2026-11-17. A record of one fix: what people saw, a first fix that did not work, what Render's proxy really does, the fix that works, and a related problem that is still open. Times and dates are UTC; the guide gives the first deploy the Pacific date, 2026-11-14, which is 2026-11-15 here. The development guide, `docs/DEVELOPMENT.md`, says how things work now; this file says how we got there.

## 1. In short

- **Seen:** on the deployed site, the others saw a closed tab's character for 10 seconds before it left. On one computer it left at once.
- **First fix (pull request 7):** shorten uvicorn's close wait from 10 seconds to 1. It went live and changed nothing for closed tabs.
- **Cause:** Render's proxy, not our server. It answers a closing tab's close frame itself and tells the server only about 10 seconds later. Ordinary messages it passes on at once.
- **Fix (pull request 8):** the page sends a `leave` message from its `pagehide` handler, and the server takes the player out when that message comes.
- **Result on the deployed site:** a closed tab now leaves after 0.04 to 0.05 seconds, and a reload after 0.07 to 0.09.
- **Still open:** Render's proxy also keeps the server's WebSocket pings from the browser. So a browser that vanishes without closing (lid shut, Wi-Fi gone) may stay in the room for a long time on the deployed site. Section 7.

## 2. What people saw

| Where | Closed tab | Reload |
|---|---|---|
| One computer | at once | at once |
| Deployed site, 2026-11-15, after the first deploy | 10 seconds | within half a second |
| Deployed site, 2026-11-16, before any fix (headless Edge, 3 rounds) | 10.06 to 10.07 s | 0.43 to 0.52 s |

The checks of milestone 1 on the deployed site passed 47 of 48. The one that failed gives a closed tab 10 seconds to leave. It records no time, but about a minute later a closed tab took 10.06 to 10.07 seconds (the row above), so it missed by a few hundredths of a second.

From 2026-11-15, the day of the first deploy, the guide had a theory for the 10 seconds. uvicorn's default WebSocket layer tells the app about a close only once the TCP connection has closed, and waits up to 10 seconds for that. Render's proxy keeps its connection to the server open after the browser has gone, so the wait always runs out.

## 3. The first fix, and why it did not work

### What was built

The theory was tested against a model: a local relay that passed every frame on and kept its connection to the server open after the browser's side had ended. Through it, uvicorn's default layer took 10.0 seconds to report a closed tab, exactly like the deployed site. So the theory looked confirmed.

Three fixes were then built and measured through that relay, and three independent judges compared them:

| Fix | Closed tab through the relay | Why it was or was not chosen |
|---|---|---|
| Keep uvicorn's default layer, close wait 1 s instead of 10 (`app/ws_protocol.py`) | 1.01 s | The smallest change: every wait of the layer during a close becomes 1 s, and nothing else. So the closes that the server starts itself end sooner too (section 5). Chosen. |
| Upgrade uvicorn to 0.54 and use its `websockets-sansio` layer | at once | Needs two changes in `main.py` first, and still has open upstream issues. Kept as the plan for the next uvicorn upgrade. |
| uvicorn's `wsproto` layer | at once | Lost refusal close codes, and one compressed 32 KB message cost the server 100 MB. |

`websockets-sansio` on the installed uvicorn 0.47, the fix the guide itself had proposed, was ruled out earlier. It has no write backpressure, and one browser's burst of more than 256 messages pushed everyone else out of the room.

The 1-second close wait went in as pull request 7, with `--ws-ping-timeout 29` so that a connection lost without a word is still noticed after 30 to 50 seconds, and with `backend/tests/test_ws_layer.py`, the first tests that run uvicorn itself. Four reviewers checked it, also on Linux with uvloop as Render runs it, and a second reviewer tried to refute each finding.

### What happened on the deployed site

Pull request 7 was merged at 10:47, and Render deployed it twice: live at 10:47:56 and at 10:48:44. The second deploy ran the new start command, as the frame over 64 KiB below shows (no other deploy came until 13:00). The first, the merge's own deploy, presumably still ran the old one, as Render's log showed for pull request 4; Render's log was not read this time.

A script then closed a socket every 25 seconds and timed the leave. In 48 of 48 rounds after the second deploy, a Node client's close still took 10.04 to 10.07 seconds. At 11:09 the script gave up.

At about 11:18 the probe of section 4 also sent a frame over 64 KiB. It left after 1.08 to 1.09 seconds (2 rounds). That is the new 1-second close wait at work (with the old wait it takes 10, measured on one computer), so the new start command was live.

So the 10 seconds had never been uvicorn's close wait.

### Why the model was wrong

The relay passed a closing tab's close frame on to the server at once and then kept its connection open, so the server's 10-second close wait ran out. Render's proxy answers that frame itself, at once, and lets go of its connection to the server only about 10 seconds later (section 4). The two give the same 10 seconds for different reasons, and the theory was checked only against the relay, never against the proxy.

Comparing a close frame with a frame over 64 KiB would not have told them apart before pull request 7: with the old 10-second close wait both take 10 seconds, through the relay and on the deployed site. That comparison worked only afterwards, once the wait was 1 second. But two numbers on hand did not fit the model:

- A reload left within half a second, although in the model every close of a tab waits the full 10 seconds. The report of the relay measurements noted that the model does not explain it.
- A TCP close without a close frame left after 20 seconds on the deployed site (2026-11-15), where the relay took 37 to 49.

What tells them apart at any close wait is a close frame on its own against a message and a close frame written in one piece. Our server handles the two alike (1.02 and 1.03 seconds on one computer, section 4), so the relay would hold both for the full close wait. On the deployed site they took 10 seconds and 0.04.

Pull request 7 stays. It is harmless, and it does shorten the closes that the server starts itself (section 5).

## 4. What Render's proxy does

Measured on the deployed site on 2026-11-16, after pull request 7. A raw TLS client wrote the exact WebSocket frames for each case. Headless Edge closed, reloaded or left tabs that held a bare page with a socket of its own, not the app. A watcher in the same room timed `player_left`. The raw-socket cases were also run against our server on one computer, without the proxy, to show what the server itself does. The Edge rows were not run there; their "at once" comes from the tests for pull request 7, where a tab closed in headless Edge, connected straight to the server, left after 3 to 6 milliseconds.

| What the client did | Deployed site | One computer, no proxy |
|---|---|---|
| Close frame, then TCP close 2 s later | 10.04 to 10.09 s | 1.02 s: the client held its side open, so the 1-second close wait ran out first; a client that closes on the reply leaves at once |
| Close frame, TCP left open | 10.04 to 10.05 s | 1.02 s |
| A message and a close frame, written in one piece (TCP closed 2 s later) | 0.04 s | 1.03 s (the same close wait) |
| Edge: tab closed after a message from `pagehide` | message after 0.04 s, leave after 10.06 to 10.07 s | – |
| Edge: tab closed, no message | 10.04 to 10.05 s | at once |
| Edge: reload, after a message from `pagehide` | 0.05 s | – |
| Edge: moved to another page, after a message from `pagehide`; not kept in the back/forward cache, so its socket closed | 0.06 s | – |
| TCP close only, no close frame | 20.04 to 20.05 s | at once |
| Its own ping, then a close frame 1.5 s later | pong after 0.04 s; leave 10.0 s after the close | pong at once; leave 1.0 s after the close |
| A frame over 64 KiB, then silent | 1.08 to 1.09 s; no close frame came back | 1.03 s |
| Joined, then never answered anything | not dropped in about 20 minutes; no ping came | ping at 20 s, dropped at 49 s |

Edge did not keep the bare page in its back/forward cache, probably because it was not an http or https page. The app's page usually is kept when it moves to another page, and then keeps its socket open until Back or Forward, or for up to 10 minutes in Edge (section 5). So the 0.06 s does not apply to the app: without `leave`, its player would stay that long.

What this shows:

1. **A closing tab's close frame is answered by the proxy.** The client gets the close reply and the end of the connection within one round trip, 0.04 s. The server learns of the end only about 10 seconds later. Whether the proxy then passes the close frame on, or just ends its connection to the server, could not be told apart: the server learns of the end at the same moment either way.
2. **Messages pass at once,** both ways. That is why moves arrive in about 40 milliseconds, and why a message sent just before closing reaches the others in time.
3. **Not every close is held.** A message and a close frame written in one piece went through at once, and a reload left within half a second even before `leave`, although a reload ends its socket with the same close frame as a closed tab. Why is not known. The fix does not depend on it.
4. **The proxy keeps the server's WebSocket pings from the browser.** A client that joined and then never answered got no ping in about 20 minutes and was never dropped. On one computer the same client got a ping after 20 seconds and was dropped after 49. Section 7 is about what this means.
5. **The server's own close frame does not come through** either: after a frame over 64 KiB, and after `leave`, the client saw no close frame from the server.

## 5. The fix

### The `leave` message (pull request 8)

- **The page** (`frontend/src/net/RoomClient.ts`) sends `{"type": "leave"}` from its `pagehide` handler once it has joined, and then lets go of its socket at once.
- **The server** (`backend/app/main.py`) takes the player out when `leave` comes, tells the others, and closes the socket with code 1000. A `leave` before a `join` is a bad message.
- **Why a message:** no setting on the server can change when the proxy reports a close, but a message gets through in a twentieth of a second.

Details that came up in its review:

- **Back and Forward.** A page that goes to another page usually goes into the browser's back/forward cache. Edge and Chrome keep its socket open, answer the server's pings for it, and close it only on Back or Forward, or after 10 minutes in the cache (Edge). Without `leave` its player would have stayed that long on any server. With `leave` the player goes at once. Back brings the page out of the cache, and it joins again at once by itself, as someone new, so the time on its seat starts again. Through the local relay it was back 0.06 seconds after Back (section 6); Back was not tried on the deployed site, where the page must first open a new connection to Render.
- **Letting go of the socket.** While Render still runs an old server, the old server answers `leave` with `bad_message`. A page coming back from the cache could then have shown "Something went wrong". The page lets go of its socket right after `leave`, so no answer can reach it.
- **Reconnects probably keep their seat.** A page that drops its connection to reconnect after a missing `pong` sends no `leave`. If its close frame reaches the proxy, it is probably held about 10 seconds like a closed tab's, so the page can come back to its seat in that time. This was not measured with the page's own reconnect: the 10 seconds come from closed tabs and lone close frames in a quiet room, and a reload's close was not held (section 4, point 3). If the network is really gone, the close never reaches the proxy, and the old player stays until the proxy lets go (section 7).
- **No deploy order needed.** Unlike other new messages, `leave` works with an old server too: its `bad_message` also takes the player out at once.
- **No false leaves.** By the HTML standard, `pagehide` comes only when a page is unloaded or put into the cache, never when you switch tabs or minimise the window. In the tests, a frozen tab and a download fired none either.

### What pull request 7 still does

The 1-second close wait shortens the closes that the server starts itself:

- **A frame over 64 KiB:** on the deployed site it now leaves after 1.08 to 1.09 seconds; with the old wait it took 10 on one computer.
- **A shutdown with a browser that stopped reading:** on one computer it ends after about 2 seconds instead of 20.

`--ws-ping-timeout 29` keeps the 30 to 50 seconds for a lost connection wherever the server's pings reach the page, which on the deployed site they do not (section 7). With the next uvicorn upgrade `app/ws_protocol.py` goes, and `--ws-ping-timeout` becomes 30 to keep the 30 to 50 seconds (the guide, section 9, "The next uvicorn upgrade").

## 6. How it was checked

### Before merging

- **Backend tests:** 219 pass, among them `leave` through the relay in `test_ws_layer.py`. Type checks and the build pass too.
- **A relay that answers close frames like Render's proxy** (local, headless Edge):
  - closed tab: 0.00 to 0.01 s (3 rounds); a page without `leave` took 10.02 s through the same relay
  - away and Back: the player left after 0.02 s, and Back joined again 0.06 s later (2 rounds)
- **Against a local server with the deployed flags,** before the review's last change: milestone 1 (48), the invite link (31) and looking with F (50) all pass.
- **Independent review:** three reviewers, for real browsers, the server and the guide, each finding checked by a skeptic.
  - In Edge 157, `leave` reached the server before the close frame on tab close, reload, Change name and navigation; in Chrome 157, on tab close, reload and navigation.
  - A frozen page and a download sent none.

### On the deployed site, after 13:02 (when pull request 8 was live)

| Check | Before | After |
|---|---|---|
| Closed tab, headless Edge, 3 rounds | 10.06 to 10.07 s | 0.04 to 0.05 s |
| Reload, 3 rounds | 0.43 to 0.52 s | 0.07 to 0.09 s |
| A client sends `leave` | answered with `bad_message` (old server) | leave after 0.04 s, no error (3 rounds) |
| Checks of milestone 1 | 47 of 48 | 48 of 48 |
| Invite link | 31 of 31 | 31 of 31 |
| Looking with F | 11 of 11 | 11 of 11 |

### Not checked

- **Firefox and Safari:** neither is installed here.
- **Phones:** not part of version 1. iOS is reported not to fire `pagehide` when a tab or the whole app is closed.
- **Quitting the whole browser, and a tab that Chrome's Memory Saver discards,** were not tried on the deployed site. Neither may send `leave`: Chrome's documentation says a discard fires no events, and in the review, closing headless Edge over DevTools skipped `pagehide`. Both still end the connection. On one computer, in headless Edge, a discard, a crashed tab and closing the browser over DevTools each sent a close frame within 2 seconds, and behind Render's proxy a close frame takes the player out after about 10 seconds (section 4). A browser killed outright sends only a TCP reset, which was not measured on the deployed site. Section 7 is about connections that nobody closes.

## 7. Still open: a browser that vanishes may stay in the room

### What we know

- **On one computer** the server pings each page every 20 seconds and drops a connection that does not answer within 29 seconds, plus the 1-second close wait. A browser that vanishes therefore leaves after 30 to 50 seconds. The guide's token takeover depends on that window: a page that comes back within it takes its old player's place and keeps its seat (the guide, section 4, "Coming back").
- **On the deployed site** those pings never reach the page. A test client that joined and then never answered got no ping in about 20 minutes and was still in the room at the end (2026-11-16, 11:23 to 11:43). Something between server and browser answered the pings, and the only thing there is Render's proxy.
- So on the deployed site the server's pings cannot notice a vanished browser. When it leaves depends on when the proxy lets go of its connection, and that has not been measured.

### Why it matters

- **Lid shut, Wi-Fi gone, power cut:** a friend whose computer goes to sleep may stay at their seat, with the time running, long after they left. Nobody can sit on that seat meanwhile.
- **A full room:** someone who vanished still counts against the limit of 8.
- **A room that everyone else has left:** until the switch to the Starter plan (2026-11-18) the server ran on Render's free plan and slept once no browser had sent anything for 15 minutes, and that ended a vanished browser's connection too. The Starter plan never sleeps, so such a player stays until the proxy lets go, the next deploy or Render's maintenance (the guide, section 9, "A vanished browser on the deployed site").
- **A short break:** a page that comes back after a break would find its old player more often, which keeps its seat. That part is good, but the guide's "30 to 50 seconds" does not hold there.
- **A reload during a break:** a page reloaded during a break gets a new token. Its old character stays beside the new one for as long as the server has not noticed (the guide, section 9, "The twin after a reload").

The guide now says "30 to 50 seconds" only for one computer, and its hand checks ask to write down what happens on the deployed site.

### What we do not know

- **A really vanished browser.** The test client kept its TCP connection alive and only stopped answering. A computer that sleeps or loses its network leaves a dead TCP connection behind instead. In a quiet room the proxy can hardly tell the two apart: nothing reached the test client in 20 minutes, no ping and no message, and a vanished browser would be sent nothing either. Only TCP keepalives, which the test could not see, would differ, and only if the proxy sends them sooner than Linux's default of two hours. So in a quiet room a vanished browser may well stay 20 minutes or more. In a room where someone walks, the proxy has the others' moves to send and gets no acknowledgement. With Linux's defaults TCP keeps retrying for at least 15 minutes before it gives up, unless the proxy has a shorter timeout of its own. It could end sooner if the proxy stops reading from the server once it cannot write to the browser: the server's sends to that browser would then wait, its outbox (256 messages) would fill, and the server would take the player out itself.
- **An idle timeout.** Whether the proxy closes idle WebSocket connections at all is unknown. None came in 20 minutes, but the server's pings may count as activity.

### How to find out

- **By hand, on the deployed site:** use two computers, as in the guide's section 5 checks "Wi-Fi off for a minute" and "Lid closed". But keep Wi-Fi off, or the lid closed, until the watching computer shows the character leave, and for at most 30 minutes. Turning Wi-Fi on or opening the lid earlier ends the measurement: the page rejoins with its token and takes its old player's place in one step, so the others never see it leave. Write down the time on the watching computer, or "still there after 30 minutes", once in a room where someone walks and once in a quiet room.
- **By script:** a client would have to vanish without a trace, its packets dropped and nothing sent back. That needs a firewall rule or a second machine that can be unplugged. It was not done.

### A possible fix

The server could take out a player whose page has sent nothing for a while. Pages send `ping` every 30 seconds, or about once a minute in a hidden tab, and every message passes the proxy at once, so this works on the deployed site too. A limit of about 2 minutes would leave room for a slow hidden tab.

Things to settle first:

- **It reverses a rule of the guide.** The guide says that the server never removes a player for missing `ping` messages (section 4, "Who notices a lost browser"). The server's own pings were meant to do that job, and behind Render's proxy they cannot.
- **It sets the takeover window.** A page that comes back within the limit keeps its seat; after it, the seat and its time are gone.
- **The page must ping reliably.** The page holds a Web Lock so that Edge and Chrome do not freeze it, but a hidden tab's timers can still run only once a minute. The limit must stay well above that.
- **Measure first.** If the hand checks show that the proxy lets go within a minute or so, the fix may not be needed.

## 8. Lessons

- **Check a model against the real thing before building on it.** The relay matched the deployed site's 10 seconds by coincidence, for a different reason. Two numbers from the deployed site already did not fit it, and a probe on which the model and the proxy disagree would have shown that before a fix was built and deployed.
- **Measure on the deployed site after every fix.** A script that timed closes on the live server showed within minutes that pull request 7 had not helped.
- **Through a proxy, rely on messages, not on WebSocket control frames.** Render's proxy passes messages straight on but handles close frames and pings itself. A signal that matters belongs in a message.
- **Render's deploys are visible without its dashboard.** Render reports each deploy to GitHub as a deployment (environment `main - cozy-study-room-backend`), and `gh api` on the statuses shows when each deploy was live. Match a status to its deploy by the `dep-...` id at the end of its `log_url`, not by the deployment it is filed under: both times Render deployed twice in a row (pull requests 4 and 7), it filed the first deploy's `success` under the deployment before it.

## 9. Where to find more

- **Pull requests** (of the owner's working repository, which is not public):
  - pull request 7: the close wait
  - pull request 8: `leave`
  - pull request 9: the measured result
- **The guide, `docs/DEVELOPMENT.md`:**
  - section 4: "A closed tab on the deployed site", "Back and Forward", "The server's own close wait" and "Who notices a lost browser"
  - section 8: the two decisions of 2026-11-16
  - section 9: "A vanished browser on the deployed site" and "The next uvicorn upgrade"
- **The measuring scripts** ran from a temporary folder and are not in the repository. How each number was taken is in sections 3 and 4. To measure again:
  - **Exact frames:** a Node client that opens a TLS connection itself and writes masked WebSocket frames by hand, so it can send exactly the frames a case needs.
  - **Real tabs:** headless Edge, driven over the DevTools protocol, to close, reload or leave real tabs.
  - **Render's proxy on one computer:** a relay that answers a browser's close frame itself and ends its connection to the server 10 seconds later.
