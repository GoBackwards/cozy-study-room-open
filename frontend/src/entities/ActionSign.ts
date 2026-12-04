import Phaser from 'phaser';

// A small sign that pops up over a person's name for a moment: "hi" over the
// one who waves, on every screen in the room, and a moon over someone who has
// "do not disturb" on, only on the screen of whoever it stopped. It knows
// nothing of the connection: the scene says which sign and where. The stars
// of a bonk circle over the head instead (DizzyStars.ts).

// art/pack.py writes the signs into one sheet: a row of 16 x 16 cells, each
// sign at the bottom middle of its cell, in the order of SIGNS there.
export const SIGNS_TEXTURE = 'signs';
export const SIGNS_SHEET = '/sprites/signs.png';
export const SIGNS_FRAME = { frameWidth: 16, frameHeight: 16 };
// Each sign's place in the sheet, and how many rows of its cell stay empty
// above it: "hi" is 14 pixels tall, the moon 15. The moon pops up over someone
// who has "do not disturb" on, on the screen of the one who tried to bonk
// them while standing, or to wave at them through F's bubble (or bonk them,
// standing), or whose bonk or wave the server refused as busy. On a seat B
// does nothing at all. The second cell holds the bonk's star
// (DizzyStars.ts), the fourth the small moon that stands beside a name
// (NameTag.ts).
const FRAMES = {
  hi: { frame: 0, emptyRows: 2 },
  moon: { frame: 2, emptyRows: 1 },
} as const;
export type Sign = keyof typeof FRAMES;

const SCALE = 2;
// It pops up and goes like the status bubble (StatusBubble.ts), and stays
// for a second and a half in between.
const POP_MS = 140;
const STAY_MS = 1500;
const POP_OFF_MS = 110;
// Between the sign's lower edge and the top of what it stands on: the name,
// or a hint or a status bubble above the name.
const GAP = 2;
// Above everything: the connection label (100), the status bubble (101) and
// the hints (102). It normally stands above them all (RoomScene.signTopFor),
// but next to the top wall it has no room there, and where people stand close
// it can reach over someone else's name, hint or bubble. It goes again after
// a second and a half, and a wave that cannot be seen is no wave.
const DEPTH = 103;

export class ActionSign {
  private readonly scene: Phaser.Scene;
  private readonly image: Phaser.GameObjects.Image;
  // The sign that shows: its pop, its stay and its pop off.
  private tween: Phaser.Tweens.Tween | null = null;
  private emptyRows: number = FRAMES.hi.emptyRows;

  constructor(scene: Phaser.Scene) {
    this.scene = scene;
    this.image = scene.add
      .image(0, 0, SIGNS_TEXTURE, FRAMES.hi.frame)
      .setOrigin(0.5, 1)
      .setDepth(DEPTH)
      .setVisible(false);
  }

  // True from show() until the sign has gone.
  get isShown(): boolean {
    return this.image.visible;
  }

  // Pops the sign up over a person: x is where the person is drawn, and top
  // the upper edge of what stands highest above it. One sign over a person
  // at a time: a newer one takes the place of one that still shows, and only
  // grows there, so that no frame shows neither.
  show(sign: Sign, x: number, top: number): void {
    this.tween?.stop();
    const replaces = this.image.visible && this.image.alpha > 0;
    this.emptyRows = FRAMES[sign].emptyRows;
    this.image.setFrame(FRAMES[sign].frame).setVisible(true).setScale(SCALE / 2).setAlpha(replaces ? 1 : 0);
    this.place(x, top);
    this.tween = this.scene.tweens.add({
      targets: this.image,
      scale: SCALE,
      alpha: 1,
      duration: POP_MS,
      ease: 'Back.easeOut',
      onComplete: () => {
        this.tween = this.scene.tweens.add({
          targets: this.image,
          scale: SCALE / 2,
          alpha: 0,
          delay: STAY_MS,
          duration: POP_OFF_MS,
          ease: 'Quad.easeIn',
          onComplete: () => this.hide(),
        });
      },
    });
  }

  // Keeps the sign on its person: called on every frame while it shows, with
  // the same x and top as show(). Its picture stays inside the room, also
  // over a name next to a wall: under the top wall it then comes down over
  // what stands below it.
  place(x: number, top: number): void {
    const halfWidth = (SIGNS_FRAME.frameWidth * SCALE) / 2;
    const roomWidth = this.scene.physics.world.bounds.width;
    const drawnHeight = (SIGNS_FRAME.frameHeight - this.emptyRows) * SCALE;
    this.image.setPosition(
      Phaser.Math.Clamp(x, halfWidth + 1, roomWidth - halfWidth - 1),
      Math.max(top - GAP, drawnHeight + 1),
    );
  }

  // The sign has gone.
  private hide(): void {
    this.tween = null;
    this.image.setVisible(false);
  }

  // Takes the sign away at once: its person left, a welcome rebuilt the room,
  // or the tab was hidden, where it would stay until the tab came back.
  end(): void {
    this.tween?.stop();
    this.hide();
  }

  destroy(): void {
    this.tween?.stop();
    this.image.destroy();
  }
}
