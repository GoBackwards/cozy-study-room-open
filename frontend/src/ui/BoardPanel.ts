// The whiteboard's panel: the notes that friends leave for each other on the
// board beside the door. It is a card of plain HTML that lies over the room,
// out of the page's flow, so that the canvas keeps its size (src/style.css).
// It knows neither Phaser nor the connection.
//
// The room (RoomScene) decides when the board opens and shuts: R or a click
// on the board while you stand in front of it, a click on the room, walking
// away. It asks this class for five things:
//
//   isOpen       whether the board is open now
//   open()       open it; nothing happens when it is open already
//   shut()       shut it; nothing happens when it is shut already
//   holdsNotes   whether the board holds a note: the room then draws the
//                board with notes on the wall, and the blank board otherwise
//   hasFocus     whether you type a note: the room's keys are letters then
//
// The panel also shuts by itself, with its own button and with Escape: the
// room asks isOpen and holdsNotes again on every frame, and after every
// message. The room hands on the room's news too (connected() and the
// methods after it), and main.ts takes what you pin or erase to the server.
//
// index.html has one element for the panel. Everything in it is built here,
// each part with an id of its own, and every word comes from words().board:
// written when it is drawn, and again when the language changes.

import { language, onLanguageChange, words } from '../words';
import { takenByInputMethod } from './inputMethod';

// A note as the room hands it over, which is as the server sent it. age:
// whole seconds since it was written, at this moment.
export type BoardNote = { id: string; name: string; text: string; age: number };

// What the panel gets from the page (main.ts).
export type BoardSetup = {
  // The server's two limits: how many notes a board holds, and how many
  // characters a note has at most. The field counts as the status field
  // does, most emoji as two or more, so it never lets through more than the
  // server keeps.
  most: number;
  longest: number;
  // Whether this browser has shut the panel before, and what to do when it
  // shuts for the first time (main.ts remembers it): see holdsNotes.
  seen: boolean;
  firstShut: () => void;
  // Asks the server to pin a note, or to erase one. Each gives false when
  // nothing was sent. The answer comes through the room: posted(), refused(),
  // erased() or eraseRefused().
  post: (text: string) => boolean;
  erase: (id: string) => boolean;
  // Where the room is on the page now: the card lies over it.
  room: () => DOMRect;
  // Gives the keyboard back to the game, and lets Tab start at the room.
  done: () => void;
};

// The card: this wide where the room has the space, and this far from the
// room's edges. It lies at the room's right side: the board hangs on the
// left half of the top wall, so the board and whoever stands at it stay in
// sight.
const WIDTH = 380;
const MARGIN = 12;

// The second press on a note's erase button counts only when it comes at
// least this long after the first: the two clicks of a double click must not
// erase a friend's note. A button that asks stops asking after ASKS_FOR_MS.
const ERASE_GUARD_MS = 400;
const ASKS_FOR_MS = 4000;

// How long the line of news says what just happened.
const NEWS_FOR_MS = 6000;

// The pins of the notes, in the colours of the pins on the pack's whiteboard.
const PINS = ['#fc5c46', '#f2b22b', '#64b63b', '#50a7e8'];

// A note on the panel.
type Pinned = {
  id: string;
  name: string;
  // When it was written, by this page's clock (Date.now): the server's age,
  // taken from the moment the note arrived.
  writtenAt: number;
  item: HTMLLIElement;
  when: HTMLTimeElement;
  erase: HTMLButtonElement;
  // The erase button was pressed once and asks for a second press: since
  // when (performance.now), or null. askTimer ends the asking.
  askedAt: number | null;
  askTimer: number | undefined;
  // The server was asked to erase the note and has not answered yet.
  going: boolean;
};

export class BoardPanel {
  private readonly card: HTMLElement;
  private readonly setup: BoardSetup;
  private readonly title: HTMLElement;
  private readonly count: HTMLElement;
  private readonly form: HTMLFormElement;
  private readonly label: HTMLLabelElement;
  private readonly input: HTMLTextAreaElement;
  private readonly pin: HTMLButtonElement;
  private readonly newsLine: HTMLElement;
  private readonly list: HTMLElement;
  private readonly firstText: HTMLElement;
  private readonly firstBy: HTMLElement;
  private readonly readers: HTMLElement;
  private readonly closeButton: HTMLButtonElement;

