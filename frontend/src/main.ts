import Phaser from 'phaser';
import './style.css';
import { CHARACTER_SHEET, lookFor, portraitOf } from './entities/character';
import { LOOKS, MAX_NOTE_LENGTH, MAX_NOTES, cleanLook, cleanName, isRoomId, newRoomId, roomSocketUrl } from './net/protocol';
import { RoomClient } from './net/RoomClient';
import { RoomScene } from './scenes/RoomScene';
import { BoardPanel } from './ui/BoardPanel';
import { DndSwitch } from './ui/DndSwitch';
import { FeedbackLink } from './ui/FeedbackLink';
import { leaveEnterToInputMethod } from './ui/inputMethod';
import { InviteButton } from './ui/InviteButton';
import { LanguageSwitch } from './ui/LanguageSwitch';
import { LookPicker } from './ui/LookPicker';
import { PageWords } from './ui/PageWords';
import { PeopleList } from './ui/PeopleList';
import { hidePhoneNoticeAtAKey } from './ui/PhoneNotice';
import { StatusField } from './ui/StatusField';
import { isLanguage, languageFor, onLanguageChange, setLanguage, words, type Language } from './words';

// Where the backend listens when it runs on this computer.
const LOCAL_BACKEND_URL = 'http://127.0.0.1:8000';
// The same key in two places: in sessionStorage this tab's name, in
// localStorage the name that was entered last in this browser.
const NAME_STORAGE_KEY = 'cozy-study-room.name';
// In sessionStorage: whether this tab has "do not disturb" on. A reload keeps
// it, like the tab's name.
const DND_STORAGE_KEY = 'cozy-study-room.dnd';
// The same key in two places, and the same form in both: a chosen character
// together with the name it was chosen for. In sessionStorage: the choice of
// this tab's person. In localStorage: the choice that was made last in this
// browser. Neither holds anything for a person who did not choose.
const LOOK_STORAGE_KEY = 'cozy-study-room.look';
// In sessionStorage and in localStorage: the language that the person chose,
// "en" or "zh". Nothing is stored for a language that the browser's own
// languages gave.
const LANGUAGE_STORAGE_KEY = 'cozy-study-room.lang';

// index.html holds every element of the page. This file only shows, hides
// and reads them.
function show(selector: string): void {
  document.querySelector<HTMLElement>(selector)!.hidden = false;
}

// The server address is fixed when the page is built. Only "npm run dev"
// falls back to a server on this computer.
function findBackendUrl(): string | null {
  const address = import.meta.env.VITE_BACKEND_URL || (import.meta.env.DEV ? LOCAL_BACKEND_URL : '');
  try {
    // An address without "https://" in front is the usual slip. The browser
    // cannot connect to one, so it counts as no address at all.
    return /^https?:$/.test(new URL(address).protocol) ? address : null;
  } catch {
    return null;
  }
}

