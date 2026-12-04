// The fixed texts of the page: the ones that stand in an element from the
// first moment and never change but with the language. index.html holds the
// elements and none of the words; this file writes the words in, once before
// anything shows and again at every change of the language. It knows neither
// Phaser nor the connection.
//
// Not here: a text that a class of this folder owns (the invite button, the
// list of people, the language switch: each writes its own), the tab's title
// and <html lang> (main.ts), and everything in the room (the scene).

import { onLanguageChange, words, type Words } from '../words';

// Where a text goes: into the element, or into one of its attributes.
type Place = 'text' | 'placeholder' | 'aria-label';

// One line for each text: the element's id, the place in it, and the text.
// Every element is found by an id of its own, never by a tag or a class
// inside a container: a form or a footer can get more labels and buttons.
const LINES: [id: string, place: Place, text: (words: Words) => string][] = [
  ['people', 'aria-label', (w) => w.peopleLabel],
  ['status-input', 'placeholder', (w) => w.statusQuestion],
  ['status-input', 'aria-label', (w) => w.statusQuestion],
  ['dnd-button', 'text', (w) => w.dnd],
  // PHONE NOTICE (PhoneNotice.ts): short above the name form, long above
  // the room.
  ['phone-notice-short', 'text', (w) => w.phoneNoticeShort],
  ['phone-notice-room', 'text', (w) => w.phoneNotice],
  ['name-question', 'text', (w) => w.nameQuestion],
  ['name-new-room', 'text', (w) => w.nameNewRoom],
  ['name-enter', 'text', (w) => w.enterRoom],
  ['notice-no-server', 'text', (w) => w.noServer],
  ['broken-link-before', 'text', (w) => w.brokenLinkBefore],
  ['broken-link-new', 'text', (w) => w.brokenLinkNew],
  ['broken-link-after', 'text', (w) => w.brokenLinkAfter],
  ['help', 'text', (w) => w.help],
  ['change-name', 'text', (w) => w.changeName],
  ['credit-by', 'text', (w) => w.creditBy],
];

export class PageWords {
  constructor() {
    write();
    onLanguageChange(write);
  }
}

// textContent, never innerHTML: words are text, in every language.
function write(): void {
  for (const [id, place, text] of LINES) {
    const element = document.getElementById(id)!;
    if (place === 'text') element.textContent = text(words());
    else element.setAttribute(place, text(words()));
  }
}