  private shown = false;
  private seen: boolean;
  // The room's notes, oldest first, as the server sends them. The page shows
  // them the other way round, and its own first note after them.
  private notes: Pinned[] = [];
  // What the room said last: whether there is a connection, and whether its
  // server takes a note and an erase. A server from before the whiteboard
  // takes neither.
  private isConnected = false;
  private canPost = false;
  private canErase = false;
  // The text of the note that went to the server and has no answer yet.
  private waiting: string | null = null;
  // What just happened, for the line of news, until newsTimer takes it away.
  // It is kept as a function, never as a text: the language can change
  // while it shows.
  private news: (() => string) | null = null;
  private newsTimer: number | undefined;
  private minuteTimer: number | undefined;
  // Where the card was put last, to change the page only when the room
  // moved, and the browser's next frame on which followRoom() looks again.
  private placed = '';
  private frame: number | undefined;

  constructor(card: HTMLElement, setup: BoardSetup) {
    this.card = card;
    this.setup = setup;
    this.seen = setup.seen;

    const top = make('header', 'board-top');
    this.title = make('h2', 'board-title');
    this.count = make('p', 'board-count');
    top.append(this.title, this.count);

    this.form = make('form', 'board-form');
    this.label = make('label', 'board-label');
    this.label.htmlFor = 'board-input';
    this.input = make('textarea', 'board-input');
    this.input.rows = 2;
    this.input.maxLength = setup.longest;
    this.input.autocomplete = 'off';
    this.pin = make('button', 'board-pin');
    this.pin.type = 'submit';
    this.form.append(this.label, this.input, this.pin);

    // A status region: a screen reader says each new line by itself.
    this.newsLine = make('p', 'board-news');
    this.newsLine.setAttribute('role', 'status');

    // role="list": a list without bullets is no list to some screen readers.
    this.list = make('ul', 'board-notes');
    this.list.setAttribute('role', 'list');
    const first = make('li', 'board-first-note');
    first.className = 'board-note';
    this.firstText = make('p', 'board-first-text');
    this.firstText.className = 'board-note-text';
    this.firstBy = make('p', 'board-first-by');
    this.firstBy.className = 'board-note-by';
    first.append(this.firstText, this.firstBy);
    this.list.append(first);

    this.readers = make('p', 'board-readers');
    // The last element of the card, though it shows in its top corner: Tab
    // goes from the room into the field first.
    this.closeButton = make('button', 'board-close');
    this.closeButton.type = 'button';
    this.closeButton.textContent = '×';

    // A dialog that is not modal: the room goes on beside it. Its name is
    // its title. Its description says how many notes it holds, and what the
    // line of news says: a screen reader says a status region only when it
    // changes, so whoever opens the board without a connection would not
    // hear why nothing can be pinned.
    card.setAttribute('aria-labelledby', this.title.id);
    card.setAttribute('aria-describedby', `${this.count.id} ${this.newsLine.id}`);
    card.replaceChildren(top, this.form, this.newsLine, this.list, this.readers, this.closeButton);

    this.form.addEventListener('submit', (event) => {
      event.preventDefault();
      this.pinNote();
    });
    this.input.addEventListener('keydown', (event) => {
      // The Enter that takes a word of an input method, as for Chinese,
      // belongs to the input method, and so does any Enter while a word is
      // being built. This field's own code acts on the key, so it must ask
      // (inputMethod.ts says how such a key is known).
      if (event.key !== 'Enter' || event.isComposing || takenByInputMethod(event)) return;
      // A note is one paragraph: no Enter makes a new line. A plain Enter
      // pins the note.
      event.preventDefault();
      const plain = !event.shiftKey && !event.ctrlKey && !event.altKey && !event.metaKey;
      if (plain && !event.repeat) this.pinNote();
    });
    this.closeButton.addEventListener('click', () => this.shut());
    // Escape shuts the board wherever the focus is. The Escape that cancels
    // a composition must not.
    document.addEventListener('keydown', (event) => {
      if (!this.shown || event.key !== 'Escape' || event.isComposing || takenByInputMethod(event)) return;
      this.shut();
    });

    this.write();
    this.showState();
    onLanguageChange(() => this.write());
  }

