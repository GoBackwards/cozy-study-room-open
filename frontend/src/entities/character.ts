import Phaser from 'phaser';
import { LOOKS, cleanLook } from '../net/protocol';

// What every character shares, yours and everyone else's: the pictures. The
// name above a character is in NameTag.ts, and the seats are in seat.ts.

// One sheet holds every character; art/pack.py writes it. A character has
// three rows of frames, standing, walking and punching, and a row holds six
// frames for each direction it can face.
export const CHARACTER_TEXTURE = 'characters';
export const CHARACTER_SHEET = '/sprites/characters.png';
export const CHARACTER_FRAME = { frameWidth: 16, frameHeight: 32 };
export const CHARACTER_SCALE = 2;

// A second sheet holds the same characters sitting; art/pack.py writes it
// too. A character has three rows of twelve places, each 32 x 32 pixels:
// sitting on a chair, sitting on a sofa, and sitting seen from the back. In
// the first two rows six pictures face right and then six face left. The
// third row uses only its first six places.
export const SEATED_TEXTURE = 'seated';
export const SEATED_SHEET = '/sprites/seated.png';
export const SEATED_FRAME = { frameWidth: 32, frameHeight: 32 };

// A third sheet holds the same characters for a bonk; art/pack.py writes it
// too. A character has two rows of 24 frames of 16 x 32 pixels: hitting, six
// frames for each direction it can face, and hurt, three frames for each,
// then twelve empty places.
export const ACTIONS_TEXTURE = 'actions';
export const ACTIONS_SHEET = '/sprites/actions.png';
const ACTION_ROWS = 2;
const HURT_FRAMES_PER_FACING = 3;

// The characters are the full art pack's 20 ready-made ones, in the order of
// their files. LOOKS in net/protocol.ts counts them: a look is the number of
// one, and it travels in the messages.
const POSES = ['stand', 'walk', 'punch'] as const;
const FACINGS = ['right', 'up', 'left', 'down'] as const;
const FRAMES_PER_FACING = 6;
const FRAMES_PER_ROW = FACINGS.length * FRAMES_PER_FACING;

export type Pose = (typeof POSES)[number];
export type Facing = (typeof FACINGS)[number];

// How a character is shown on a seat: sitting, or standing and playing one
// of its rows without leaving the place. The map's Stations layer uses these
// words, and art/pack.py checks them there.
const SITTING_POSES = [
  'chair-faces-right',
  'chair-faces-left',
  'sofa-faces-right',
  'sofa-faces-left',
  'back',
] as const;
const PLAYED_POSES = ['walk-up', 'punch-right'] as const;
const SEAT_POSES = [...SITTING_POSES, ...PLAYED_POSES] as const;
export type SeatPose = (typeof SEAT_POSES)[number];
type SittingPose = (typeof SITTING_POSES)[number];
type PlayedPose = (typeof PLAYED_POSES)[number];

const SEATED_ROWS = 3;
const SEATED_PLACES_PER_ROW = 12;
// Where the six pictures of each sitting pose begin: the row among a
// character's three rows, and the place in that row.
const SEATED_START: Record<SittingPose, { row: number; place: number }> = {
  'chair-faces-right': { row: 0, place: 0 },
  'chair-faces-left': { row: 0, place: 6 },
  'sofa-faces-right': { row: 1, place: 0 },
  'sofa-faces-left': { row: 1, place: 6 },
  back: { row: 2, place: 0 },
};

// What a character that stands on a seat plays: on a treadmill it walks up,
// seen from the back, and at a punching bag it punches to the right. A punch
// takes as long as one swing of the bag, 600 ms: both start when the person
// takes the seat, so the bag swings right after the fist lands.
const PLAYED: Record<PlayedPose, { pose: Pose; facing: Facing }> = {
  'walk-up': { pose: 'walk', facing: 'up' },
  'punch-right': { pose: 'punch', facing: 'right' },
};

// Frames per second of each row. A walk and a punch show each of their six
// frames for 100 ms.
const FRAME_RATES: Record<Pose, number> = { stand: 6, walk: 10, punch: 10 };

// What a character plays once, on top of standing, when it bonks or is
// bonked. A hit shows its six frames for 100 ms each; the hurt shows its
// three frames twice, as long as the hit.
export type OneShot = 'hit' | 'hurt';
export const ONE_SHOT_MS = 600;

// Which of the characters a name gives: the look of a person who chose none.
// Every browser works out the same one, so the server does not have to say
// it.
export function lookFor(name: string): number {
  let sum = 0;
  for (const letter of name) {
    sum = (sum * 31 + letter.codePointAt(0)!) % 1_000_003;
  }
  return sum % LOOKS;
}

// Which of the characters a person is: the one that the server names for
// that person, or else the one that the name gives. Your own character and
// everyone else's go through here with what the server said, so that two
// screens never draw one person in two ways.
export function lookOf(look: number | null, name: string): number {
  // "??" and not "||": look 0 is a character.
  return cleanLook(look) ?? lookFor(name);
}