// Where the feedback link's mail goes. The address is fixed when the page
// is built (VITE_FEEDBACK_EMAIL) and stands nowhere in the source: whoever
// hosts the room names their own, or none, and the link then does not show.
// Only a plain address counts: no space, and none of the characters that
// would end the address inside a mailto link.
function findFeedbackAddress(): string | null {
  const address = (import.meta.env.VITE_FEEDBACK_EMAIL ?? '').trim();
  return /^[^\s@?&#%<>"']+@[^\s@?&#%<>"']+\.[^\s@?&#%<>"']+$/.test(address) ? address : null;
}

// The room is named in the link: ?room=<id>. A link without a room starts a
// new one (isNew) and puts it into the address bar. The history entry
// remembers that the room is new, so that a reload of the name form still
// says so; start() forgets it once a name is entered. Returns null for a link
// whose room id is damaged.
type Room = { id: string; isNew: boolean };

function findRoom(): Room | null {
  const url = new URL(location.href);
  const fromLink = url.searchParams.get('room');
  if (fromLink !== null) {
    return isRoomId(fromLink) ? { id: fromLink, isNew: history.state?.newRoom === true } : null;
  }

  const id = newRoomId();
  url.searchParams.set('room', id);
  history.replaceState({ newRoom: true }, '', url);
  return { id, isNew: true };
}

// The link that brings friends into this room: this page's address with the
// room and nothing else in its query.
function inviteLink(roomId: string): string {
  return new URL(`?room=${roomId}`, location.href).href;
}

// A name lives in two places. sessionStorage belongs to one tab and outlives
// its reloads: a reload goes back into the room without asking (see
// isSameTabAgain). Every other page asks, so that a second tab can be a second
// person; the form offers the tab's own name, or else the one in
// localStorage, entered last in this browser. Storage can be switched off,
// and then every access throws: the page still works, it just asks every
// time, and offers nothing.
function readName(storage: () => Storage): string | null {
  try {
    const stored = storage().getItem(NAME_STORAGE_KEY);
    return stored === null ? null : cleanName(stored);
  } catch {
    return null;
  }
}

function storeName(name: string): void {
  for (const storage of [() => sessionStorage, () => localStorage]) {
    try {
      storage().setItem(NAME_STORAGE_KEY, name);
    } catch {
      // Not remembered there, then.
    }
  }
}

// A chosen character is remembered in two places as well, and only a choice
// is: a person who did not choose has nothing there, and the name decides
// again at the next visit. Reading is strict. The server refuses a look that
// is not a whole number, which ends the page, and a stored one would end it
// again after every reload: so anything but a character counts as nothing
// chosen. Storage that is switched off counts the same way.

// A choice as it is remembered: the character, and the name that the person
// entered with it.
type Choice = { name: string; look: number };

// The choice that one of the two places holds: this tab's own in
// sessionStorage, the one made last in this browser in localStorage.
function readChoice(storage: () => Storage): Choice | null {
  try {
    const stored: unknown = JSON.parse(storage().getItem(LOOK_STORAGE_KEY) ?? 'null');
    if (typeof stored !== 'object' || stored === null) return null;
    const { name, look } = stored as { name?: unknown; look?: unknown };
    const character = cleanLook(look);
    return typeof name === 'string' && character !== null ? { name, look: character } : null;
  } catch {
    return null;
  }
}

// Remembers the character that was chosen, with the name: as this tab's
// choice and as the last choice of this browser. Without a choice the tab
// keeps none, so that its reload lets the name decide again, and the
// browser's last choice stays as it is.
function storeLook(look: number | null, name: string): void {
  try {
    if (look === null) sessionStorage.removeItem(LOOK_STORAGE_KEY);
    else sessionStorage.setItem(LOOK_STORAGE_KEY, JSON.stringify({ name, look }));
  } catch {
    // Not remembered there, then.
  }
  if (look === null) return;
  try {
    localStorage.setItem(LOOK_STORAGE_KEY, JSON.stringify({ name, look }));
  } catch {
    // Not remembered there, then.
  }
}

// True when this page is the same tab coming back: a reload, or a tab that
// the browser had thrown away to save memory and now loads again. Only then
// does the tab's name in sessionStorage count. The browser also copies
// sessionStorage into a duplicated tab and into a tab that the page opens
// itself: those are new tabs, and so is a tab that opens another address,
// such as the site's plain address, which starts a new room.
function isSameTabAgain(): boolean {
  if ((document as Document & { wasDiscarded?: boolean }).wasDiscarded === true) return true;
  const navigation = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined;
  return navigation?.type === 'reload';
}

// The language that the person chose: this tab's choice first, and else the
// one made last in this browser, so that two windows side by side can show
// the two languages. Null when nobody chose, or when storage is switched off:
// the browser's languages decide then.
function readLanguage(): Language | null {
  for (const storage of [() => sessionStorage, () => localStorage]) {
    try {
      const stored = storage().getItem(LANGUAGE_STORAGE_KEY);
      if (isLanguage(stored)) return stored;
    } catch {
      // Nothing is remembered there, then.
    }
  }
  return null;
}

// Keeps the language that the person chose with the switch: for this tab,
// and for the browser, as a name is kept (storeName).
function storeLanguage(chosen: Language): void {
  for (const storage of [() => sessionStorage, () => localStorage]) {
    try {
      storage().setItem(LANGUAGE_STORAGE_KEY, chosen);
    } catch {
      // Not remembered there, then.
    }
  }
}

// What the whole document says about its language: <html lang>, by which a
// screen reader picks its voice and a browser its font, and the tab's title.
function showLanguage(): void {
  document.documentElement.lang = words().htmlLang;
  document.title = words().title;
}

// Whether this tab had "do not disturb" on before its reload. Storage can be
// switched off: then it starts off.
function readDnd(): boolean {
  try {
    return sessionStorage.getItem(DND_STORAGE_KEY) === 'on';
  } catch {
    return false;
  }
}

function storeDnd(on: boolean): void {
  try {
    sessionStorage.setItem(DND_STORAGE_KEY, on ? 'on' : 'off');
  } catch {
    // Not remembered, then: after a reload it starts off.
  }
}

// "Change name" forgets only this tab's name. The form offers the last one,
// ready to be typed over. The tab's character is not forgotten: the form
// marks it, ready to be changed.
function forgetTabName(): void {
  try {
    sessionStorage.removeItem(NAME_STORAGE_KEY);
  } catch {
    // There was nothing to forget.
  }
}

// In localStorage: whether this browser has shut the whiteboard's panel
// once. Until then the board on the wall looks used, in every room: the
// page's own first note counts as a note (BoardPanel.holdsNotes). With
// storage switched off, every visit is a first visit.
const BOARD_SEEN_STORAGE_KEY = 'cozy-study-room.board-seen';

function readBoardSeen(): boolean {
  try {
    return localStorage.getItem(BOARD_SEEN_STORAGE_KEY) === 'yes';
  } catch {
    return false;
  }
}

function storeBoardSeen(): void {
  try {
    localStorage.setItem(BOARD_SEEN_STORAGE_KEY, 'yes');
  } catch {
    // Not remembered, then: the next page starts with the first note again.
  }
}

// Tab goes on from the place where the focus was last. This makes that place
// the room, which stands in front of the status field. Otherwise the first
// Tab after the name form would land on the button "Change name", and the
// first Tab after Enter in the field on "Copy invite link"; the next Enter or
// Space would press that button.
function startTabAtTheRoom(): void {
  const room = document.querySelector<HTMLElement>('#game')!;
  room.focus({ preventScroll: true });
  room.blur();
}

// After a click on the language switch, or on the feedback link, the
// keyboard goes back where it was:
// to the room, as after the other buttons, or into the name field while the
// form asks for a name. Into the field only after a click of a mouse: a tap
// of a finger would open a phone's on-screen keyboard there, over the switch.
function backFromLanguageSwitch(byMouse: boolean): void {
  if (document.querySelector<HTMLFormElement>('#name-form')!.hidden) startTabAtTheRoom();
  else if (byMouse) document.querySelector<HTMLInputElement>('#name-input')!.focus();
}

// Who the person at this page is: the name, and the character that the
// person chose, or null when the name decides.
type Who = { name: string; look: number | null };

// Shows the name form and waits until a usable name is submitted. The form
// offers the name entered last, selected, so that Enter takes it and typing
// replaces it. In a room that this page has just started, it says so: whoever
// meant to join friends opened the wrong link.
// Under the name stand the characters to choose from. Marked is the one that
// counts as chosen already (chosen: this tab's own choice, when the same tab
// comes back), or a choice that was made for exactly the typed name, or else
// the one that the typed name gives: whoever does not choose gets that one,
// as before there was a choice, and the look is null. A choice for the typed
// name is the tab's own (tabChoice) before the one made last in this
// browser. No choice is offered to another name: someone who tries the room
// alone opens a second window under another name, and the two must not come
// out as the same character.
function askForName(
  lastName: string | null,
  chosen: number | null,
  tabChoice: Choice | null,
  isNewRoom: boolean,
): Promise<Who> {
  const form = document.querySelector<HTMLFormElement>('#name-form')!;
  const input = document.querySelector<HTMLInputElement>('#name-input')!;
  document.querySelector<HTMLElement>('#name-new-room')!.hidden = !isNewRoom;
  if (lastName !== null) input.value = lastName;
  const lastChoice = readChoice(() => localStorage);
  const picker = new LookPicker(
    document.querySelector<HTMLElement>('#look-legend')!,
    document.querySelector<HTMLElement>('#look-list')!,
    input,
    {
      count: LOOKS,
      sheet: CHARACTER_SHEET,
      portrait: portraitOf,
      byName: (typed) => {
        const name = cleanName(typed);
        return name === null ? null : lookFor(name);
      },
      chosen,
      remembered: (typed) => {
        const name = cleanName(typed);
        for (const choice of [tabChoice, lastChoice]) {
          if (choice !== null && choice.name === name) return choice.look;
        }
        return null;
      },
    },
  );
  form.hidden = false;
  // The autofocus attribute only works on an element that is visible while
  // the page loads, and this form was hidden then.
  input.focus();
  input.select();
  // The Enter that takes a word of an input method, as Chinese is typed, does
  // not enter the room: the name is only half written then.
  leaveEnterToInputMethod(input);

  return new Promise((resolve) => {
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      const name = cleanName(input.value);
      if (name === null) return;

      const look = picker.picked;
      storeName(name);
      storeLook(look, name);
      form.hidden = true;
      startTabAtTheRoom();
      resolve({ name, look });
    });
  });
}

