import Phaser from 'phaser';
import { language, words, type Language } from '../words';

// A speech bubble with someone's status text, above that person's name. It
// shows on your own screen only, for the person you looked at with F
// (RoomScene), and goes again when you walk away. It knows nothing of the
// connection: the scene hands it the text and the place.

// The text wraps at this width, so that it makes a few short lines and not
// one strip across the neighbours: about 20 letters or 12 Japanese or
// Chinese characters fit on a line. The longest text, 40 characters, makes
// at most three lines of letters, four of Japanese or Chinese and five of
// emoji.
const WRAP_WIDTH = 150;
const PADDING_X = 6;
const PADDING_Y = 4;
const RADIUS = 4;
// The tail points down at the person's name.
const TAIL_WIDTH = 8;
const TAIL_HEIGHT = 5;
// Between the tail's tip and the top of the name.
const GAP = 2;
// Paper with a dark edge, so that it does not look like a name tag.
const PAPER = 0xfdf6e3;
const EDGE = 0x2c2c3e;
const TEXT_COLOUR = '#2c2c3e';
// F looks at everyone in reach, also at someone who has no status text: the
// bubble then says so ("no status", in the words of the language that shows
// now), in a lighter ink (4.8 : 1 on the paper) and in italics, which a
// typed text never has: anyone can type "no status".
const NO_STATUS_COLOUR = '#6b6b80';
// Above the names (40), the times (40.5), the hint of E (41) and the
// connection label (100), which would hide the top line of a bubble above a
// computer in the upper row. The bubble is open for a moment, on your own
// screen. Above it are the hints of F and of B and H (102), which stand on it
// when it shows their person, and the signs of a wave or of "do not disturb"
// and the stars of a bonk (103), which last a second and a half (RoomScene,
// ActionSign, DizzyStars).
const DEPTH = 101;
const POP_MS = 140;
const POP_OFF_MS = 110;

// What a reader sees as one character: an emoji of several code points (a
// flag, a skin tone, a family) is one. A browser without Intl.Segmenter
// splits by code points, which keeps at least an emoji of one code point
// whole.
const segmenter =
  typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined, { granularity: 'grapheme' }) : null;
const charactersOf = (text: string): string[] =>
  segmenter ? Array.from(segmenter.segment(text), (part) => part.segment) : Array.from(text);

// Breaks a text into lines no wider than WRAP_WIDTH, by the rules of Phaser's
// advanced wrap: a run of spaces counts as one, a line breaks at a space, and
// every word on it must fit with the space after it. A word too long for a
// line is cut, but only between two characters. Phaser cuts between UTF-16
// units and can cut an emoji into two halves, which show as two boxes.
function wrapLines(text: string, widthOf: (line: string) => number): string[] {
  const lines: string[] = [];
  let rest = text.replace(/ +/g, ' ').trim();
  while (rest !== '') {
    if (widthOf(rest) < WRAP_WIDTH) {
      lines.push(rest);
      break;
    }
    const words = rest.split(' ');
    let line = '';
    let taken = 0;
    while (taken < words.length && widthOf(`${line}${words[taken]} `) <= WRAP_WIDTH) {
      line += `${words[taken]} `;
      taken += 1;
    }
    if (taken > 0) {
      lines.push(line.slice(0, -1));
      rest = words.slice(taken).join(' ');
      continue;
    }
    // The first word alone is too long: as much of it as fits, at least one
    // character.
    let piece = '';
    for (const character of charactersOf(words[0])) {
      if (piece !== '' && widthOf(piece + character) > WRAP_WIDTH) break;
      piece += character;
    }
    lines.push(piece);
    rest = rest.slice(piece.length).trim();
  }
  return lines;
}

export class StatusBubble {
  private readonly scene: Phaser.Scene;
  private readonly shape: Phaser.GameObjects.Graphics;
  private readonly text: Phaser.GameObjects.Text;
  // Its own point is the tail's tip: the bubble pops out of it.
  private readonly bubble: Phaser.GameObjects.Container;
  private tween: Phaser.Tweens.Tween | null = null;
  private shown = false;
  // The status text that the bubble shows, as it was handed in: empty for
  // someone who has none. And the language it was written in, which only
  // "no status" has. The two together say what shows: the text alone would
  // not, for someone can type the very words "no status".
  private status = '';
  private writtenIn: Language = language();
  // What the shape was drawn for, so that it is drawn again only on a change.
  private drawnFor = '';
  // How far the box lies beside the tail, to stay inside the room: see place().
  private shift = 0;

  constructor(scene: Phaser.Scene) {
    this.scene = scene;
    this.shape = scene.add.graphics();
    this.text = scene.add
      .text(0, 0, '', {
        color: TEXT_COLOUR,
        fontSize: '12px',
        align: 'center',
        // Phaser measures with the text's own font, set before it calls this.
        wordWrap: {
          callback: (text: string, self: Phaser.GameObjects.Text) =>
            wrapLines(text, (line) => self.context.measureText(line).width),
        },
      })
      .setOrigin(0.5, 1);
    this.bubble = scene.add.container(0, 0, [this.shape, this.text]).setDepth(DEPTH).setVisible(false);
  }