  get isOpen(): boolean {
    return this.shown;
  }

  // Whether the board on the wall looks used. The page's own first note
  // counts until this browser has shut the panel once: a visitor who comes
  // alone sees papers on the board. After that the picture follows the
  // room's notes alone.
  get holdsNotes(): boolean {
    return this.notes.length > 0 || !this.seen;
  }

  // True while you type a note. The game then leaves the keyboard alone, as
  // for the status field: W, A, S, D, E, F, B, H and R are letters.
  get hasFocus(): boolean {
    return this.shown && document.activeElement === this.input;
  }

  open(): void {
    if (this.shown) return;
    this.shown = true;
    this.card.hidden = false;
    this.list.scrollTop = 0;
    this.followRoom();
    // When each note was written is said anew now, and once a minute while
    // the board is open, by a timer of the browser: Phaser's stop in a
    // hidden tab.
    this.showTimes();
    this.minuteTimer = window.setInterval(() => this.showTimes(), 60_000);
    // The focus goes to the card itself, not into the field: a screen reader
    // says the dialog's name and how many notes it holds, and W A S D still
    // walk.
    this.card.focus({ preventScroll: true });
  }

  shut(): void {
    if (!this.shown) return;
    this.shown = false;
    window.clearInterval(this.minuteTimer);
    if (this.frame !== undefined) cancelAnimationFrame(this.frame);
    for (const note of this.notes) this.stopAsking(note);
    // The focus must not stay on something that no longer shows. A focus
    // elsewhere on the page, as in the status field, is left alone.
    const active = document.activeElement;
    const hadFocus = active === null || active === document.body || this.card.contains(active);
    this.card.hidden = true;
    if (!this.seen) {
      this.seen = true;
      this.setup.firstShut();
    }
    if (hadFocus) this.setup.done();
  }

  // --- The room's news --------------------------------------------------------

  // A welcome: the board as the server has it now, oldest note first, and
  // whether this server takes a note and an erase. Every welcome is a fresh
  // start: the panel throws its copy away. A note that waited for its
  // answer is forgotten with its connection, and stays in the field.
  connected(notes: BoardNote[], canPost: boolean, canErase: boolean): void {
    this.isConnected = true;
    this.canPost = canPost;
    this.canErase = canErase;
    this.waiting = null;
    const hadFocus = this.list.contains(document.activeElement);
    for (const note of this.notes) {
      window.clearTimeout(note.askTimer);
      note.item.remove();
    }
    this.notes = [];
    for (const note of notes) this.hang(note);
    if (hadFocus) this.keepFocus();
    this.news = null;
    this.showCount();
    this.showState();
  }

  // The connection is away. The notes stay to be read; nothing can be
  // pinned or erased, and the line says so. What waited for an answer is
  // forgotten with the connection: the next welcome brings the board anew.
  disconnected(): void {
    this.isConnected = false;
    this.canPost = false;
    this.canErase = false;
    this.waiting = null;
    for (const note of this.notes) {
      note.going = false;
      this.stopAsking(note);
    }
    this.news = null;
    this.showState();
  }

  // A note has gone on the board: someone's, or your own, which is the
  // answer to your post. Only then the field is emptied, and only if it
  // still holds what was sent.
  posted(note: BoardNote, byYou: boolean): void {
    this.hang(note);
    if (byYou) {
      if (this.waiting !== null && this.input.value === this.waiting) this.input.value = '';
      this.waiting = null;
      this.say(() => words().board.posted);
    } else {
      const name = note.name;
      this.say(() => words().board.postedBy(name));
    }
    this.showCount();
    this.showState();
  }

