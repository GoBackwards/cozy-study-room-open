// The characters to choose from, in the name form: a group of radio buttons,
// one for each look, each with a small picture of its character. It is plain
// HTML (index.html has the group's elements, and style.css says how they
// stand), and knows neither Phaser nor the connection: main.ts hands it the
// sheet of the pictures, the rule of the names and what was chosen before.
//
// Until the person chooses, the marked character is the one that was chosen
// before under the typed name, where main.ts remembers such a choice, and
// else the one that the typed name gives. In that last case nothing counts
// as chosen: whoever never chose gets the character they got before there
// was a choice. A click or an arrow key on a character is a choice, also a
// click on the one that is marked already, and from then on the name changes
// nothing.

import { onLanguageChange, words } from '../words';

export type LookChoices = {
  // How many characters there are.
  count: number;
  // The address of the sheet that holds their pictures, and where the small
  // picture of one lies on it, in the sheet's pixels.
  sheet: string;
  portrait: (look: number) => { x: number; y: number; width: number; height: number };
  // The look that a typed name gives, or null for a text that is no name.
  byName: (typed: string) => number | null;
  // The look that counts as chosen already, whatever name is typed: this
  // tab's own choice when the same tab comes back by a reload. Null on every
  // other page.
  chosen: number | null;
  // The look that was chosen before under the name that is typed now, in
  // this tab or last in this browser, and null for any other name: a choice
  // counts for the name it was made for, so that a second window under
  // another name is not the same character again.
  remembered: (typed: string) => number | null;
};

export class LookPicker {
  private readonly name: HTMLInputElement;
  private readonly radios: HTMLInputElement[] = [];
  private readonly byName: (typed: string) => number | null;
  private readonly remembered: (typed: string) => number | null;
  // The look that the person chose, here or in this tab before. Null while
  // nobody has chosen.
  private chosen: number | null;

  // legend: the element for the group's name. list: the element that gets
  // the radio buttons. name: the field whose text the marked character
  // follows.
  constructor(legend: HTMLElement, list: HTMLElement, name: HTMLInputElement, choices: LookChoices) {
    this.name = name;
    this.byName = choices.byName;
    this.remembered = choices.remembered;
    this.chosen = choices.chosen;

    const pictures: HTMLCanvasElement[] = [];
    const names: HTMLElement[] = [];
    for (let look = 0; look < choices.count; look++) {
      // A box of its own for each character. The radio button fills the box
      // and is not seen (style.css): it takes the clicks, the taps and the
      // keyboard, and it lies on its own picture, where a screen magnifier
      // that follows the focus looks for it.
      const option = document.createElement('label');
      option.id = `look-option-${look}`;
      option.className = 'look-option';

      const radio = document.createElement('input');
      radio.type = 'radio';
      radio.name = 'look';
      radio.id = `look-${look}`;
      radio.value = String(look);
      radio.className = 'look-radio';
      // Never set by the browser from an earlier visit of the page.
      radio.autocomplete = 'off';
      const choose = (): void => {
        this.chosen = look;
        this.mark();
      };
      // change: an arrow key moved the mark here. click: also a click on
      // the character that is marked already, which changes nothing.
      radio.addEventListener('change', choose);
      radio.addEventListener('click', choose);
      // Space on the marked character is that click for the keyboard: a
      // browser sends no click for a radio button that is checked already.
      radio.addEventListener('keydown', (event) => {
        if (event.key === ' ') choose();
      });

      // A canvas that holds exactly the picture's pixels, and not the sheet
      // as a background that is cut out: on a display scaled to 125% or 150%
      // a cut background can show a sliver of the frame beside it.
      const picture = document.createElement('canvas');
      picture.id = `look-picture-${look}`;
      picture.className = 'look-picture';
      const { width, height } = choices.portrait(look);
      picture.width = width;
      picture.height = height;
      picture.setAttribute('aria-hidden', 'true');

      // What a screen reader calls the radio button.
      const called = document.createElement('span');
      called.id = `look-name-${look}`;
      called.className = 'visually-hidden';

      option.append(radio, picture, called);
      list.append(option);
      this.radios.push(radio);
      pictures.push(picture);
      names.push(called);
    }

    // The sheet is fetched once, and the pictures are drawn when it has
    // come. The radio buttons work before that.
    const sheet = new Image();
    sheet.addEventListener('load', () => {
      pictures.forEach((picture, look) => {
        const { x, y, width, height } = choices.portrait(look);
        picture.getContext('2d')?.drawImage(sheet, x, y, width, height, 0, 0, width, height);
      });
    });
    sheet.src = choices.sheet;

    const write = (): void => {
      legend.textContent = words().character.groupName;
      names.forEach((called, look) => {
        called.textContent = words().character.numbered(look + 1);
      });
    };
    write();
    onLanguageChange(write);

    // The mark follows the name while it is typed, at every input. An input
    // method, as for Chinese, first writes letters into the field that are
    // not the name yet, and the mark follows those too. It must not wait for
    // the finished word: many phone keyboards (Gboard on Android, for one)
    // keep every word that is typed in such a composition, in any language,
    // so the mark would stand still there, and the person would enter as a
    // character that the form never showed as theirs (main.ts reads the field
    // when the form is sent).
    name.addEventListener('input', () => this.mark());
    this.mark();
  }

  // The look that the person chose, or null when the name decides. main.ts
  // reads this when the form is sent, never which radio button is checked:
  // while nobody has chosen, one is checked only for show.
  get picked(): number | null {
    return this.chosen ?? this.remembered(this.name.value);
  }

  // Marks the character that the person would get now: the chosen one, the
  // one remembered for the typed name, or else the one that the typed name
  // gives. None for a text that is no name.
  private mark(): void {
    const marked = this.picked ?? this.byName(this.name.value);
    this.radios.forEach((radio, look) => {
      radio.checked = look === marked;
    });
  }
}
