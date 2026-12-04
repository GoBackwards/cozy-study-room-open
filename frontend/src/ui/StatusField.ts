// The field in which you type what you are doing. It is plain HTML beside the
// game's canvas (index.html has the elements), and knows neither Phaser nor
// the connection: it hands the text on when you have finished typing.

import { leaveEnterToInputMethod, takenByInputMethod } from './inputMethod';

export class StatusField {
  private readonly input: HTMLInputElement;
  // The text that was handed on last. Leaving the field without a change
  // hands nothing on.
  private handedOn = '';

  constructor(form: HTMLFormElement, input: HTMLInputElement, onText: (text: string) => void) {
    this.input = input;

    const finish = (): void => {
      if (input.value === this.handedOn) return;
      this.handedOn = input.value;
      onText(input.value);
    };

    // Enter finishes, and gives the keyboard back to the game. Not the Enter
    // that takes a word of an input method, as Chinese is typed: the text is
    // only half written then.
    leaveEnterToInputMethod(input);
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      finish();
      input.blur();
    });
    // So does Tab. Left to the browser, Tab would put the focus on the next
    // button of the page, and the next Enter or Space would press that
    // button. A Tab with Shift or another such key is left alone, and so is
    // one that belongs to an input method: one that comes while a word is
    // being built (isComposing), or that the input method took.
    input.addEventListener('keydown', (event) => {
      const plain = !event.shiftKey && !event.ctrlKey && !event.altKey && !event.metaKey;
      if (event.key !== 'Tab' || !plain || event.isComposing || takenByInputMethod(event)) return;
      event.preventDefault();
      input.blur();
    });
    // Leaving the field in any other way finishes too.
    input.addEventListener('blur', finish);
  }

  // True while you type. The game then leaves the keyboard alone: W, A, S, D,
  // E, F, B, H and R are letters.
  get hasFocus(): boolean {
    return document.activeElement === this.input;
  }
}