  // Your note did not go on the board. Its text is still in the field. A
  // reason that this page does not know is a refusal all the same.
  refused(reason: string): void {
    this.waiting = null;
    this.say(() => {
      const says = words().board.refused;
      if (reason === 'empty') return says.empty;
      if (reason === 'full') return says.full;
      return reason === 'unsaved' ? says.unsaved : says.other;
    });
    this.showState();
  }

  // A note was erased, by you or by someone else. byName: the name of who
  // did it, or null when the room does not know them.
  erased(id: string, byYou: boolean, byName: string | null): void {
    this.take(id);
    if (byYou) this.say(() => words().board.erased);
    else if (byName !== null) this.say(() => words().board.erasedBy(byName));
    else this.say(() => words().board.erasedBySomeone);
    this.showCount();
  }

  // The server did not erase the note. After "gone" someone else was
  // faster, and the note goes from this page's list too.
  eraseRefused(id: string, reason: string): void {
    if (reason === 'gone') {
      this.take(id);
      this.showCount();
    } else {
      const note = this.notes.find((pinned) => pinned.id === id);
      if (note) {
        note.going = false;
        this.showErase(note);
      }
    }
    this.say(() => {
      const says = words().board.eraseRefused;
      if (reason === 'gone') return says.gone;
      return reason === 'unsaved' ? says.unsaved : says.other;
    });
  }

  // --- Pinning and erasing ----------------------------------------------------

  // Enter in the field, or the button. What cannot go is said at once, and
  // nothing is sent; otherwise the note appears when the server's answer
  // comes, like your own status text.
  private pinNote(): void {
    if (!this.canPost || this.waiting !== null) return;
    const text = this.input.value;
    if (text.trim() === '') {
      this.say(() => words().board.refused.empty);
      return;
    }
    if (this.notes.length >= this.setup.most) {
      this.say(() => words().board.refused.full);
      return;
    }
    if (!this.setup.post(text)) return;
    this.waiting = text;
    // The keyboard goes back to the game, as after Enter in the status
    // field. The focus stays in the card, for a screen reader.
    this.card.focus({ preventScroll: true });
    this.showState();
  }

  // A press on a note's erase button. The first press makes it ask, and
  // only a second one, ERASE_GUARD_MS later or more, erases: anyone may
  // erase any note, so a slip must not do it.
  private pressedErase(note: Pinned): void {
    if (!this.canErase || note.going) return;
    const now = performance.now();
    if (note.askedAt === null) {
      // One button asks at a time.
      for (const other of this.notes) this.stopAsking(other);
      note.askedAt = now;
      note.askTimer = window.setTimeout(() => this.stopAsking(note), ASKS_FOR_MS);
      this.showErase(note);
      return;
    }
    if (now - note.askedAt < ERASE_GUARD_MS) return;
    this.stopAsking(note);
    if (!this.setup.erase(note.id)) return;
    note.going = true;
    this.showErase(note);
  }

  private stopAsking(note: Pinned): void {
    if (note.askedAt === null) return;
    note.askedAt = null;
    window.clearTimeout(note.askTimer);
    note.askTimer = undefined;
    this.showErase(note);
  }

  // --- The notes on the page ----------------------------------------------------