// The small picture of a character for the name form: where it lies on the
// characters' sheet, in the sheet's pixels. It is the first of the six
// frames in which the character stands and faces the viewer, without the
// frame's upper six rows. Those are empty for every character, and the 16 x
// 26 pixels under them hold each one whole.
const PORTRAIT_ROWS_LEFT_OUT = 6;

export function portraitOf(look: number): { x: number; y: number; width: number; height: number } {
  const { frameWidth, frameHeight } = CHARACTER_FRAME;
  return {
    x: FACINGS.indexOf('down') * FRAMES_PER_FACING * frameWidth,
    y: (look * POSES.length + POSES.indexOf('stand')) * frameHeight + PORTRAIT_ROWS_LEFT_OUT,
    width: frameWidth,
    height: frameHeight - PORTRAIT_ROWS_LEFT_OUT,
  };
}

export function isSeatPose(value: unknown): value is SeatPose {
  return (SEAT_POSES as readonly unknown[]).includes(value);
}

function animationKey(look: number, pose: Pose, facing: Facing): string {
  return `character-${look}-${pose}-${facing}`;
}

function seatedKey(look: number, pose: SittingPose): string {
  return `character-${look}-sits-${pose}`;
}

function oneShotKey(look: number, oneShot: OneShot, facing: Facing): string {
  return `character-${look}-${oneShot}-${facing}`;
}

function isPlayedPose(pose: SeatPose): pose is PlayedPose {
  return (PLAYED_POSES as readonly SeatPose[]).includes(pose);
}

// Makes every animation once, when the room starts. Phaser keeps them for the
// whole game.
export function createCharacterAnimations(scene: Phaser.Scene): void {
  for (let look = 0; look < LOOKS; look++) {
    POSES.forEach((pose, row) => {
      FACINGS.forEach((facing, column) => {
        const first = (look * POSES.length + row) * FRAMES_PER_ROW + column * FRAMES_PER_FACING;
        scene.anims.create({
          key: animationKey(look, pose, facing),
          frames: scene.anims.generateFrameNumbers(CHARACTER_TEXTURE, {
            start: first,
            end: first + FRAMES_PER_FACING - 1,
          }),
          frameRate: FRAME_RATES[pose],
          repeat: -1,
        });
      });
    });

    FACINGS.forEach((facing, column) => {
      const hit = look * ACTION_ROWS * FRAMES_PER_ROW + column * FRAMES_PER_FACING;
      scene.anims.create({
        key: oneShotKey(look, 'hit', facing),
        frames: scene.anims.generateFrameNumbers(ACTIONS_TEXTURE, { start: hit, end: hit + FRAMES_PER_FACING - 1 }),
        frameRate: 10,
        repeat: 0,
      });
      const hurt = (look * ACTION_ROWS + 1) * FRAMES_PER_ROW + column * HURT_FRAMES_PER_FACING;
      scene.anims.create({
        key: oneShotKey(look, 'hurt', facing),
        frames: scene.anims.generateFrameNumbers(ACTIONS_TEXTURE, {
          start: hurt,
          end: hurt + HURT_FRAMES_PER_FACING - 1,
        }),
        frameRate: 10,
        repeat: 1,
      });
    });

    for (const pose of SITTING_POSES) {
      const { row, place } = SEATED_START[pose];
      const first = (look * SEATED_ROWS + row) * SEATED_PLACES_PER_ROW + place;
      scene.anims.create({
        key: seatedKey(look, pose),
        frames: scene.anims.generateFrameNumbers(SEATED_TEXTURE, {
          start: first,
          end: first + FRAMES_PER_FACING - 1,
        }),
        frameRate: 6,
        repeat: -1,
      });
    }
  }
}

// A character's position is where its feet are. That makes "lower on the
// screen" the same as "in front", for people and for furniture alike.
export function addCharacter<T extends Phaser.GameObjects.Sprite>(sprite: T, look: number): T {
  sprite.setOrigin(0.5, 1).setScale(CHARACTER_SCALE);
  showPose(sprite, look, 'stand', 'down');
  return sprite;
}

// Safe to call on every frame: an animation that is already playing goes on.
export function showPose(
  sprite: Phaser.GameObjects.Sprite,
  look: number,
  pose: Pose,
  facing: Facing,
): void {
  sprite.anims.play(animationKey(look, pose, facing), true);
}

// The hits and hurts that a character is to play once, on top of standing, in
// order and by the page's clock (performance.now). Each one starts at its own
// time, or when the one before it ends if that is later: a newer one never
// cuts one that plays or waits, so a bonk back shows the whole hit and the
// whole flinch, one after the other, on every screen. A hit faces the one it
// hits when it starts. A flinch faces nobody: the one who is bonked does not
// turn, and flinches the way it faces. At most
// WAITING of them wait for their time to come, with one playing or not. A
// newer one is then left out: for a flinch, the stars still show; for a hit,
// the other one's flinch is still planned from when the hit would have
// landed: after the hits and flinches that wait for that one, or left out
// when two wait already.
//
// A turn of the character (to the one it waves at or bonks) waits for the
// ones planned before it was asked for, and the ones planned after it play
// after it, facing the new way (mark, doneThrough). Every screen gets the
// messages in the same order, so every screen turns a character between the
// same ones, also where a walk that still shows there starts them later.
//
// The pose code that runs on every frame starts each one in its turn and
// shows its pictures (RoomScene.followPlayer, RemotePlayer.update), and not
// Phaser's queue of animations: walking, sitting down, standing up, a welcome
// and a hidden tab must be able to end them all (clear). Its pictures follow
// the page's clock too, one every ONE_SHOT_FRAME_MS: Phaser's own clock runs
// slow in a window without the focus below 60 frames a second, and would cut
// a hit before the fist.
export type FacePoint = { x: number; y: number };
type Planned = { oneShot: OneShot; startsAt: number; started: boolean; faceTo: FacePoint | null; mark: number };
const WAITING = 2;
const ONE_SHOT_FRAME_MS = 100;

