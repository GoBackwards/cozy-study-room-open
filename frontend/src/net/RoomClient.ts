// The connection to a room: one WebSocket, kept alive, and replaced by a new
// one whenever it is lost.
//
// Nothing in src/net/ knows the game engine, and time comes from the browser's
// own timers (setTimeout, setInterval, performance.now). The game loop stops
// while the tab is hidden, and this page spends most of its life in a hidden
// tab.

import {
  CLOSE_BAD_MESSAGE,
  CLOSE_ROOM_FULL,
  cleanLook,
  newToken,
  parseServerMessage,
  wholeCharacters,
} from './protocol';
import type {
  ActRefusedMessage,
  ClientMessage,
  EraseRefusedMessage,
  ErrorCode,
  NoteErasedMessage,
  NotePostedMessage,
  NoteRefusedMessage,
  PlayerActedMessage,
  PlayerDndMessage,
  PlayerJoinedMessage,
  PlayerLeftMessage,
  PlayerMovedMessage,
  PlayerSatMessage,
  PlayerStatusMessage,
  PlayerStoodMessage,
  SitRefusedMessage,
  WelcomeMessage,
} from './protocol';

export type RoomConnection =
  | { state: 'connecting'; attempt: number } // attempt 1 is the first try after page load or after a drop
  | { state: 'connected'; you: string }
  | { state: 'full' } // the room is full; trying again quietly
  | { state: 'failed' }; // the server refused what this page sent; not trying again

// What a listener is told: how the connection is doing, and the room's news.
export type RoomEvent =
  | { type: 'connection'; connection: RoomConnection }
  | WelcomeMessage
  | PlayerJoinedMessage
  | PlayerMovedMessage
  | PlayerLeftMessage
  | PlayerSatMessage
  | SitRefusedMessage
  | PlayerStoodMessage
  | PlayerStatusMessage
  | PlayerActedMessage
  | ActRefusedMessage
  | PlayerDndMessage
  | NotePostedMessage
  | NoteRefusedMessage
  | NoteErasedMessage
  | EraseRefusedMessage;

export type RoomTiming = {
  moveIntervalMs: number; // while walking, at most one move per interval
  pingIntervalMs: number;
  pongDeadlineMs: number; // how long the server may stay silent after a ping
  welcomeDeadlineMs: number; // from opening a socket to its welcome
  retryDelaysMs: readonly number[]; // the last one repeats for ever
  roomFullRetryMs: number;
};

export const DEFAULT_TIMING: RoomTiming = {
  moveIntervalMs: 100,
  pingIntervalMs: 30_000,
  pongDeadlineMs: 10_000,
  welcomeDeadlineMs: 20_000,
  retryDelaysMs: [1000, 2000, 4000, 8000, 15_000],
  roomFullRetryMs: 15_000,
};

export type RoomClientOptions = {
  url: string;
  name: string;
  dnd?: boolean; // "do not disturb" from the start, for example after a reload
  look?: number | null; // the character you chose; null or nothing when your name decides
  timing?: Partial<RoomTiming>; // tests shorten the waits with this
};

// Tabs that hold the same shared lock do not wait for each other.
const LOCK_NAME = 'cozy-study-room';

type Timer = ReturnType<typeof setTimeout>;

// Where the client is in its loop.
type Phase =
  | 'idle' // connect() has not been called yet
  | 'opening' // a socket is being opened
  | 'joining' // join was sent; waiting for welcome
  | 'connected' // welcome arrived
  | 'waiting' // no socket; a timer starts the next attempt
  | 'stopped'; // close() was called, or the connection has failed

export class RoomClient {
  private readonly url: string;
  private readonly name: string;
  private readonly timing: RoomTiming;
  private readonly listeners = new Set<(event: RoomEvent) => void>();

  private phase: Phase = 'idle';
  private socket?: WebSocket;
  private errorCode?: ErrorCode; // from an error message on the current socket
  private attempt = 0; // the attempt that is running or comes next
  private retries = 0; // retry delays used since the last welcome
  private welcomes = 0;
  private releaseLock?: () => void;

  // Your own player id on the current connection, and the state of your
  // last sit: "none" when no sit waits for an answer, "asked" until the
  // answer arrives, and "withdrawn" when a stand was sent after the sit. The
  // answer to a withdrawn sit is dropped.
  private you?: string;
  private sitAnswer: 'none' | 'asked' | 'withdrawn' = 'none';

