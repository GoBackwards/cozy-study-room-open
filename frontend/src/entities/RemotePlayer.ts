import Phaser from 'phaser';
import type { Player } from '../net/protocol';
import {
  CHARACTER_TEXTURE,
  actorDepth,
  addCharacter,
  facingAfter,
  lookOf,
  OneShots,
  showPose,
  showSeated,
  type Facing,
  type OneShot,
} from './character';
import { NameTag } from './NameTag';
import { sittingTime, tagPointOf, type Station } from './seat';

// A move arrives about every 100 ms. Gliding for a little longer than that
// hides the steps without falling far behind.
const GLIDE_MS = 150;

// A move that arrives a little late must not make a walking character stand
// still for a moment: the walking pose lasts this much longer than the glide.
const WALK_GRACE_MS = 100;

// Positions arrive rounded to whole pixels, so the two parts of a diagonal
// step can differ by about a pixel, now one way and now the other.
const ROUNDING_SLACK = 1.5;

// Further than this is not walking (for example, moves that were held up on
// the way and arrive all at once), so the character jumps there instead of
// sliding across the room. A reconnect never gets here: it is a new player
// with a new id.
const JUMP_DISTANCE = 128;

type Point = { x: number; y: number };

// Another person's character: a sprite and a name tag. While it stands it is
// moved smoothly towards the last position the server reported; while it
// sits it stays on its seat, and the tag says for how long.
export class RemotePlayer {
  // The id the server gave this player: an action at it names it.
  readonly id: string;
  readonly name: string;
  // What the player says it is doing; empty when it says nothing. The scene
  // changes it when the server reports a new text.
  status: string;
  // Whether the player has "do not disturb" on: see setDnd().
  private dndOn = false;
  private readonly sprite: Phaser.GameObjects.Sprite;
  private readonly tag: NameTag;
  private readonly look: number;
  private facing: Facing = 'down';
  // The seat the character sits on, or null while it stands, and when it sat
  // down there, by this page's clock (performance.now).
  private sitsOn: Station | null = null;
  private sitsSince = 0;
  // Where the character turns to, in order: each turn once its walk, and
  // every hit and hurt that was planned before that turn was asked for
  // (OneShots.mark), have ended. See face().
  private readonly turns: (Point & { after: number })[] = [];
  // The hits and hurts to play once: see playOnce().
  private readonly oneShots = new OneShots();

  // The character glides from one point to the other, starting at startedAt.
  private fromX: number;
  private fromY: number;
  private toX: number;
  private toY: number;
  private startedAt: number;

  // seat: where the player sits, if it sits on a seat of this page's map.
  // satAt: when it sat down there, by this page's clock.
  constructor(scene: Phaser.Scene, player: Player, seat: Station | null, satAt: number) {
    this.id = player.id;
    this.name = player.name;
    this.status = player.status;
    this.look = lookOf(player.look, player.name);
    // A plain sprite without a physics body: it goes where the server says.
    this.sprite = addCharacter(scene.add.sprite(player.x, player.y, CHARACTER_TEXTURE), this.look);
    this.tag = new NameTag(scene, player.name);
    this.setDnd(player.dnd);

    this.fromX = player.x;
    this.fromY = player.y;
    this.toX = player.x;
    this.toY = player.y;
    this.startedAt = performance.now();
    if (seat) this.sit(seat, satAt);
    else this.update();
  }

  // The seat the character sits on, or null while it stands.
  get seat(): Station | null {
    return this.sitsOn;
  }

  // When the character sat down, by this page's clock. It means nothing
  // while the character stands.
  get satAt(): number {
    return this.sitsSince;
  }

  // Where the character is drawn now: its seat's point while it sits, and
  // where its feet are while it stands.
  get position(): Point {
    return { x: this.sprite.x, y: this.sprite.y };
  }

  // Where its name is on the screen.
  get nameBounds(): Phaser.Geom.Rectangle {
    return this.tag.nameBounds;
  }

  // Where its whole tag is on the screen: the name, and the time under it
  // while it sits.
  get tagBounds(): Phaser.Geom.Rectangle {
    return this.tag.bounds;
  }

  // Whether the player has "do not disturb" on: nobody can bonk or wave at it.
  get dnd(): boolean {
    return this.dndOn;
  }

  // Switches "do not disturb", with the small moon beside the name.
  setDnd(on: boolean): void {
    this.dndOn = on;
    this.tag.setDnd(on);
  }

  // Sits the character down. Picture, place, name and time are set here and
  // now, not in update(): the message can arrive while the tab is hidden.
  sit(seat: Station, satAt: number): void {
    this.turns.length = 0;
    this.oneShots.clear();
    this.sitsOn = seat;
    this.sitsSince = satAt;
    this.sprite.setPosition(seat.x, seat.y).setDepth(actorDepth(seat.y));
    showSeated(this.sprite, this.look, seat.pose);
    const tagPoint = tagPointOf(seat);
    this.tag.place(tagPoint.x, tagPoint.y);
    this.tag.setTime(sittingTime(performance.now() - satAt));
  }

  // Stands the character up at (x, y), facing the viewer, as on its own
  // screen. Also right for a character that was not shown sitting.
  stand(x: number, y: number): void {
    this.turns.length = 0;
    this.oneShots.clear();
    this.sitsOn = null;
    this.tag.setTime(null);
    this.facing = 'down';
    this.fromX = x;
    this.fromY = y;
    this.toX = x;
    this.toY = y;
    this.startedAt = performance.now();
    this.update();
  }