export class OneShots {
  private readonly planned: Planned[] = [];
  // Counts every one that was planned, in order: each gets the next number.
  private lastMark = 0;

  // Plans one to start at the time `at`, or when the one planned before it
  // ends, facing faceTo then. Returns when it starts, or null when WAITING
  // wait already and this one is left out. One whose time has come no longer
  // waits, even before a frame has started it: the count goes by the page's
  // clock, so a screen that draws few frames counts as the others do.
  plan(oneShot: OneShot, at: number, faceTo: FacePoint | null = null): number | null {
    const now = performance.now();
    const waiting = this.planned.filter((one) => one.startsAt > now).length;
    if (waiting >= WAITING) return null;
    const last = this.planned[this.planned.length - 1];
    const startsAt = last ? Math.max(at, last.startsAt + ONE_SHOT_MS) : at;
    this.lastMark += 1;
    this.planned.push({ oneShot, startsAt, started: false, faceTo, mark: this.lastMark });
    return startsAt;
  }

  // The number of the last one planned so far, ended or not. A turn that is
  // asked for now waits for that one and for those before it.
  get mark(): number {
    return this.lastMark;
  }

  // True when every one planned up to `mark` has ended or was cleared: a turn
  // asked for at that mark comes now, before the ones planned after it.
  doneThrough(mark: number, now: number): boolean {
    this.dropEnded(now);
    return !this.planned.some((one) => one.mark <= mark);
  }

  // The point that the one starting at this moment faces, if one starts now:
  // the pose code turns the character to it before it plays.
  facingNow(now: number): FacePoint | null {
    this.dropEnded(now);
    const next = this.planned[0];
    return next && !next.started && now >= next.startsAt ? next.faceTo : null;
  }

  // Plays the next step. Returns true while one of them plays, and false when
  // the pose code should show the character as usual: before the first
  // starts, between two, and after the last.
  play(sprite: Phaser.GameObjects.Sprite, look: number, facing: Facing, now: number): boolean {
    this.dropEnded(now);
    const next = this.planned[0];
    if (!next || now < next.startsAt) return false;
    if (!next.started) {
      sprite.anims.play(oneShotKey(look, next.oneShot, facing));
      sprite.anims.pause();
      next.started = true;
    }
    const frames = sprite.anims.currentAnim?.frames ?? [];
    const frame = frames[Math.floor((now - next.startsAt) / ONE_SHOT_FRAME_MS) % Math.max(frames.length, 1)];
    if (frame && frame !== sprite.anims.currentFrame) sprite.anims.setCurrentFrame(frame);
    return true;
  }

  // True when none plays or waits.
  get isEmpty(): boolean {
    return this.planned.length === 0;
  }

  clear(): void {
    this.planned.length = 0;
  }

  private dropEnded(now: number): void {
    while (this.planned.length > 0 && now >= this.planned[0].startsAt + ONE_SHOT_MS) this.planned.shift();
  }
}

// Shows a character on a seat: sitting, or standing and playing a row. The
// sprite's position is then the seat's point: the bottom middle of the
// sitting picture's frame, or of a standing one for a pose that plays. A
// sitting frame is 32 pixels wide where a standing one is 16; Phaser keeps
// the sprite's bottom middle in place when the picture changes.
export function showSeated(sprite: Phaser.GameObjects.Sprite, look: number, pose: SeatPose): void {
  if (isPlayedPose(pose)) {
    const { pose: row, facing } = PLAYED[pose];
    sprite.anims.play(animationKey(look, row, facing), true);
  } else {
    sprite.anims.play(seatedKey(look, pose), true);
  }
}

// The way a character faces after moving by (dx, dy). Sideways wins on a
// diagonal, and a character that did not move keeps the way it faced.
export function facingAfter(dx: number, dy: number, current: Facing): Facing {
  if (dx !== 0 && Math.abs(dx) >= Math.abs(dy)) return dx > 0 ? 'right' : 'left';
  if (dy !== 0) return dy > 0 ? 'down' : 'up';
  return current;
}

// Characters are drawn over the tile layers at depth 0 and 10. The small part
// that grows with y draws whoever stands lower on the screen in front. Each
// row of the foreground is drawn among them, a hair in front of a character
// whose feet stand on the row's lower edge (sortForeground in RoomScene.ts).
export function actorDepth(y: number): number {
  return 20 + y / 1000;
}
