// The link "Feedback" in the line under the room: it opens a mail to
// whoever runs this site, with a subject in the page's language. It is plain
// HTML (index.html has the element), and knows neither Phaser nor the
// connection.
//
// The address is no part of the source: main.ts reads it from the build
// (VITE_FEEDBACK_EMAIL) and hands it on. A build without one shows no link.

import { onLanguageChange, words } from '../words';
import { byMouse } from './LanguageSwitch';

export class FeedbackLink {
  // address: where the mail goes, or null for a site that names none; the
  // link then stays hidden. done runs after a click that a pointer made, to
  // give the keyboard back to where it was, and is told whether that pointer
  // was a mouse (as for the language switch). Enter on the focused link
  // leaves the focus where it is.
  constructor(link: HTMLAnchorElement, address: string | null, done: (byMouse: boolean) => void) {
    if (address === null) return;

    // The label and the mail's subject: written now, and again at every
    // change of the language. A mail program takes the subject from the
    // link, so every character that means something in an address is
    // escaped.
    const write = (): void => {
      link.textContent = words().feedback;
      link.href = `mailto:${address}?subject=${encodeURIComponent(words().feedbackSubject)}`;
    };
    write();
    onLanguageChange(write);
    link.hidden = false;

    // The browser hands the mail to the computer's mail program, and the
    // page stays as it is. Where it hands the mail to a mail site instead,
    // that site opens in a tab of its own (target in index.html), and the
    // room keeps its tab. The click is not stopped.
    link.addEventListener('click', (event) => {
      if (event.detail > 0) done(byMouse(event));
    });
  }
}
