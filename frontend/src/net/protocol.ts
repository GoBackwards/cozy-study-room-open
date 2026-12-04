// The messages the browser and the server send each other, and the few rules
// both sides share. backend/app/protocol.py describes the same messages:
// change the two files together.

export type Player = {
  id: string;
  name: string;
  // Where the player stands. For a player who sits: the last position the
  // server got before the sit, which is where it stood or shortly before.
  x: number;
  y: number;
  // The name of the seat the player sits on, or null while it stands.
  station: string | null;
  // Whole seconds since it sat down, counted when the server built the
  // message; 0 while it stands.
  seated_for: number;
  // What the player says it is doing, as the server keeps it; empty when it
  // says nothing.
  status: string;
  // Whether the player has "do not disturb" on.
  dnd: boolean;
  // The character that the player chose, from 0 to LOOKS - 1, or null: then
  // the character follows from the name (lookOf in entities/character.ts).
  // Null too from a server older than the choice, which sends none.
  look: number | null;
};

// A note on the room's whiteboard.
export type Note = {
  // Made by the server: "n_" and 8 hex characters, one of a kind on its board.
  id: string;
  // The writer's name in the room when the note was written. It is a text
  // and no proof: the room has no accounts.
  name: string;
  // The note as the server keeps it.
  text: string;
  // Whole seconds since it was written, counted when the server built the
  // message, like seated_for: the server's clock is not this page's.
  age: number;
};

// Browser to server.
// token: this page's secret, the same in every join. If the server still
// has the player of an earlier join with it, this join takes that player's
// place.
// dnd: whether you have "do not disturb" on, so that it is never off for a
// moment after a reconnect. An older server ignores it.
// look: the character you chose, or null when your name decides. An older
// server ignores it, and its welcome then names none (WelcomeMessage).
export type JoinMessage = {
  type: 'join';
  name: string;
  x: number;
  y: number;
  token: string;
  dnd: boolean;
  look: number | null;
};
export type MoveMessage = { type: 'move'; x: number; y: number };
export type PingMessage = { type: 'ping' };
export type SitMessage = { type: 'sit'; station: string };
export type StandMessage = { type: 'stand'; x: number; y: number };
// An empty text takes the status text away.
export type SetStatusMessage = { type: 'set_status'; status: string };
// A bonk or a wave. target: the player it is aimed at, or null for a wave at
// the whole room. Sent only to a server whose welcome lists 'act'.
export type ActMessage = { type: 'act'; kind: string; target: string | null };
// Switches "do not disturb" on or off. Sent only to a server whose welcome
// lists 'set_dnd'.
export type SetDndMessage = { type: 'set_dnd'; dnd: boolean };
// The page is going away: closed, reloaded, or left for another page.
export type LeaveMessage = { type: 'leave' };
// A note for the room's whiteboard. The server cleans the text like a status
// text and keeps its first 80 characters. Sent only to a server whose welcome
// lists 'post_note'.
export type PostNoteMessage = { type: 'post_note'; text: string };
// Takes a note off the whiteboard, your own or anyone's. id: the note's id,
// as the server told it. Sent only to a server whose welcome lists
// 'erase_note'.
export type EraseNoteMessage = { type: 'erase_note'; id: string };
export type ClientMessage =
  | JoinMessage
  | MoveMessage
  | PingMessage
  | SitMessage
  | StandMessage
  | SetStatusMessage
  | ActMessage
  | SetDndMessage
  | LeaveMessage
  | PostNoteMessage
  | EraseNoteMessage;

