import Phaser from 'phaser';
import { SIGNS_TEXTURE } from './ActionSign';

// Three small stars that circle over the head of someone who was bonked, on
// every screen, for a second and a half. The owner picked them from moving
// pictures on 2026-11-19, over a round star sign above the name: that sign
// lay on the upper of two people who sit one above the other, and on a face
// it looked like a sticker. Each star is the pack's round star cut out of its
// bubble (art/pack.py): the second cell of signs.png, where it is 8 x 8 pixels
// at the bottom middle, drawn at its own size. The stars know nothing of the
// connection: the scene says where the head is, on every frame.

const STAR_FRAME = 1;
const COUNT = 3;
// The ellipse they go round, in screen pixels, around the point the scene
// gives: about the top of the head (RoomScene's DIZZY_Y).
const RADIUS_X = 15;
const RADIUS_Y = 5;
// One round takes this long.
const ROUND_MS = 800;
// How long they circle, and how long they take to come and to go.
const DIZZY_MS = 1500;
const FADE_MS = 150;
// On the far half of the ellipse, behind the head, a star is this faint.
const FAR_ALPHA = 0.65;
// Above everything, like the signs (ActionSign.ts): a bonk that cannot be
// seen is no bonk.
const DEPTH = 103;

export class DizzyStars {
  private readonly stars: Phaser.GameObjects.Image[];
  // When they start and when they have gone, by the page's clock
  // (performance.now). endsAt is 0 while there are none.
  private startsAt = 0;
  private endsAt = 0;

  constructor(scene: Phaser.Scene) {
    // The star's middle is 12 pixels down its 16-pixel cell.
    this.stars = Array.from({ length: COUNT }, () =>
      scene.add.image(0, 0, SIGNS_TEXTURE, STAR_FRAME).setOrigin(0.5, 0.75).setDepth(DEPTH).setVisible(false),
    );
  }

  // True while they show.
  get isShown(): boolean {
    return this.stars[0].visible;
  }

  // Starts them after delayMs. Stars that circle already, or wait to, go on,
  // and stay a second and a half after this start: two bonks in a row keep
  // them without a gap.
  show(delayMs: number): void {
    const now = performance.now();
    const startsAt = now + delayMs;
    if (now < this.endsAt) {
      this.startsAt = Math.min(this.startsAt, startsAt);
      this.endsAt = Math.max(this.endsAt, startsAt + DIZZY_MS);
    } else {
      this.startsAt = startsAt;
      this.endsAt = startsAt + DIZZY_MS;
    }
  }

  // Puts them round the head, on every frame: x is the middle of the head,
  // and y about its top. They fade in and out at either end.
  place(x: number, y: number): void {
    const now = performance.now();
    if (now >= this.endsAt) {
      if (this.endsAt !== 0) this.end();
      return;
    }
    if (now < this.startsAt) return;
    const age = now - this.startsAt;
    const fade = Math.min(1, age / FADE_MS, (this.endsAt - now) / FADE_MS);
    this.stars.forEach((star, number) => {
      const angle = 2 * Math.PI * (age / ROUND_MS + number / COUNT);
      const sin = Math.sin(angle);
      star
        .setPosition(Math.round(x + RADIUS_X * Math.cos(angle)), Math.round(y + RADIUS_Y * sin))
        .setAlpha(fade * (sin < 0 ? FAR_ALPHA : 1))
        .setVisible(true);
    });
  }

  // Takes them away at once, and those that wait too: their person left, a
  // welcome rebuilt the room, or the tab was hidden, where they would wait
  // and show up late.
  end(): void {
    this.startsAt = 0;
    this.endsAt = 0;
    for (const star of this.stars) star.setVisible(false);
  }

  destroy(): void {
    for (const star of this.stars) star.destroy();
  }
}
