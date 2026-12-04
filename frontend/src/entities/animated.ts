import Phaser from 'phaser';
import { actorDepth } from './character';

// The animated objects of the room: the fire, the fish tank, a monitor that
// shows a page. Each one is a sprite of its own, not a tile. art/pack.py packs
// the frames of every sort of object the map uses into one picture, one row
// per sort (the six monitors share one), and writes a list that says where
// each row lies and how long each of its frames shows.
export const ANIMATED_TEXTURE = 'animated';
export const ANIMATED_SHEET = '/sprites/animated.png';
export const ANIMATED_LIST = 'animated-list';
export const ANIMATED_LIST_FILE = '/sprites/animated.json';

// The words of the map's Animated layer. The same words as in art/pack.py,
// which checks them there.
const ALWAYS = 'always';
const DRAWN = ['below', 'sorted', 'above'] as const;
type Drawn = (typeof DRAWN)[number];

// Where an object lies in the drawing order. Below: over the furniture
// (depth 10) and under the characters (20 and a little more, see actorDepth).
// Above: over the characters and over the parts of the furniture that hide
// them, which are drawn among the characters (sortForeground in
// RoomScene.ts). Sorted: by its lower edge, as a character is.
const DEPTH_BELOW = 15;
const DEPTH_ABOVE = 29;

// One object's row in the packed picture, as animated.json gives it.
type Row = {
  top: number;
  width: number;
  height: number;
  // How long each frame shows, in milliseconds, in the order they play.
  durations: number[];
  // True for an object that is shown only while it plays: the monitor that
  // shows a page, over the dark monitor, the whiteboard with notes, over the
  // blank whiteboard, and the open book on a study table. Any other object
  // shows its first frame then.
  hiddenAtRest: boolean;
  // True for an object that starts somewhere in its turn when someone takes
  // its seat, not at its first frame: the open book. Nothing has to match it.
  startsAnywhere: boolean;
};

function frameName(object: string, index: number): string {
  return `${object}-${index}`;
}

function animationKey(object: string): string {
  return `animated-${object}`;
}

// One animated object in the room.
export class AnimatedThing {
  // "always", or the name of the seat that makes the object play. For the
  // whiteboard with notes it is the whiteboard's name (the map's layer
  // Board): that object has one frame, and shows while the board holds a
  // note.
  readonly plays: string;
  private readonly sprite: Phaser.GameObjects.Sprite;
  private readonly object: string;
  private readonly hiddenAtRest: boolean;
  private readonly startsAnywhere: boolean;
  // How long one turn of its animation lasts, in milliseconds.
  private readonly turn: number;
  // Whom the object plays for: the character that has its seat, or null.
  private playsFor: object | null = null;

  constructor(sprite: Phaser.GameObjects.Sprite, object: string, plays: string, row: Row) {
    this.sprite = sprite;
    this.object = object;
    this.plays = plays;
    this.hiddenAtRest = row.hiddenAtRest;
    this.startsAnywhere = row.startsAnywhere;
    this.turn = row.durations.reduce((sum, duration) => sum + duration, 0);
  }

  // Where the object's frame lies in the room, in screen pixels, whether it
  // shows or not.
  get bounds(): Phaser.Geom.Rectangle {
    return this.sprite.getBounds();
  }

  // Plays the object if it always plays or someone has its seat, and shows
  // its rest picture otherwise. takenBy: who has each taken seat, by the
  // seat's name; and under the whiteboard's name the board itself, while it
  // holds a note (showAnimated in RoomScene.ts). Safe to call at any time:
  // an animation that already plays for the same character goes on. For
  // another character, for example one that a welcome made anew, it starts
  // again from its first frame. So does that character's punch, because a
  // character punches only at a bag: the punch and the bag's swing stay in
  // step. A walk onto a treadmill may go on from where it was; nothing needs
  // to match it.
  showFor(takenBy: ReadonlyMap<string, object>): void {
    if (this.plays === ALWAYS) {
      this.sprite.anims.play(animationKey(this.object), true);
      return;
    }
    const holder = takenBy.get(this.plays) ?? null;
    if (holder) {
      this.sprite.setVisible(true);
      const key = animationKey(this.object);
      if (holder === this.playsFor) {
        this.sprite.anims.play(key, true);
      } else if (this.startsAnywhere) {
        // Somewhere in its turn: books that a welcome makes anew then do not
        // all turn a page at once. Its first frame shows meanwhile.
        this.sprite.anims.play({ key, delay: Math.random() * this.turn, showBeforeDelay: true });
      } else {
        this.sprite.anims.play(key);
      }
    } else {
      this.sprite.anims.stop();
      this.sprite.setFrame(frameName(this.object, 0));
      this.sprite.setVisible(!this.hiddenAtRest);
    }
    this.playsFor = holder;
  }
}