  // Hangs a note on top of the list: the newest note comes first, and the
  // page's own first note stays last. textContent, never innerHTML: a note
  // and a name are whatever their writer typed.
  private hang(note: BoardNote): void {
    this.take(note.id);
    const writtenAt = aMoment(Date.now() - note.age * 1000);

    const item = make('li', `board-note-${note.id}`);
    item.className = 'board-note';
    item.style.setProperty('--pin', pinOf(note.id));
    const text = make('p', `board-text-${note.id}`);
    text.className = 'board-note-text';
    // A note in a script that runs right to left starts at the right.
    text.dir = 'auto';
    text.textContent = note.text;
    const by = make('p', `board-by-${note.id}`);
    by.className = 'board-note-by';
    const who = document.createElement('span');
    // <bdi>: the name keeps its direction to itself. A mark in it that
    // turns letters right to left must not turn the time beside it.
    const name = make('bdi', `board-name-${note.id}`);
    name.className = 'board-note-name';
    name.textContent = note.name;
    const when = make('time', `board-when-${note.id}`);
    when.dateTime = new Date(writtenAt).toISOString();
    who.append(name, ' · ', when);
    const erase = make('button', `board-erase-${note.id}`);
    erase.type = 'button';
    erase.className = 'board-note-erase';
    // Its name says whose note it erases (showErase), and two notes of one
    // writer have two buttons of one name: the note's own text tells them
    // apart.
    erase.setAttribute('aria-describedby', text.id);
    by.append(who, erase);
    item.append(text, by);

    const pinned: Pinned = {
      id: note.id,
      name: note.name,
      writtenAt,
      item,
      when,
      erase,
      askedAt: null,
      askTimer: undefined,
      going: false,
    };
    erase.addEventListener('click', () => this.pressedErase(pinned));
    // A browser clicks a focused button again at every repeat of a held
    // Enter, more than 20 times a second: only the press itself counts, as
    // on the button "Do not disturb". Space clicks once, when it is let go.
    erase.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && event.repeat) event.preventDefault();
    });
    this.notes.push(pinned);
    this.list.prepend(item);
    this.showWhen(pinned, Date.now());
    this.showErase(pinned);
  }

  // Takes a note off the list, if it is there.
  private take(id: string): void {
    const at = this.notes.findIndex((note) => note.id === id);
    if (at < 0) return;
    const [note] = this.notes.splice(at, 1);
    window.clearTimeout(note.askTimer);
    const hadFocus = note.item.contains(document.activeElement);
    note.item.remove();
    if (hadFocus) this.keepFocus();
  }

  // The element that had the focus is gone, or is switched off: the focus
  // stays in the card, where Tab goes on among the notes.
  private keepFocus(): void {
    if (this.shown) this.card.focus({ preventScroll: true });
  }

  // --- Drawing ------------------------------------------------------------------

  // Writes every word of the panel in the language that shows now.
  private write(): void {
    const says = words().board;
    this.title.textContent = says.title;
    this.label.textContent = says.label;
    this.pin.textContent = says.pin;
    this.closeButton.setAttribute('aria-label', says.close);
    this.closeButton.title = says.close;
    this.readers.textContent = says.readers;
    this.firstText.textContent = says.firstNote;
    this.firstBy.textContent = says.firstNoteBy;
    this.showCount();
    this.showNews();
    this.showTimes();
    for (const note of this.notes) this.showErase(note);
  }

  private showCount(): void {
    this.count.textContent = words().board.count(this.notes.length, this.setup.most);
  }

  // What can be done now. The field shows unless the server is one from
  // before the whiteboard, which keeps no notes: the line on who can read
  // them goes with the field then. The Pin button is off without a
  // connection and while a note waits for its answer, and the erase buttons
  // without a connection. The field itself stays on: a note that you began
  // is kept.
  private showState(): void {
    const noField = this.isConnected && !this.canPost;
    if (noField && this.form.contains(document.activeElement)) this.keepFocus();
    this.form.hidden = noField;
    this.readers.hidden = noField;
    switchOff(this.pin, !this.canPost || this.waiting !== null);
    for (const note of this.notes) this.showErase(note);
    this.showNews();
  }

  // A note's erase button: its two states, in words and for a screen
  // reader, which reads the button without the note around it: its name,
  // and the note's text as its description (hang).
  private showErase(note: Pinned): void {
    const says = words().board;
    const asks = note.askedAt !== null;
    note.erase.textContent = asks ? says.eraseAgain : says.erase;
    note.erase.setAttribute('aria-label', asks ? says.eraseAgainOf(note.name) : says.eraseOf(note.name));
    note.erase.classList.toggle('asks', asks);
    note.erase.hidden = this.isConnected && !this.canErase;
    switchOff(note.erase, !this.canErase || note.going);
  }

  private showTimes(): void {
    const now = Date.now();
    for (const note of this.notes) this.showWhen(note, now);
  }

  private showWhen(note: Pinned, now: number): void {
    note.when.textContent = whenWritten(note.writtenAt, now);
    note.when.title = new Intl.DateTimeFormat(language(), { dateStyle: 'medium', timeStyle: 'short' }).format(note.writtenAt);
  }

  // The line of news: what just happened, for a few seconds, and otherwise
  // what is so for as long as it lasts, or nothing.
  private showNews(): void {
    this.newsLine.textContent = this.news ? this.news() : this.standing();
  }

  private standing(): string {
    if (!this.isConnected) return words().board.offline;
    return this.canPost ? '' : words().board.olderServer;
  }

  private say(news: () => string): void {
    this.news = news;
    window.clearTimeout(this.newsTimer);
    this.newsTimer = window.setTimeout(() => {
      this.news = null;
      this.showNews();
    }, NEWS_FOR_MS);
    this.showNews();
  }

  // Puts the card over the room's right part, and keeps it there on every
  // frame of the browser while the board is open: the canvas moves and
  // changes its size with the window, and Phaser looks at the window only
  // twice a second. The card is never taller than the room; its notes scroll
  // inside it.
  private followRoom(): void {
    const room = this.setup.room();
    const width = Math.round(Math.max(Math.min(WIDTH, room.width - 2 * MARGIN), 0));
    const left = Math.round(room.right - MARGIN - width);
    const top = Math.round(room.top + MARGIN);
    const height = Math.round(Math.max(room.height - 2 * MARGIN, 0));
    const place = `${left} ${top} ${width} ${height}`;
    if (place !== this.placed) {
      this.placed = place;
      this.card.style.left = `${left}px`;
      this.card.style.top = `${top}px`;
      this.card.style.width = `${width}px`;
      this.card.style.maxHeight = `${height}px`;
    }
    this.frame = requestAnimationFrame(() => this.followRoom());
  }
}

