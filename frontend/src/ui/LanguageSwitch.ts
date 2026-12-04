// The button that switches the page between its two languages. It is plain
// HTML under the room (index.html has the element), and knows neither Phaser
// nor the connection: main.ts hands on what it changes.
//
// Its label is the other language's own name, in its own letters: "中文" on
// the English page and "English" on the Chinese one, so that whoever cannot
// read the page finds their language. It is no button that stays pressed, as
// "Do not disturb" is: like a link, its label names where a click leads.

import { language, onLanguageChange, words, type Language } from '../words';

// True for a click of a real mouse. A tap of a finger and a click of a pen
// are clicks too, and name their pointer. Where a browser names no pointer,
// the click counts as a mouse's. The feedback link asks the same.
export function byMouse(event: MouseEvent): boolean {
  const pointer: string | undefined = (event as PointerEvent).pointerType;
  return pointer !== 'touch' && pointer !== 'pen';
}

export class LanguageSwitch {
  // choose runs at every click, with the language that the click asks for.
  // done runs after a click that a pointer made, to give the keyboard back to
  // where it was, and is told whether that pointer was a mouse. After a tap
  // of a finger or of a pen the keyboard must not go into a text field: a
  // phone opens its on-screen keyboard for that inside a tap, over this
  // button. A click from the keyboard, or from a screen reader, counts no
  // clicks: Space or Enter on the focused button leave the focus where it
  // is, as on the button "Do not disturb" (DndSwitch).
  constructor(button: HTMLButtonElement, choose: (next: Language) => void, done: (byMouse: boolean) => void) {
    // The label, and its language for a screen reader: written now, and
    // again at every change of the language, this button's own included.
    const write = (): void => {
      button.textContent = words().otherLanguage;
      button.lang = words().otherLanguageTag;
    };
    write();
    onLanguageChange(write);

    button.addEventListener('click', (event) => {
      choose(language() === 'en' ? 'zh' : 'en');
      if (event.detail > 0) done(byMouse(event));
    });
    // A browser clicks a focused button again at every repeat of a held
    // Enter, more than 20 times a second, and the whole page would flicker
    // between its two languages. So only the press itself counts. Space
    // clicks once, when it is let go.
    button.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && event.repeat) event.preventDefault();
    });
  }
}