  moveTo(x: number, y: number): void {
    // A character that sits does not walk, and the server sends no move for
    // it.
    if (this.sitsOn) return;

    const now = performance.now();
    let start = this.positionAt(now);
    if (Phaser.Math.Distance.Between(start.x, start.y, x, y) > JUMP_DISTANCE) {
      start = { x, y };
    }

    // Sideways wins on a diagonal, as on the walker's own screen. Without the
    // slack the character would keep turning in the middle of a diagonal walk.
    const dx = x - start.x;
    const dy = y - start.y;
    const diagonal =
      Math.abs(dx) >= 1 && Math.abs(Math.abs(dx) - Math.abs(dy)) <= ROUNDING_SLACK;
    this.facing = facingAfter(dx, diagonal ? 0 : dy, this.facing);
    this.fromX = start.x;
    this.fromY = start.y;
    this.toX = x;
    this.toY = y;
    this.startedAt = now;
    // It walks on, so a turn, a hit or a hurt that waited for its walk to
    // end is void, and one that plays ends, as on the walker's own screen.
    // A page sends the place where its character came to rest at once
    // (RoomClient.sendMove), so that move comes before any later action at
    // it; only an action that crossed it on the way is lost.
    this.turns.length = 0;
    this.oneShots.clear();
  }

  // Turns a character towards (x, y): to the one it waves at or bonks. The
  // one who is bonked does not turn. A character that sits cannot turn. One
  // that still shows its walk, which lasts a moment after its last move,
  // turns when that ends: on its own screen it stood still already. It turns
  // after the hits and hurts planned before this turn was asked for, and
  // before those planned after it, as on its own screen
  // (RoomScene.turnTowards): every screen gets the messages in the same
  // order, so a flinch faces the same way on every screen, also where the
  // walk started a hit or a hurt later here. Turns that wait keep their
  // order, as on its own screen, which may have done one of them already: a
  // newer one takes the place of the last only where nothing was planned
  // between them. If it moves again first, it does not turn.
  face(x: number, y: number): void {
    if (this.sitsOn) return;
    const after = this.oneShots.mark;
    const last = this.turns[this.turns.length - 1];
    if (last && last.after === after) this.turns.pop();
    this.turns.push({ x, y, after });
    this.update();
  }

  // Plays a hit or a hurt once, after delayMs: a hit facing faceTo then, a
  // flinch (faceTo null) the way the character faces. Not on a character
  // that sits, for the pack has no such pictures. A character that
  // still shows its walk plays it when that ends; a move that comes first
  // ends it (moveTo). One that plays a hit or a hurt already plays this one
  // after it (OneShots). Returns when it starts by this page's clock, or
  // null when it does not play.
  playOnce(oneShot: OneShot, delayMs: number, faceTo: Point | null): number | null {
    const now = performance.now();
    if (this.sitsOn) return null;
    const walkEnds = this.isWalking(now) ? this.startedAt + GLIDE_MS + WALK_GRACE_MS : now;
    const startsAt = this.oneShots.plan(oneShot, Math.max(now + delayMs, walkEnds), faceTo);
    this.update();
    return startsAt;
  }

  // Ends every hit and hurt at once: the tab was hidden. They would
  // otherwise go on when the tab comes back.
  endOneShot(): void {
    if (this.oneShots.isEmpty) return;
    this.oneShots.clear();
    if (!this.sitsOn) showPose(this.sprite, this.look, 'stand', this.facing);
  }

  // Reads the real clock, not the game's frame time. The game loop stops while
  // the tab is hidden, and the real clock does not: a tab that was hidden for
  // minutes shows everyone at their latest position on its first frame.
  update(): void {
    const now = performance.now();
    if (this.sitsOn) {
      // It stays as sit() left it. Only its time goes on.
      this.tag.setTime(sittingTime(now - this.sitsSince));
      return;
    }

    const { x, y } = this.positionAt(now);
    this.sprite.setPosition(x, y).setDepth(actorDepth(y));
    this.tag.place(x, y);

    const walking = this.isWalking(now);
    if (!walking) {
      // A turn comes after the hits and hurts planned before it was asked
      // for, and before those planned after it (face). A hit or a hurt plays
      // once its walk pose has ended, until its own end, a hit facing the
      // one it hits.
      for (;;) {
        const turn = this.turns[0];
        if (!turn || !this.oneShots.doneThrough(turn.after, now)) break;
        this.turns.shift();
        this.facing = facingAfter(turn.x - this.toX, turn.y - this.toY, this.facing);
      }
      const faceTo = this.oneShots.facingNow(now);
      if (faceTo) this.facing = facingAfter(faceTo.x - this.toX, faceTo.y - this.toY, this.facing);
      if (this.oneShots.play(this.sprite, this.look, this.facing, now)) return;
    }
    showPose(this.sprite, this.look, walking ? 'walk' : 'stand', this.facing);
  }

  // Walking while moves keep coming, and standing soon after the last one.
  private isWalking(now: number): boolean {
    const underway = now - this.startedAt < GLIDE_MS + WALK_GRACE_MS;
    const goesSomewhere = this.fromX !== this.toX || this.fromY !== this.toY;
    return underway && goesSomewhere;
  }

  destroy(): void {
    this.sprite.destroy();
    this.tag.destroy();
  }

  private positionAt(now: number): Point {
    const t = Phaser.Math.Clamp((now - this.startedAt) / GLIDE_MS, 0, 1);
    return {
      x: this.fromX + (this.toX - this.fromX) * t,
      y: this.fromY + (this.toY - this.fromY) * t,
    };
  }
}