// Makes the frames and animations of the packed objects, and a sprite for
// every object of the map's Animated layer. art/pack.py has checked the
// layer and the list, so anything unexpected here is a map that was not
// packed. scale: how much bigger than the map's pixels the room is drawn.
export function createAnimatedThings(
  scene: Phaser.Scene,
  map: Phaser.Tilemaps.Tilemap,
  scale: number,
): AnimatedThing[] {
  const rows: unknown = scene.cache.json.get(ANIMATED_LIST);
  if (!isRecord(rows)) throw new Error('The list of animated objects is missing');
  if (!scene.textures.exists(ANIMATED_TEXTURE)) {
    throw new Error('The picture of the animated objects is missing');
  }
  const texture = scene.textures.get(ANIMATED_TEXTURE);

  const checked = new Map<string, Row>();
  for (const [object, row] of Object.entries(rows)) {
    if (!isRow(row)) throw new Error(`Unreadable animated object in the list: ${object}`);
    checked.set(object, row);
    row.durations.forEach((_, index) => {
      texture.add(frameName(object, index), 0, index * row.width, row.top, row.width, row.height);
    });
    scene.anims.create({
      key: animationKey(object),
      frames: row.durations.map((duration, index) => ({
        key: ANIMATED_TEXTURE,
        frame: frameName(object, index),
        duration,
      })),
      // Each frame says how long it shows, and Phaser takes that in place
      // of the frame rate. art/pack.py gives every frame a time.
      repeat: -1,
    });
  }

  const layer = map.getObjectLayer('Animated');
  if (!layer) throw new Error('Animated object layer is missing');
  return layer.objects.map((thing) => {
    const plays: unknown = thing.properties?.plays;
    const drawn: unknown = thing.properties?.drawn;
    const row = thing.name ? checked.get(thing.name) : undefined;
    if (
      thing.point !== true ||
      !row ||
      typeof thing.x !== 'number' ||
      typeof thing.y !== 'number' ||
      typeof plays !== 'string' ||
      !(DRAWN as readonly unknown[]).includes(drawn)
    ) {
      throw new Error(`Unreadable animated object in the map: ${thing.name || thing.id}`);
    }
    const sprite = scene.add
      .sprite(thing.x * scale, thing.y * scale, ANIMATED_TEXTURE, frameName(thing.name, 0))
      .setOrigin(0, 0)
      .setScale(scale)
      .setDepth(depthOf(drawn as Drawn, (thing.y + row.height) * scale));
    return new AnimatedThing(sprite, thing.name, plays, row);
  });
}

// lowerEdge: where the object's frame ends, in the room's screen pixels.
function depthOf(drawn: Drawn, lowerEdge: number): number {
  switch (drawn) {
    case 'below':
      return DEPTH_BELOW;
    case 'sorted':
      return actorDepth(lowerEdge);
    case 'above':
      return DEPTH_ABOVE;
    default: {
      const unhandled: never = drawn;
      return unhandled;
    }
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

// A row of animated.json as art/pack.py writes it: whole numbers for its
// place and size, a time above 0 for every frame, and two switches.
function isRow(value: unknown): value is Row {
  if (!isRecord(value)) return false;
  const { top, width, height, durations, hiddenAtRest, startsAnywhere } = value;
  return (
    typeof top === 'number' &&
    Number.isInteger(top) &&
    top >= 0 &&
    typeof width === 'number' &&
    Number.isInteger(width) &&
    width > 0 &&
    typeof height === 'number' &&
    Number.isInteger(height) &&
    height > 0 &&
    Array.isArray(durations) &&
    durations.length > 0 &&
    durations.every((duration) => typeof duration === 'number' && duration > 0) &&
    typeof hiddenAtRest === 'boolean' &&
    typeof startsAnywhere === 'boolean'
  );
}