// The footer's part for the room: the help sentence and "Change name". The
// footer itself shows from the first moment, with the credit and the
// language switch (start).
function showFooter(): void {
  document.querySelector<HTMLButtonElement>('#change-name')!.addEventListener('click', () => {
    forgetTabName();
    location.reload();
  });
  show('#help');
  show('#change-name');
}

// Everything the room needs is settled before the game exists: a server, a
// room and a name.
async function start(): Promise<void> {
  // The language comes first: a notice and the name form already speak it.
  // The person's own choice wins; without one, the first of the browser's
  // languages that is Chinese or English decides.
  setLanguage(readLanguage() ?? languageFor(navigator.languages));
  showLanguage();
  onLanguageChange(showLanguage);
  // index.html holds no words: they are written in now, before anything
  // shows, and again at every change of the language.
  new PageWords();
  // PHONE NOTICE: on a phone a band at the top of the page says that the
  // room needs a keyboard (style.css decides on which device). A key of the room takes the
  // notice away: that device has a keyboard after all.
  hidePhoneNoticeAtAKey();
  // The footer shows from here on, also under a notice and under the name
  // form: the credit, and the switch to the other language. A click on the
  // switch changes every word of the page at once, without a reload, and
  // the choice is kept.
  new LanguageSwitch(
    document.querySelector<HTMLButtonElement>('#language-button')!,
    (next) => {
      setLanguage(next);
      storeLanguage(next);
    },
    backFromLanguageSwitch,
  );
  // The feedback link shows from here on as well, on a site that names an
  // address for it.
  new FeedbackLink(
    document.querySelector<HTMLAnchorElement>('#feedback')!,
    findFeedbackAddress(),
    backFromLanguageSwitch,
  );
  show('#footer');

  const backendUrl = findBackendUrl();
  if (backendUrl === null) {
    show('#notice-no-server');
    return;
  }

  const room = findRoom();
  if (room === null) {
    show('#notice-broken-link');
    return;
  }

  // "Do not disturb" stays on through a reload of this tab, and starts off
  // anywhere else, like the name that the tab keeps. What it starts with is
  // stored at once, before the name form: a tab that got another tab's
  // storage, by the browser's Duplicate or because a page opened it, must not
  // find that tab's value at its own first reload, also not at a reload while
  // it asks for a name.
  const dnd = isSameTabAgain() && readDnd();
  storeDnd(dnd);

  const tabName = readName(() => sessionStorage);
  // The tab's own choice. In the same tab coming back it counts as it is:
  // a reload goes back in with its character, and after "Change name" the
  // form marks that character whatever name is typed. Every other page that
  // asks for a name offers it only to the name it was made for: a new
  // address in this tab, a tab that the browser brought back, and a tab that
  // got another tab's storage, which is another person under another name.
  const sameTab = isSameTabAgain();
  const tabChoice = readChoice(() => sessionStorage);
  const { name, look }: Who =
    sameTab && tabName !== null
      ? { name: tabName, look: tabChoice?.look ?? null }
      : await askForName(
          tabName ?? readName(() => localStorage),
          sameTab ? (tabChoice?.look ?? null) : null,
          tabChoice,
          room.isNew,
        );
  // Someone is in the room now: a reload must not call it new any more.
  if (room.isNew) history.replaceState(null, '', location.href);

  // Footer and list are shown before the game is made, and the list gets
  // your own line: Phaser measures the space that is left for the canvas at
  // that moment, and looks again only twice a second.
  showFooter();
  // PHONE NOTICE: the longer band takes the short one's place, which stood
  // above the name form. Only a phone lays either out.
  document.querySelector<HTMLElement>('#phone-notice-short')!.hidden = true;
  show('#phone-notice-room');
  const people = new PeopleList(document.querySelector<HTMLElement>('#people-list')!);
  people.show([{ name, you: true, doing: '', status: '', dnd }]);
  show('#people');

  const client = new RoomClient({ url: roomSocketUrl(backendUrl, room.id), name, dnd, look });
  // The switch shows once a server that takes it says welcome. A click with
  // the mouse gives the keyboard back to the game, as after the invite
  // button; from the keyboard the focus stays on the switch (DndSwitch).
  const dndSwitch = new DndSwitch(
    document.querySelector<HTMLButtonElement>('#dnd-button')!,
    dnd,
    (on) => {
      client.setDnd(on);
      storeDnd(on);
    },
    startTabAtTheRoom,
  );
  client.subscribe((event) => {
    if (event.type === 'welcome') dndSwitch.offer(client.accepts('set_dnd'));
  });
  // After a click the keyboard goes back to the game, as after Enter in the
  // status field: Tab starts at the room again.
  new InviteButton(
    document.querySelector<HTMLButtonElement>('#invite-button')!,
    () => inviteLink(room.id),
    startTabAtTheRoom,
  );
  const statusField = new StatusField(
    document.querySelector<HTMLFormElement>('#status-form')!,
    document.querySelector<HTMLInputElement>('#status-input')!,
    (text) => client.setStatus(text),
  );
  // After Enter in the field, Tab leads back into the field. The field's own
  // listener was added first, so it has let go of the focus by now.
  document.querySelector('#status-form')!.addEventListener('submit', startTabAtTheRoom);
  // A click on the room gives the keyboard to the game. It ends the typing,
  // like Enter, and it takes the focus from a button that Tab has reached:
  // Enter and Space would press that button. Phaser cancels what the browser
  // would do with the click, and that includes taking the focus away.
  document.querySelector('#game')!.addEventListener('pointerdown', () => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  });
  // The whiteboard's panel lies over the room. The room opens and shuts it
  // and hands it the room's notes (RoomScene.pressedR and tellBoard); a
  // note that you pin or erase goes to the server from here. Once it has
  // shut, the keyboard is with the game again, and Tab starts at the room.
  // It asks where the canvas is only while it is open, and by then the game
  // below exists.
  const board = new BoardPanel(document.querySelector<HTMLElement>('#board')!, {
    most: MAX_NOTES,
    longest: MAX_NOTE_LENGTH,
    seen: readBoardSeen(),
    firstShut: storeBoardSeen,
    post: (text) => client.postNote(text),
    erase: (id) => client.eraseNote(id),
    room: (): DOMRect => game.canvas.getBoundingClientRect(),
    done: startTabAtTheRoom,
  });

  const game = new Phaser.Game({
    type: Phaser.AUTO,
    width: 960,
    height: 640,
    parent: 'game',
    pixelArt: true,
    physics: { default: 'arcade', arcade: { gravity: { x: 0, y: 0 } } },
    // An instance and not the class, because the scene needs the client.
    scene: [new RoomScene(client, name, dnd, look, people, statusField, board)],
    // Shrinks the canvas to fit a small window, and never blows it up beyond
    // its own size.
    scale: {
      mode: Phaser.Scale.FIT,
      autoCenter: Phaser.Scale.CENTER_BOTH,
      max: { width: 960, height: 640 },
    },
  });

  // pixelArt also makes the browser scale the finished picture without
  // smoothing. That keeps it sharp where the canvas is enlarged (a
  // high-density screen). Where the canvas is shrunk, whole rows and columns
  // of pixels would drop out and the names could not be read, so there the
  // browser smooths again.
  game.scale.on(Phaser.Scale.Events.RESIZE, () => {
    const shrunk = game.scale.displaySize.width * window.devicePixelRatio < game.scale.width;
    game.canvas.style.imageRendering = shrunk ? 'auto' : 'pixelated';
  });
}

void start();