  // The messages that the server of the current connection takes, from its
  // welcome, whether your last act still waits for its answer, and whether
  // your position went out after that act, in a move or a stand.
  private accepted = new Set<string>();
  private actAsked = false;
  private positionAfterAct = false;
  // Whether your last note for the whiteboard still waits for its answer.
  private noteAsked = false;

  // Your status text as you last set it. After a welcome it is sent again
  // when the server has another text for you.
  private status = '';

  // Whether you want "do not disturb", as you last set it. Every join says
  // so, and after a welcome it is sent again when the server has another
  // value for you.
  private dnd: boolean;

  // The character you chose, or null when your name decides. Every join
  // says so, the first one and each one after a break. It stays as it is
  // while the page lives: "Change name" loads the page anew.
  private readonly look: number | null;

  // This page's secret, made once. Every join carries it. If the server
  // still has the player of an earlier join with this token, the new
  // connection takes that player's place, with its seat and the time on it.
  // The page makes the token itself, so that it has it even when a welcome
  // gets lost on its way. Kept in memory only: a reload makes a new one.
  private readonly token = newToken();

  // The latest position, and the one the server was told last.
  private x = 0;
  private y = 0;
  private sentX = 0;
  private sentY = 0;
  private sentAt = 0;

  private retryTimer?: Timer;
  private welcomeTimer?: Timer;
  private pingTimer?: Timer;
  private pongTimer?: Timer;
  private moveTimer?: Timer;

  constructor(options: RoomClientOptions) {
    this.url = options.url;
    this.name = options.name;
    this.dnd = options.dnd ?? false;
    // Cleaned here once more: nothing but a character or null may reach a
    // join, whoever hands it in.
    this.look = cleanLook(options.look);
    this.timing = { ...DEFAULT_TIMING, ...options.timing };
  }

  // How many welcomes arrived after the first one.
  get reconnects(): number {
    return Math.max(this.welcomes - 1, 0);
  }