// Makes an element with an id of its own.
function make<Tag extends keyof HTMLElementTagNameMap>(tag: Tag, id: string): HTMLElementTagNameMap[Tag] {
  const element = document.createElement(tag);
  element.id = id;
  return element;
}

// Switches a button off or on with aria-disabled, not with the attribute
// disabled: the button keeps the focus if it has it, and a screen reader
// still finds it and says that it is off. Whoever handles its click looks
// again whether the click may count.
function switchOff(button: HTMLButtonElement, off: boolean): void {
  button.setAttribute('aria-disabled', off ? 'true' : 'false');
}

// The colour of a note's pin. It follows from the note's id, so every
// screen shows the same one.
function pinOf(id: string): string {
  let sum = 0;
  for (const character of id) sum += character.codePointAt(0) ?? 0;
  return PINS[sum % PINS.length];
}

// A Date holds the moments up to 8.64e15 milliseconds before and after 1970
// and no others, and toISOString and Intl throw for a number that is none of
// them. Whatever a note's age is, when it was written is a moment that can
// be written: the nearest that there is, or now for no number at all. The
// reader lets through no age beyond a hundred years (OLDEST_NOTE in
// net/protocol.ts); this is for whoever hands the panel a note past it.
const LAST_MOMENT = 8.64e15;
function aMoment(time: number): number {
  if (Number.isNaN(time)) return Date.now();
  return Math.min(Math.max(time, -LAST_MOMENT), LAST_MOMENT);
}

// Says when a note was written, in the page's language and with the
// browser's own formatters: "just now" in the first minute, then "5 minutes
// ago" and "3 hours ago", and from a day on the date, with its year when
// that is not this year. A date never goes stale; the rest is written again
// once a minute.
function whenWritten(writtenAt: number, now: number): string {
  const minutes = Math.floor((now - writtenAt) / 60_000);
  if (minutes < 1) return words().board.justNow;
  const ago = new Intl.RelativeTimeFormat(language(), { numeric: 'always' });
  if (minutes < 60) return ago.format(-minutes, 'minute');
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return ago.format(-hours, 'hour');
  const thisYear = new Date(writtenAt).getFullYear() === new Date(now).getFullYear();
  return new Intl.DateTimeFormat(language(), {
    month: 'short',
    day: 'numeric',
    ...(thisYear ? {} : { year: 'numeric' }),
  }).format(writtenAt);
}