// Server to browser.
export type WelcomeMessage = {
  type: 'welcome';
  you: string;
  players: Player[];
  // What the server has for you: nothing after an ordinary join, and the
  // seat, its time and the status text of your connection before when this
  // connection took its place.
  station: string | null;
  seated_for: number;
  status: string;
  // Whether the server has you with "do not disturb" on: what your join said.
  dnd: boolean;
  // The character that the server has for you: the one your join chose, or
  // null when it has none: your join chose none, or the server is older
  // than the choice and ignored it. Everyone else is told the same, so your
  // own character is drawn by this, not by what you chose.
  look: number | null;
  // The messages this server takes from now on; empty from a server older
  // than the actions. A page sends a newer message only when it is listed.
  accepts: string[];
  // How many seconds a player waits after a bonk or a wave before its next
  // one, where the server's welcome names a wait. Only a server from before
  // the wait was taken out names one, 5 seconds (the guide, section 8,
  // 2026-11-22); 0 from every other server: no wait.
  act_wait: number;
  // The room's whiteboard at this moment, oldest note first. Empty from a
  // server older than the whiteboard, which also lists no 'post_note'.
  notes: Note[];
};
export type PlayerJoinedMessage = { type: 'player_joined'; player: Player };
export type PlayerMovedMessage = { type: 'player_moved'; id: string; x: number; y: number };
export type PlayerLeftMessage = { type: 'player_left'; id: string };
// Sent to everyone, also to the player who asked: for that player it is the
// answer to its sit.
export type PlayerSatMessage = { type: 'player_sat'; id: string; station: string };
// The other answer to a sit, sent to the player who asked and to nobody else.
export type SitRefusedMessage = { type: 'sit_refused'; station: string };
export type PlayerStoodMessage = { type: 'player_stood'; id: string; x: number; y: number };
// Sent to everyone, also to the player who set it: the text as the server
// keeps it, which can be shorter than what was typed.
export type PlayerStatusMessage = { type: 'player_status'; id: string; status: string };
// Sent to everyone, also to the player who acted: for that player it is the
// answer to its act. kind can be one this page does not know: it shows nothing
// for it.
export type PlayerActedMessage = {
  type: 'player_acted';
  id: string;
  kind: string;
  target: string | null;
};
// The other answer to an act, sent to the player who acted and to nobody
// else. reason says why: 'gone' (the target is not here, or a bonk has no
// target), 'seated' (a bonk from you while you sit: someone who sits cannot
// bonk), 'quiet' (you have "do not disturb" on) or 'busy' (the target has
// it on). A server from before the wait was taken out also says 'wait':
// the wait that it kept after your last action still runs. A page takes a
// reason it does not know as a refusal all the same, so a reason added
// later needs no order of deploying.
export type ActRefusedMessage = {
  type: 'act_refused';
  kind: string;
  target: string | null;
  reason: string;
};
// Sent to everyone, also to the player who switched it: "do not disturb" is
// on or off.
export type PlayerDndMessage = { type: 'player_dnd'; id: string; dnd: boolean };
// A note has gone on the whiteboard. Sent to everyone, also to the player
// who wrote it (by): for that player it is the answer to its post_note.
export type NotePostedMessage = { type: 'note_posted'; by: string; note: Note };
// The other answer to a post_note, sent to the player who wrote and to
// nobody else. reason says why: 'empty' (nothing was left of the text once
// it was cleaned), 'full' (the board holds as many notes as it can) or
// 'unsaved' (the server could not keep it). A page takes a reason it does
// not know as a refusal all the same.
export type NoteRefusedMessage = { type: 'note_refused'; reason: string };
// A note was taken off the whiteboard. Sent to everyone, also to the player
// who erased it (by): for that player it is the answer to its erase_note.
export type NoteErasedMessage = { type: 'note_erased'; by: string; id: string };
// The other answer to an erase_note, sent to the player who asked and to
// nobody else. reason: 'gone' (no such note on this board: someone else
// erased it a moment before) or 'unsaved' (the server could not do it).
export type EraseRefusedMessage = { type: 'erase_refused'; id: string; reason: string };
// No message of the server's: what the reader below makes of a note_posted
// whose note it cannot read. For the player who wrote (by) it is still the
// answer to a post_note, and RoomClient hands it on as a refusal; for
// everyone else it is nothing.
export type NoteUnreadMessage = { type: 'note_unread'; by: string };
export type PongMessage = { type: 'pong' };
export type ErrorCode = 'room_full' | 'bad_message';
export type ErrorMessage = { type: 'error'; code: ErrorCode };
export type ServerMessage =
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
  | EraseRefusedMessage
  | NoteUnreadMessage
  | PongMessage
  | ErrorMessage;

export const MAX_NAME_LENGTH = 20;
// How many characters there are to choose from. A look is a whole number
// from 0 to LOOKS - 1, in the order of CHARACTERS in art/pack.py, which
// writes their pictures. The same number as LOOKS in backend/app/rooms.py.
export const LOOKS = 20;

// After an error message the server closes the socket with one of these codes.
export const CLOSE_BAD_MESSAGE = 4000;
export const CLOSE_ROOM_FULL = 4001;

// The whiteboard's two limits, as the server keeps them (MAX_NOTES and
// MAX_NOTE_LENGTH in backend/app/board.py): how many notes a board holds,
// and how many characters the server keeps of one note. The server counts
// characters as Python does, so a note of 80 emoji is twice as long for
// JavaScript's .length: the reader below never looks at a length.
export const MAX_NOTES = 20;
export const MAX_NOTE_LENGTH = 80;
// The largest age of a note, in seconds: a hundred years. No note is older
// than that, and a much larger number is no moment at all for the page's
// clock (a Date ends about 270,000 years from 1970): the page that writes
// such a moment throws. The server works an age out from its own clock and
// sends no such number; a file of notes that someone changed by hand could.
const OLDEST_NOTE = 100 * 365 * 24 * 60 * 60;

const ROOM_ID_PATTERN = /^[0-9a-f]{32}$/;