  // Returns the function that ends the subscription.
  subscribe(listener: (event: RoomEvent) => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  // Call once, after subscribing. From then on the client keeps a connection
  // for as long as the page is open: the first attempt and every later
  // reconnect are the same loop.
  connect(x: number, y: number): void {
    if (this.phase !== 'idle') return;

    this.rememberPosition(x, y);
    this.holdLock();
    this.listenToBrowser();
    this.attempt = 1;
    this.emitConnection({ state: 'connecting', attempt: this.attempt });
    this.openSocket();
  }

  // Call every frame with where your character is, and whether it stands
  // still there (resting). The client decides when a move really goes out:
  // while it walks, at most one every moveIntervalMs; the place where it
  // comes to rest, at once. So the others learn that it stopped as soon as
  // they can, before an action of someone else at it that came later
  // (RemotePlayer.moveTo).
  sendMove(x: number, y: number, resting = false): void {
    // Remembered even when nothing can be sent: the next join starts from
    // here, so nobody sees you jump back after a reconnect.
    this.rememberPosition(x, y);

    if (!this.hasJoined() || this.isPositionSent()) return;
    if (resting) {
      clearTimeout(this.moveTimer);
      this.moveTimer = undefined;
      this.sendPosition();
      return;
    }
    if (this.moveTimer !== undefined) return;

    const wait = this.sentAt + this.timing.moveIntervalMs - performance.now();
    if (wait <= 0) {
      this.sendPosition();
      return;
    }
    // The timer sends the last position also when no frame calls sendMove
    // any more. In a hidden tab it would run late, by up to a second, so the
    // scene sends that place itself when the tab hides (RoomScene.endActions).
    this.moveTimer = setTimeout(() => {
      this.moveTimer = undefined;
      if (!this.isPositionSent()) this.sendPosition();
    }, wait);
  }

  // Asks the server for a seat. Returns false when nothing was sent: there
  // is no connection, or an earlier sit has no answer yet. The answer comes
  // as an event: player_sat with your own id, or sit_refused.
  sendSit(station: string): boolean {
    if (this.phase !== 'connected' || this.sitAnswer !== 'none') return false;
    this.send({ type: 'sit', station });
    this.sitAnswer = 'asked';
    return true;
  }

  // Tells the server that your character stood up, and where it stands now.
  // Without a connection nothing is sent: the next join carries the position.
  // If that join takes the place of your old player, the server still has
  // that player's seat for you. The welcome names the seat, and the listener
  // must call this again then.
  sendStand(x: number, y: number): void {
    this.rememberPosition(x, y);
    if (this.phase !== 'connected') return;

    clearTimeout(this.moveTimer);
    this.moveTimer = undefined;
    this.send({ type: 'stand', x: this.x, y: this.y });
    this.markPositionSent();
    if (this.sitAnswer === 'asked') this.sitAnswer = 'withdrawn';
  }

  // A bonk or a wave, at a player or, with target null, at the whole room.
  // Returns false when nothing was sent: there is no connection, the server
  // does not take act (it is older than the actions), or your last act has
  // no answer yet. The answer comes as an event: player_acted with your own
  // id, or act_refused. An act without an answer is forgotten with its
  // connection, and nothing is sent again after a reconnect. A position that
  // goes out after the act and before its answer counts: see movedAfterAct.
  sendAct(kind: string, target: string | null): boolean {
    if (!this.accepts('act') || this.actAsked) return false;
    // Your character's latest place goes first, if it has not gone out yet:
    // where it came to rest, or where it is now on its walk. The others then
    // know where you are before you act. If you had stopped, they see you
    // stop first, and turn you as your own screen does.
    if (!this.isPositionSent()) {
      clearTimeout(this.moveTimer);
      this.moveTimer = undefined;
      this.sendPosition();
    }
    this.send({ type: 'act', kind, target });
    this.actAsked = true;
    this.positionAfterAct = false;
    return true;
  }

  // Whether your position went out after your last act and before its
  // answer: your character walked on, or stood up, maybe stopping again
  // before the answer came. Read it when the answer comes, player_acted with
  // your own id. Every other screen gets that move or stand after the act,
  // and leaves out your turn and your hit (RemotePlayer.moveTo and stand).
  get movedAfterAct(): boolean {
    return this.positionAfterAct;
  }

  // Switches "do not disturb" on or off. The server tells everyone, you
  // included: it comes back as a player_dnd event. Without a connection, or
  // with a server that does not take set_dnd, it goes out with the next join,
  // and right after a welcome that lists set_dnd but says otherwise.
  setDnd(on: boolean): void {
    this.dnd = on;
    if (this.accepts('set_dnd')) this.send({ type: 'set_dnd', dnd: on });
  }

  // Whether the server of the current connection takes this message. False
  // without a connection.
  accepts(type: string): boolean {
    return this.phase === 'connected' && this.accepted.has(type);
  }

  // Sets your status text; an empty text takes it away. The server cleans
  // the text and sends it to everyone in the room, you included: it comes
  // back as a player_status event. Without a connection it goes out after
  // the next welcome, unless the server has that very text for you then.
  setStatus(text: string): void {
    // A pasted text can hold half an emoji, and the server refuses a message
    // with one in it.
    this.status = wholeCharacters(text);
    if (this.phase === 'connected') this.send({ type: 'set_status', status: this.status });
  }

  // Puts a note on the room's whiteboard. Returns false when nothing was
  // sent: there is no connection, the server does not take post_note (it is
  // older than the whiteboard), or your last note has no answer yet. The
  // answer comes as an event: note_posted with your own id in "by", or
  // note_refused. A note without an answer is forgotten with its connection,
  // and nothing is sent again after a reconnect: the server may have kept
  // it, and a second one would hang on the board twice.
  postNote(text: string): boolean {
    if (!this.accepts('post_note') || this.noteAsked) return false;
    // A pasted text can hold half an emoji, and the server refuses a message
    // with one in it.
    this.send({ type: 'post_note', text: wholeCharacters(text) });
    this.noteAsked = true;
    return true;
  }

  // Takes a note off the whiteboard, by the id that the server gave it.
  // Returns false when nothing was sent: there is no connection, or the
  // server does not take erase_note. Several can be on their way at a time:
  // each gets its own answer, which names the note, note_erased or
  // erase_refused.
  eraseNote(id: string): boolean {
    if (!this.accepts('erase_note')) return false;
    this.send({ type: 'erase_note', id });
    return true;
  }

  // Stops for good: timers, listeners, lock and socket.
  close(): void {
    this.stop();
    this.listeners.clear();
  }

  // --- One attempt: open, join, welcome ------------------------------------

  private openSocket(): void {
    if (this.phase === 'stopped') return;
    clearTimeout(this.retryTimer);
    this.retryTimer = undefined;

    let socket: WebSocket;
    try {
      socket = new WebSocket(this.url);
    } catch (error) {
      // The browser refuses the address itself, for example ws:// on a page
      // that was loaded over https. Trying again would not change that.
      console.error('[room] cannot open a socket', error);
      this.fail();
      return;
    }

    this.socket = socket;
    this.phase = 'opening';
    this.errorCode = undefined;
    // Counted from here and not from "open": a server that is still waking up
    // may leave the handshake hanging.
    this.welcomeTimer = setTimeout(
      () => this.dropAndRetry('no welcome in time'),
      this.timing.welcomeDeadlineMs,
    );

    // A dropped socket may still have events on their way, so every handler
    // first makes sure that its socket is still the current one.
    socket.onopen = () => {
      if (socket === this.socket) this.handleOpen();
    };
    socket.onmessage = (event) => {
      if (socket === this.socket) this.handleMessage(event.data);
    };
    socket.onclose = (event) => {
      if (socket === this.socket) this.handleClose(event.code, event.reason);
    };
  }

  private handleOpen(): void {
    console.info('[room] socket opened');
    this.send({
      type: 'join',
      name: this.name,
      x: this.x,
      y: this.y,
      token: this.token,
      dnd: this.dnd,
      look: this.look,
    });
    // The join carries a position, so it counts as the last one sent.
    this.markPositionSent();
    this.phase = 'joining';
  }

  private handleMessage(data: unknown): void {
    // Anything at all from the server proves that the connection is alive,
    // and ends the check that waits for such a sign.
    clearTimeout(this.pongTimer);
    this.pongTimer = undefined;

    // A message this page does not know is ignored, so that a tab left open
    // across a deploy survives a newer server.
    const message = typeof data === 'string' ? parseServerMessage(data) : null;
    if (message === null) return;

    switch (message.type) {
      case 'welcome':
        this.handleWelcome(message);
        break;
      case 'player_joined':
      case 'player_moved':
      case 'player_left':
      case 'player_stood':
      case 'player_status':
        this.emit(message);
        break;
      case 'player_sat':
        // Someone else sat down, or this is the answer to your own sit.
        if (message.id !== this.you || this.takeSitAnswer()) this.emit(message);
        break;
      case 'sit_refused':
        if (this.takeSitAnswer()) this.emit(message);
        break;
      case 'player_acted':
        // Someone acted, or this is the answer to your own act.
        if (message.id === this.you) this.actAsked = false;
        this.emit(message);
        break;
      case 'act_refused':
        this.actAsked = false;
        this.emit(message);
        break;
      case 'player_dnd':
        this.emit(message);
        break;
      case 'note_posted':
        // Someone pinned a note, or this is the answer to your own.
        if (message.by === this.you) this.noteAsked = false;
        this.emit(message);
        break;
      case 'note_refused':
        this.noteAsked = false;
        this.emit(message);
        break;
      case 'note_unread':
        // The answer to your own note, which the reader could not read: a
        // refusal for a reason that the page has no words for. Someone
        // else's is nothing: this page never saw that note.
        if (message.by !== this.you) break;
        this.noteAsked = false;
        this.emit({ type: 'note_refused', reason: 'unreadable' });
        break;
      case 'note_erased':
      case 'erase_refused':
        this.emit(message);
        break;
      case 'error':
        // The server closes the socket next; handleClose acts on the code.
        this.errorCode = message.code;
        break;
      case 'pong':
        break; // it has done its job as a sign of life
      default: {
        // tsc fails here when a new message is not handled above.
        const unhandled: never = message;
        return unhandled;
      }
    }
  }

  private handleWelcome(message: WelcomeMessage): void {
    if (this.phase !== 'joining') return; // a welcome only ever answers a join

    clearTimeout(this.welcomeTimer);
    this.welcomeTimer = undefined;
    this.phase = 'connected';
    // Only a welcome starts the retry delays over. If "open" did, a server
    // that accepts and then refuses would be tried once a second, for ever.
    this.attempt = 0;
    this.retries = 0;
    this.welcomes += 1;
    this.you = message.you;
    this.accepted = new Set(message.accepts);
    this.pingTimer = setInterval(() => this.checkConnection(), this.timing.pingIntervalMs);

    console.info(`[room] welcome: you are ${message.you}, ${message.players.length} others here`);
    this.emitConnection({ state: 'connected', you: message.you });
    this.emit(message);
    // The server has no text for a new player, and the old player's text
    // for one that took an old player's place. Your own text goes out when
    // it is another one, also when yours is empty.
    if (this.status !== message.status) this.send({ type: 'set_status', status: this.status });
    // The join said what you want, so a server that knows "do not disturb"
    // has it already. This is only for a value that changed meanwhile.
    if (this.accepted.has('set_dnd') && this.dnd !== message.dnd) this.send({ type: 'set_dnd', dnd: this.dnd });
  }

  private handleClose(code: number, reason: string): void {
    console.info(`[room] closed: code ${code}, reason "${reason}"`);
    this.forgetSocket();

    // The error message and the close code say the same thing. Either one is
    // enough, in case the other got lost on the way.
    if (code === CLOSE_BAD_MESSAGE || this.errorCode === 'bad_message') {
      this.fail();
    } else if (code === CLOSE_ROOM_FULL || this.errorCode === 'room_full') {
      this.waitForRoom();
    } else {
      this.retryLater();
    }
  }

  // --- After an attempt or a connection ended ------------------------------

  private retryLater(): void {
    const delays = this.timing.retryDelaysMs;
    const delay = delays[Math.min(this.retries, delays.length - 1)];
    this.retries += 1;
    this.attempt += 1;
    this.phase = 'waiting';
    this.retryTimer = setTimeout(() => this.openSocket(), delay);

    console.info(`[room] trying again in ${delay} ms`);
    // Said now and not after the delay, so that the label changes at once.
    this.emitConnection({ state: 'connecting', attempt: this.attempt });
  }

  // The room is full. The state stays "full" through every further attempt,
  // until a welcome arrives or an attempt ends in some other way.
  private waitForRoom(): void {
    const delay = this.timing.roomFullRetryMs;
    this.phase = 'waiting';
    this.retryTimer = setTimeout(() => this.openSocket(), delay);

    console.info(`[room] the room is full; trying again in ${delay} ms`);
    this.emitConnection({ state: 'full' });
  }

  // The server refused what this page sent, and would refuse it again.
  private fail(): void {
    this.stop();
    this.emitConnection({ state: 'failed' });
  }

  private dropAndRetry(why: string): void {
    console.info(`[room] dropped: ${why}`);
    this.dropSocket();
    this.retryLater();
  }

  // Lets go of a socket without waiting for its close event: a dead socket
  // can take a minute to report that it is closed.
  private dropSocket(): void {
    const socket = this.socket;
    if (socket === undefined) return;

    this.forgetSocket();
    socket.onopen = null;
    socket.onmessage = null;
    socket.onclose = null;
    try {
      socket.close();
    } catch {
      // It is gone either way.
    }
  }

  // Forgets the current socket, and stops every timer that belongs to it.
  private forgetSocket(): void {
    this.socket = undefined;
    // A sit, an act or a note without an answer is forgotten with its
    // connection, and so is what its server takes.
    this.you = undefined;
    this.sitAnswer = 'none';
    this.actAsked = false;
    this.noteAsked = false;
    this.accepted.clear();
    clearTimeout(this.welcomeTimer);
    clearInterval(this.pingTimer);
    clearTimeout(this.pongTimer);
    clearTimeout(this.moveTimer);
    this.welcomeTimer = undefined;
    this.pingTimer = undefined;
    this.pongTimer = undefined;
    this.moveTimer = undefined;
  }

  private stop(): void {
    this.phase = 'stopped';
    clearTimeout(this.retryTimer);
    this.retryTimer = undefined;
    this.dropSocket();
    this.stopListeningToBrowser();
    this.releaseLock?.();
    this.releaseLock = undefined;
  }

  // --- Staying connected ----------------------------------------------------

  // Sends a ping, and drops the connection if the server says nothing at all
  // before the deadline. Whatever the server says first ends the check: see
  // handleMessage(). So a new check can start as soon as the last one was
  // answered, for example when the computer is back online. A hidden tab
  // runs its timers late; by then the answer has long ended the check.
  // On Render's free plan the ping also keeps the server from going to sleep
  // while everyone sits still.
  private checkConnection(): void {
    if (this.pongTimer !== undefined) return; // a check waits for its answer

    this.send({ type: 'ping' });
    this.pongTimer = setTimeout(() => {
      this.pongTimer = undefined;
      this.dropAndRetry('no answer to ping');
    }, this.timing.pongDeadlineMs);
  }

  // The network is back, or someone looks at the tab again. Both are good
  // moments to stop waiting, and to make sure that a connection which looks
  // fine really is.
  private readonly wakeUp = (): void => {
    if (this.phase === 'waiting') this.openSocket();
    else if (this.phase === 'connected') this.checkConnection();
  };

  private readonly onVisibilityChange = (): void => {
    if (document.visibilityState === 'visible') this.wakeUp();
  };

  // The page is going away: its tab closes, it reloads, or it goes to
  // another page. Say so in a message, whatever event.persisted says. The
  // socket's own close comes too, but Render's proxy tells the server about
  // a closed tab's close only 10 seconds later, while a message gets through
  // at once. And a page that goes to another page usually goes into the
  // back/forward cache instead: Edge and Chrome keep its socket open, answer
  // the server's pings for it, and close it only on Back or Forward, or when
  // the page leaves the cache (after 10 minutes in Edge). So leave is what
  // takes your player out (docs/DEVELOPMENT.md, section 4, "A closed tab on
  // the deployed site"). The socket is let go at once, so that no answer to
  // leave can end the page: a page that comes back from the cache joins
  // again, as someone new.
  private readonly onPageHide = (): void => {
    if (!this.hasJoined()) return;
    this.send({ type: 'leave' });
    this.dropAndRetry('the page is hidden');
  };

  // addEventListener, never window.onfocus and the like: there is only one
  // slot of each, and the game engine already uses them. The typeof checks
  // let this class run where there is no page at all, such as a test under
  // Node.
  private listenToBrowser(): void {
    if (typeof window !== 'undefined') {
      window.addEventListener('online', this.wakeUp);
      window.addEventListener('pagehide', this.onPageHide);
    }
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', this.onVisibilityChange);
    }
  }

