// The button that copies this room's link. Friends who open that link land in
// this room; the site's plain address would start a new one for them. It is
// plain HTML beside the game's canvas (index.html has the element), and knows
// neither Phaser nor the connection.

import { onLanguageChange, words } from '../words';

// How long the button says that the link was copied.
const COPIED_FOR_MS = 2500;

export class InviteButton {
  // link gives the room's link at the moment of the click. done runs after
  // every click, when the link is copied or shown.
  constructor(button: HTMLButtonElement, link: () => string, done: () => void) {
    // True while the button says that the link was copied.
    let copied = false;
    let timer: number | undefined;

    // Writes the button's words: its label, or for a moment that the link
    // was copied. That is the shorter text, and it must not make the button
    // narrower: under the room it shares a centred row with the status
    // field, which would jump sideways and back. So the button keeps the
    // width of its label, measured in the language that shows now.
    const write = (): void => {
      button.style.minWidth = '';
      button.textContent = words().copyInvite;
      if (!copied) return;
      button.style.minWidth = `${button.getBoundingClientRect().width}px`;
      button.textContent = words().linkCopied;
    };
    write();
    onLanguageChange(write);

    button.addEventListener('click', async () => {
      const url = link();
      try {
        // The browser allows this after a click, on a page that came over
        // https or from this computer. Anything else ends in the catch below,
        // also a browser that has no navigator.clipboard at all.
        await navigator.clipboard.writeText(url);
        copied = true;
        write();
        window.clearTimeout(timer);
        timer = window.setTimeout(() => {
          copied = false;
          write();
        }, COPIED_FOR_MS);
      } catch {
        // The browser keeps the clipboard to itself. A prompt shows the link
        // already selected, ready to be copied by hand.
        window.prompt(words().copyPrompt, url);
      }
      done();
    });
  }
}
