import Phaser from 'phaser';
import { SIGNS_TEXTURE } from './ActionSign';

// From a character's position (its feet, or its seat's point) up to where
// the tag ends: the tallest character is 26 of the sheet's pixels tall, so
// 52 on screen, and a gap of 2. The shortest is 23 tall and has a gap of 8.
// A sitting character's head is at the same height above the seat's point
// (on a sofa 1 of the sheet's pixels lower), so the same number serves both.
// Only at a computer and on a treadmill the tag is placed by a higher point:
// tagPointOf() in seat.ts says why.
const OFFSET_Y = -54;

// The small moon beside the name of someone who has "do not disturb" on: the
// fourth cell of the signs' sheet (art/pack.py, SIGNS), where the moon is 9 x 9
// pixels, 3 from the cell's left edge and at its bottom. Drawn twice as big,
// 2 pixels to the right of the name and level with its middle, inside the
// name's own dark box, which grows to the right for it: where two tags meet,
// the moon is covered with its own name, or lies over the other name with
// it. A box is see-through, so under someone else's box the moon still shows,
// dimmed (docs/DEVELOPMENT.md, section 9, "Names that overlap"). The tag
// stays centred over its character.
const MOON_FRAME = 3;
const MOON_LEFT = 3;
const MOON_SIZE = 9;
const MOON_SCALE = 2;
const MOON_GAP = 2;
const MOON_ROOM = MOON_GAP + MOON_SIZE * MOON_SCALE;

const PADDING_X = 3;
const PADDING_Y = 2;
const STYLE = {
  color: '#ffffff',
  fontSize: '12px',
  backgroundColor: '#00000099',
  padding: { x: PADDING_X, y: PADDING_Y },
};

// What stands above a character: its name, and under the name the time it
// has been sitting. Depth 40 is above the foreground tiles, so a name stays
// readable where it lies over a piece that is drawn over the characters,
// like the back of the sofa that is seen from the back. A time is drawn
// above every name, at depth 40.5: the name of someone who stands next to a
// seat then lies under the sitter's time, and not over it, on every screen.
//
// Name and time are two texts, each with its own dark box. As one text of
// two lines, the box would be as wide as the name on both lines, and a long
// name would cover the time of the person on the next seat.
export class NameTag {
  private readonly name: Phaser.GameObjects.Text;
  private readonly time: Phaser.GameObjects.Text;
  private readonly moon: Phaser.GameObjects.Image;
  private shownTime: string | null = null;
  private x = 0;
  private y = 0;

  constructor(scene: Phaser.Scene, name: string) {
    this.name = scene.add.text(0, 0, name, STYLE).setOrigin(0.5, 1).setDepth(40);
    this.time = scene.add.text(0, 0, '', STYLE).setOrigin(0.5, 1).setDepth(40.5).setVisible(false);
    this.moon = scene.add
      .image(0, 0, SIGNS_TEXTURE, MOON_FRAME)
      .setOrigin(0, 1)
      .setScale(MOON_SCALE)
      .setDepth(40)
      .setVisible(false);
  }

  // Shows the small moon beside the name, or takes it away: the person has
  // "do not disturb" on. Safe to call on every frame.
  setDnd(on: boolean): void {
    if (on === this.moon.visible) return;
    this.moon.setVisible(on);
    this.name.setPadding(PADDING_X, PADDING_Y, PADDING_X + (on ? MOON_ROOM : 0), PADDING_Y);
    this.place(this.x, this.y);
  }

  // Shows how long the character has been sitting, or no time with null. The
  // tag ends where it ended: the name moves up to make room. Safe to call on
  // every frame: nothing is drawn again unless the text changes.
  setTime(text: string | null): void {
    if (text === this.shownTime) return;

    this.shownTime = text;
    this.time.setText(text ?? '').setVisible(text !== null);
    this.place(this.x, this.y);
  }

  // Puts the tag above the character whose position is (x, y). Next to a side
  // wall a long name would reach out of the room and be cut off, so a text
  // stops at the room's edge and stays whole.
  place(x: number, y: number): void {
    this.x = x;
    this.y = y;

    const bottom = y + OFFSET_Y;
    const roomWidth = this.name.scene.physics.world.bounds.width;
    const inRoom = (text: Phaser.GameObjects.Text): number =>
      Phaser.Math.Clamp(x, text.width / 2, roomWidth - text.width / 2);

    this.time.setPosition(inRoom(this.time), bottom);
    this.name.setPosition(inRoom(this.name), this.time.visible ? bottom - this.time.height : bottom);
    if (this.moon.visible) {
      // In the room that the padding keeps free on the right of the letters.
      const name = this.name.getBounds();
      const moonLeft = name.right - PADDING_X - MOON_SIZE * MOON_SCALE;
      this.moon.setPosition(moonLeft - MOON_LEFT * MOON_SCALE, name.centerY + (MOON_SIZE * MOON_SCALE) / 2);
    }
  }

  // Where the name is on the screen, with the moon in its box while it shows.
  get nameBounds(): Phaser.Geom.Rectangle {
    return this.name.getBounds();
  }

  // Where the whole tag is on the screen: the name with the moon in its box,
  // and the time under it while it shows.
  get bounds(): Phaser.Geom.Rectangle {
    const all = this.name.getBounds();
    if (this.time.visible) Phaser.Geom.Rectangle.Union(all, this.time.getBounds(), all);
    return all;
  }

  destroy(): void {
    this.name.destroy();
    this.time.destroy();
    this.moon.destroy();
  }
}