  private stopListeningToBrowser(): void {
    if (typeof window !== 'undefined') {
      window.removeEventListener('online', this.wakeUp);
      window.removeEventListener('pagehide', this.onPageHide);
    }
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', this.onVisibilityChange);
    }
  }

  // Edge and Chrome put background tabs to sleep, and a sleeping tab cannot
  // send ping. They leave a tab alone while it holds a Web Lock.
  private holdLock(): void {
    if (typeof navigator === 'undefined') return;

    navigator.locks
      ?.request(LOCK_NAME, { mode: 'shared' }, () => {
        // The lock is held until the promise returned here is resolved.
        return new Promise<void>((release) => {
          if (this.phase === 'stopped') release();
          else this.releaseLock = release;
        });
      })
      .catch(() => {
        // Without the lock everything still works while the tab is awake.
      });
  }

  // --- Small helpers ----------------------------------------------------------

  // The answer to your sit has arrived. Returns false when it must be
  // dropped: you stood up after asking, so the server has you standing, and
  // the answer is news from before that.
  private takeSitAnswer(): boolean {
    const wanted = this.sitAnswer === 'asked';
    this.sitAnswer = 'none';
    return wanted;
  }

  private rememberPosition(x: number, y: number): void {
    this.x = Math.round(x);
    this.y = Math.round(y);
  }

  private hasJoined(): boolean {
    return this.phase === 'joining' || this.phase === 'connected';
  }

  private isPositionSent(): boolean {
    return this.x === this.sentX && this.y === this.sentY;
  }

  private sendPosition(): void {
    this.send({ type: 'move', x: this.x, y: this.y });
    this.markPositionSent();
  }

  private markPositionSent(): void {
    this.sentX = this.x;
    this.sentY = this.y;
    this.sentAt = performance.now();
    if (this.actAsked) this.positionAfterAct = true;
  }

  private send(message: ClientMessage): void {
    this.socket?.send(JSON.stringify(message));
  }

  private emit(event: RoomEvent): void {
    for (const listener of this.listeners) listener(event);
  }

  private emitConnection(connection: RoomConnection): void {
    this.emit({ type: 'connection', connection });
  }
}