// Turns the text of one frame into a message, or into null when the text is
// not a message this page knows. JSON.parse returns `any`, so the compiler
// checks nothing here: every field is checked by hand.
export function parseServerMessage(text: string): ServerMessage | null {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (!isObject(data)) return null;

  switch (data.type) {
    case 'welcome':
      return parseWelcome(data);
    case 'player_joined':
      return parsePlayerJoined(data);
    case 'player_moved':
      return parsePlayerMoved(data);
    case 'player_left':
      return typeof data.id === 'string' ? { type: 'player_left', id: data.id } : null;
    case 'player_sat':
      return typeof data.id === 'string' && typeof data.station === 'string'
        ? { type: 'player_sat', id: data.id, station: data.station }
        : null;
    case 'sit_refused':
      return typeof data.station === 'string'
        ? { type: 'sit_refused', station: data.station }
        : null;
    case 'player_stood':
      return parsePlayerStood(data);
    case 'player_status':
      return typeof data.id === 'string' && typeof data.status === 'string'
        ? { type: 'player_status', id: data.id, status: data.status }
        : null;
    case 'player_acted':
      return typeof data.id === 'string' && typeof data.kind === 'string' && isTarget(data.target)
        ? { type: 'player_acted', id: data.id, kind: data.kind, target: data.target }
        : null;
    case 'act_refused':
      return typeof data.kind === 'string' && isTarget(data.target) && typeof data.reason === 'string'
        ? { type: 'act_refused', kind: data.kind, target: data.target, reason: data.reason }
        : null;
    case 'player_dnd':
      return typeof data.id === 'string' && typeof data.dnd === 'boolean'
        ? { type: 'player_dnd', id: data.id, dnd: data.dnd }
        : null;
    case 'note_posted':
      return parseNotePosted(data);
    case 'note_refused':
      return typeof data.reason === 'string' ? { type: 'note_refused', reason: data.reason } : null;
    case 'note_erased':
      return typeof data.by === 'string' && typeof data.id === 'string'
        ? { type: 'note_erased', by: data.by, id: data.id }
        : null;
    case 'erase_refused':
      return typeof data.id === 'string' && typeof data.reason === 'string'
        ? { type: 'erase_refused', id: data.id, reason: data.reason }
        : null;
    case 'pong':
      return { type: 'pong' };
    case 'error':
      return isErrorCode(data.code) ? { type: 'error', code: data.code } : null;
    default:
      return null;
  }
}

function parseWelcome(data: Record<string, unknown>): WelcomeMessage | null {
  if (typeof data.you !== 'string' || !Array.isArray(data.players)) return null;

  const players: Player[] = [];
  for (const entry of data.players) {
    const player = parsePlayer(entry);
    if (player === null) return null;
    players.push(player);
  }
  const { station, seated_for, status, dnd, look, accepts, act_wait } = data;
  return {
    type: 'welcome',
    you: data.you,
    players,
    // An older server sends none of these three: you stand and say nothing.
    station: typeof station === 'string' ? station : null,
    seated_for: isFiniteNumber(seated_for) ? seated_for : 0,
    status: typeof status === 'string' ? status : '',
    // A server older than "do not disturb" sends none: you have it off there.
    dnd: dnd === true,
    // A server older than the choice of a character sends none: your name
    // decides there, whatever your join said.
    look: cleanLook(look),
    // A server older than the actions sends neither: it takes no act. And
    // a server without the wait sends no act_wait: 0, no wait.
    accepts: Array.isArray(accepts)
      ? accepts.filter((type): type is string => typeof type === 'string')
      : [],
    act_wait: isFiniteNumber(act_wait) && act_wait > 0 ? act_wait : 0,
    notes: parseNotes(data.notes),
  };
}

function parsePlayerJoined(data: Record<string, unknown>): PlayerJoinedMessage | null {
  const player = parsePlayer(data.player);
  return player === null ? null : { type: 'player_joined', player };
}

function parsePlayerMoved(data: Record<string, unknown>): PlayerMovedMessage | null {
  const { id, x, y } = data;
  if (typeof id !== 'string' || !isFiniteNumber(x) || !isFiniteNumber(y)) return null;
  return { type: 'player_moved', id, x, y };
}

function parsePlayerStood(data: Record<string, unknown>): PlayerStoodMessage | null {
  const { id, x, y } = data;
  if (typeof id !== 'string' || !isFiniteNumber(x) || !isFiniteNumber(y)) return null;
  return { type: 'player_stood', id, x, y };
}