  // True from show() until hide(). hide() makes it false at once, also while
  // the bubble still pops off.
  get isShown(): boolean {
    return this.shown;
  }

  // The upper edge of the bubble at its full size, its dark edge included:
  // the hints over the same person stand on it, and a sign pops up above it.
  get top(): number {
    return this.bubble.y - TAIL_HEIGHT - (this.text.height + 2 * PADDING_Y) - 1;
  }

  // The bubble's box at its full size, its dark edge included and its tail
  // left out: under the top wall the hints stand beside it.
  get box(): { left: number; right: number; bottom: number } {
    const middle = this.bubble.x + this.shift;
    const half = (this.text.width + 2 * PADDING_X) / 2 + 1;
    return { left: middle - half, right: middle + half, bottom: this.bubble.y - TAIL_HEIGHT + 1 };
  }

  // Shows the bubble with this text, with a small pop. x and nameTop are the
  // middle and the upper edge of the person's name.
  show(text: string, x: number, nameTop: number): void {
    this.shown = true;
    this.setStatus(text);
    this.place(x, nameTop);
    this.tween?.stop();
    this.bubble.setVisible(true).setScale(0.5).setAlpha(0);
    this.tween = this.scene.tweens.add({
      targets: this.bubble,
      scale: 1,
      alpha: 1,
      duration: POP_MS,
      ease: 'Back.easeOut',
    });
  }

  // Hides the bubble with a short pop off, or at once: a person who has left
  // the room takes the bubble along.
  hide(atOnce = false): void {
    if (!this.shown) return;
    this.shown = false;
    this.tween?.stop();
    this.tween = null;
    if (atOnce) {
      this.bubble.setVisible(false);
      return;
    }
    this.tween = this.scene.tweens.add({
      targets: this.bubble,
      scale: 0.5,
      alpha: 0,
      duration: POP_OFF_MS,
      ease: 'Quad.easeIn',
      onComplete: () => this.bubble.setVisible(false),
    });
  }

  // Keeps the bubble on the person: called on every frame while it shows,
  // with the person's text as it is now. Nothing is drawn again unless the
  // text, the page's language or the room's edge changes the bubble.
  follow(text: string, x: number, nameTop: number): void {
    if (text !== this.status || language() !== this.writtenIn) this.setStatus(text);
    this.place(x, nameTop);
  }

  // The text in the bubble: the status text, or "no status" in a lighter ink
  // and in italics.
  private setStatus(text: string): void {
    this.status = text;
    this.writtenIn = language();
    const none = text === '';
    // Italic letters reach past the width that the browser measures. A
    // Chinese letter has no italic shape of its own, so the browser leans it
    // over, and the upper corner of the last one, "态" in "暂无状态", then
    // reaches two pixels past. Three pixels more on the right keep the last
    // letter whole in both languages.
    this.text
      .setColor(none ? NO_STATUS_COLOUR : TEXT_COLOUR)
      .setFontStyle(none ? 'italic' : '')
      .setPadding(0, 0, none ? 3 : 0, 0)
      .setText(none ? words().noStatus : text);
  }

  // Puts the tail's tip just above the name. The bubble itself moves aside
  // where it would reach out of the room, and the tail stays on the name.
  private place(x: number, nameTop: number): void {
    const width = this.text.width + 2 * PADDING_X;
    const height = this.text.height + 2 * PADDING_Y;
    const roomWidth = this.scene.physics.world.bounds.width;
    // How far the bubble's middle lies beside the tail, as little as the
    // room's edges allow; never so far that the tail leaves the bubble.
    const most = width / 2 - RADIUS - TAIL_WIDTH / 2;
    const shift = Phaser.Math.Clamp(
      Phaser.Math.Clamp(0, 1 + width / 2 - x, roomWidth - 1 - width / 2 - x),
      -most,
      most,
    );
    // Under the room's upper edge, also for a name near the top wall.
    const y = Math.max(nameTop - GAP, TAIL_HEIGHT + height + 1);
    this.bubble.setPosition(x, y);
    this.shift = shift;
    this.draw(width, height, shift);
  }

  private draw(width: number, height: number, shift: number): void {
    const key = `${this.text.text}|${width}|${height}|${shift}`;
    if (key === this.drawnFor) return;
    this.drawnFor = key;

    const left = shift - width / 2;
    const top = -TAIL_HEIGHT - height;
    const tail = (grow: number) =>
      this.shape.fillTriangle(
        -TAIL_WIDTH / 2 - grow,
        -TAIL_HEIGHT - 1,
        TAIL_WIDTH / 2 + grow,
        -TAIL_HEIGHT - 1,
        0,
        grow,
      );
    // The edge first, one pixel bigger all round, then the paper on top: so
    // the edge runs round the bubble and its tail as one line.
    this.shape.clear();
    this.shape.fillStyle(EDGE, 1);
    this.shape.fillRoundedRect(left - 1, top - 1, width + 2, height + 2, RADIUS + 1);
    tail(1);
    this.shape.fillStyle(PAPER, 1);
    this.shape.fillRoundedRect(left, top, width, height, RADIUS);
    tail(0);
    this.text.setPosition(shift, -TAIL_HEIGHT - PADDING_Y);
  }
}