function parsePlayer(value: unknown): Player | null {
  if (!isObject(value)) return null;
  const { id, name, x, y, station, seated_for, status, dnd, look } = value;
  if (typeof id !== 'string' || typeof name !== 'string') return null;
  if (!isFiniteNumber(x) || !isFiniteNumber(y)) return null;
  // An older server leaves out some of the last three fields. Without
  // station and seated_for the player stands; without status it says
  // nothing.
  return {
    id,
    name,
    x,
    y,
    station: typeof station === 'string' ? station : null,
    seated_for: isFiniteNumber(seated_for) ? seated_for : 0,
    status: typeof status === 'string' ? status : '',
    // An older server sends none: nobody has "do not disturb" on there.
    dnd: dnd === true,
    // An older server sends none, and so does a player who chose none: the
    // name decides. A number that is no character of this page counts as
    // none, and the message is still taken.
    look: cleanLook(look),
  };
}

function parseNotePosted(data: Record<string, unknown>): NotePostedMessage | NoteUnreadMessage | null {
  if (typeof data.by !== 'string') return null;
  const note = parseNote(data.note);
  // Without a note that can be read, the message still says whose answer
  // it is: that player's page must not wait for another one.
  return note !== null ? { type: 'note_posted', by: data.by, note } : { type: 'note_unread', by: data.by };
}

// The whiteboard of a welcome. A welcome is never dropped because of a note:
// one that cannot be read is left out alone, and a server older than the
// whiteboard, which sends no notes at all, has an empty board.
function parseNotes(value: unknown): Note[] {
  if (!Array.isArray(value)) return [];
  const notes: Note[] = [];
  for (const entry of value) {
    const note = parseNote(entry);
    if (note !== null) notes.push(note);
  }
  return notes;
}

// Reads one note, or gives null for one with a field missing or of the wrong
// kind. Only the kinds are checked, never a length: how long a note may be
// is the server's rule, and the server counts as Python does (MAX_NOTE_LENGTH
// above).
function parseNote(value: unknown): Note | null {
  if (!isObject(value)) return null;
  const { id, name, text, age } = value;
  if (typeof id !== 'string' || typeof name !== 'string' || typeof text !== 'string') return null;
  if (!isFiniteNumber(age)) return null;
  // The server sends no age below 0, also when its clock was set back. And
  // an age beyond OLDEST_NOTE counts as that: the note is kept.
  return { id, name, text, age: Math.min(Math.max(age, 0), OLDEST_NOTE) };
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

// JSON has no NaN, but a number such as 1e999 parses to Infinity.
function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function isErrorCode(value: unknown): value is ErrorCode {
  return value === 'room_full' || value === 'bad_message';
}

// The target of an action: a player id, or null for the whole room.
function isTarget(value: unknown): value is string | null {
  return value === null || typeof value === 'string';
}

// The server strips a name with Python's str.strip(). trim() alone would
// leave five control characters at the ends that strip() removes
// (U+001C to U+001F and U+0085), so they are named here.
const EDGE_WHITESPACE = /^[\s\x1c-\x1f\x85]+|[\s\x1c-\x1f\x85]+$/g;

// Half an emoji: a surrogate without its partner. With the u flag a whole
// emoji is one character to the pattern, so only a surrogate that stands
// alone matches.
const HALF_EMOJI = /[\ud800-\udfff]/gu;

// Returns the text with every half emoji turned into U+FFFD, the sign that a
// browser draws in its place anyway. A text that another program has cut in
// the middle of an emoji holds one, and a paste brings it into a field.
// JSON.stringify writes it as an escape such as \ud83d, and the server's
// JSON reader refuses every message that holds one: that would end the page.
export function wholeCharacters(text: string): string {
  return text.replace(HALF_EMOJI, '\ufffd');
}

// Returns the name as the server will accept it, or null when it will not.
// The length is counted in code points, like Python's len(): an emoji is one
// character, although JavaScript's .length calls it two.
export function cleanName(raw: string): string | null {
  const name = wholeCharacters(raw).replace(EDGE_WHITESPACE, '');
  const length = [...name].length;
  return length >= 1 && length <= MAX_NAME_LENGTH ? name : null;
}

// Returns the look if it is a character: a whole number from 0 to LOOKS - 1.
// Anything else is null, which means that the name decides. A page puts
// nothing else into a join: the server refuses a look that is not a whole
// number, and that would end the page.
export function cleanLook(value: unknown): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value < LOOKS ? value : null;
}

export function isRoomId(text: string): boolean {
  return ROOM_ID_PATTERN.test(text);
}

// 16 random bytes written as 32 hex characters. Not crypto.randomUUID():
// browsers leave that one out on plain-http addresses, such as a computer on
// the local network.
export function newRoomId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

// A page's token: a secret in the form of a room id, made in the same way.
// RoomClient sends it with every join.
export function newToken(): string {
  return newRoomId();
}

// The WebSocket address of a room. The path replaces whatever path the server
// address has, so a trailing slash cannot become a double slash, and a server
// reached over https is always given a secure socket.
export function roomSocketUrl(backendUrl: string, roomId: string): string {
  const url = new URL('/ws/rooms/' + roomId, backendUrl);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  return url.href;
}
