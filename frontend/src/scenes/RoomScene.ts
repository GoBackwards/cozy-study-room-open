import Phaser from 'phaser';
import { ActionSign, SIGNS_FRAME, SIGNS_SHEET, SIGNS_TEXTURE, type Sign } from '../entities/ActionSign';
import { DizzyStars } from '../entities/DizzyStars';
import {
  ANIMATED_LIST,
  ANIMATED_LIST_FILE,
  ANIMATED_SHEET,
  ANIMATED_TEXTURE,
  createAnimatedThings,
  type AnimatedThing,
} from '../entities/animated';
import {
  ACTIONS_SHEET,
  ACTIONS_TEXTURE,
  CHARACTER_FRAME,
  CHARACTER_SHEET,
  CHARACTER_TEXTURE,
  SEATED_FRAME,
  SEATED_SHEET,
  SEATED_TEXTURE,
  actorDepth,
  addCharacter,
  createCharacterAnimations,
  facingAfter,
  isSeatPose,
  lookOf,
  OneShots,
  showPose,
  showSeated,
  type Facing,
  type FacePoint,
  type OneShot,
} from '../entities/character';
import { NameTag } from '../entities/NameTag';
import { RemotePlayer } from '../entities/RemotePlayer';
import { activityOn, isSeatKind, sittingTime, tagPointOf, type Station } from '../entities/seat';
import { StatusBubble } from '../entities/StatusBubble';
import type { Player } from '../net/protocol';
import type { RoomClient, RoomEvent, RoomConnection } from '../net/RoomClient';
import { DEFAULT_TIMING } from '../net/RoomClient';
import type { BoardPanel } from '../ui/BoardPanel';
import type { PeopleList, PersonLine } from '../ui/PeopleList';
import type { StatusField } from '../ui/StatusField';
import { onLanguageChange, words } from '../words';

// The map is drawn at twice the size of its 16-pixel tiles.
const TILE_SCALE = 2;
const WALK_SPEED = 180; // pixels per second

// What collides is only a character's feet: a box this big, in the pixels of
// the character sheet, at the bottom of the picture.
const FEET_WIDTH = 10;
const FEET_HEIGHT = 8;

// You can sit down on a seat whose point is less than this far from your
// character's position, in the map's pixels. The same number as in
// art/pack.py, which checks that every seat can be reached.
const REACH = 24;

// From a seat's point up to the hint: above the head of whoever sits there,
// at the height of a name (OFFSET_Y in NameTag.ts; at a computer and on a
// treadmill both stand higher, see tagPointOf in seat.ts). Where the hint would cover your own
// name, it stands this far above the name instead.
const HINT_OFFSET_Y = -54;
const HINT_GAP = 2;

// F looks at the people within this distance, with a status text or
// without one, in screen pixels: three and a half tiles. Measured from where each character
// is drawn, the feet or the seat, it reaches everyone at your study table
// from your seat (64 pixels beside you, 84 across, 106 diagonally across),
// the next computer in your row (96), the other place of your sofa (60, or 64
// on the sofa that is seen from the back), the lower bean bag from the two
// upper ones (91 and 82), and in the gym the next machine (64, or 48 from the
// second treadmill to the first bag) and from the bench the first treadmill
// (93). It does not reach the other row of computers (128), the sofa across
// the low table (200), the bean bag across the rug (116) or the machine after
// the next one in the gym (112.07: they stand three and a half tiles apart,
// and a fraction of a pixel decides).
const LOOK_REACH = 112;
// The bubble goes when its person is further away than this: a little more
// than LOOK_REACH, so that it does not flicker at the edge of the reach.
const LOOK_LET_GO = 136;

// An open whiteboard shuts when your character is further than this from
// the floor from which the board is read (the map's layer Board), in the
// map's pixels: a tile, so that a step over the edge does not shut it.
const BOARD_LET_GO = 16;

// While you have "do not disturb" on, and while a wait runs that an older
// server named, the hint of the actions, "B H" ("H" on a seat), is this
// faint.
const WAITING_ALPHA = 0.4;

// A bonk: the hit lands on its fourth frame, 300 ms after it starts, and the
// other person flinches and gets the stars then.
const HIT_LANDS_MS = 300;

// From where a character is drawn, its feet or its seat's point, up to the
// middle of the stars that circle its head after a bonk, standing or
// sitting: between the tops of the heads of the tallest character (52 screen
// pixels) and the shortest (46), 4 pixels into the hair of the one and 2
// above the head of the other.
const DIZZY_Y = -48;

// How many people a room holds: MAX_PLAYERS in backend/app/rooms.py. The
// server sends no such number, so the label of a full room takes it from
// here.
const ROOM_SIZE = 8;

// The dark colour around the room, taken from the tile sheet.
const OUTSIDE_COLOUR = '#3a3a50';

// How much a row of the foreground lies in front of a character whose feet
// stand on the row's lower edge: a tenth of a screen pixel, in actorDepth's
// units. The coffee machine then hides the feet of someone who stands right
// against the counter.
const FOREGROUND_AHEAD = 0.0001;

type Rectangle = { x: number; y: number; width: number; height: number };

// A character in the room: yours, which is a sprite, or someone else's.
type Person = RemotePlayer | Phaser.GameObjects.Sprite;

// The whiteboard as the map has it: its name, the floor from which it is
// read, and where its picture hangs on the wall, both in screen pixels.
type Whiteboard = { name: string; reach: Phaser.Geom.Rectangle; picture: Phaser.Geom.Rectangle };

// The room: the map, your character, everyone else's, and a label that says
// how the connection is doing. The scene never touches the WebSocket: it
// tells the RoomClient where you are, and reacts to the events it gets back.
// It also tells the list beside the room who is here and what they do.
// And it opens and shuts the whiteboard's panel, and hands it the room's
// notes: see pressedR() and tellBoard().
export class RoomScene extends Phaser.Scene {
  private readonly client: RoomClient;
  private readonly playerName: string;
  private readonly people: PeopleList;
  private readonly board: BoardPanel;
  private readonly statusField: StatusField;
  // Which of the characters yours is. Until the first welcome: the one you
  // chose, or the one that your name gives. From every welcome on: the one
  // that the server has for you, which is what everyone else is told
  // (showLook).
  private look: number;

  private player!: Phaser.Physics.Arcade.Sprite;
  private playerTag!: NameTag;
  private connectionLabel!: Phaser.GameObjects.Text;
  private facing: Facing = 'down';
  private wasd!: {
    W: Phaser.Input.Keyboard.Key;
    A: Phaser.Input.Keyboard.Key;
    S: Phaser.Input.Keyboard.Key;
    D: Phaser.Input.Keyboard.Key;
  };
  // The movement keys that went down while you typed, your status text or a
  // note for the whiteboard (typing). Such a key is a letter until it is let
  // go: see walk().
  private readonly typedKeys = new Set<Phaser.Input.Keyboard.Key>();

  private stations: Station[] = [];
  // The fire, the fish tank, the monitors and the rest: see showAnimated().
  private animatedThings: AnimatedThing[] = [];
  private hint!: Phaser.GameObjects.Text;
  // F: the hint above the person the next F would show, the bubble with a
  // person's status text, and whom the bubble shows (null while it is shut).
  private lookHint!: Phaser.GameObjects.Text;
  private bubble!: StatusBubble;
  private lookedAt: RemotePlayer | null = null;
  // B and H: the hint above the person they would reach. The signs over
  // people, one per person: your own character is the key of yours.
  private actHint!: Phaser.GameObjects.Text;
  // For each person, the upper edge of the hints that stand over them, as
  // followLook() placed them on this frame: a sign over that person stands
  // above. Hints that were moved up off your own name stand over you, and so
  // does the hint of E when placeHint() moved it there (hintOverYou).
  private readonly hintTops = new Map<Person, number>();
  private hintOverYou = false;
  // The whiteboard on the wall (readWhiteboard), and the hint of R, which
  // stands over it while your character stands where the board is read: see
  // followBoard(). Like the hint of E, it stands over you where it was moved
  // up off your own name (boardHintOverYou).
  private whiteboard!: Whiteboard;
  private boardHint!: Phaser.GameObjects.Text;
  private boardHintOverYou = false;
  // Whether the board's picture with notes shows, as showAnimated() left it.
  private notesShown = false;
  // The wait after an action that the server's welcome named, and when
  // your last action came back, by performance.now: see waitsToAct(). Only
  // a server from before the wait was taken out names one (5 seconds); with
  // every other server this is 0.
  private actWaitMs = 0;
  private actedAt = -Infinity;
  private readonly signs = new Map<Person, ActionSign>();
  // The stars that circle over a bonked person's head, one set per person:
  // see showDizzy().
  private readonly dizzy = new Map<Person, DizzyStars>();
  // The seat your character sits on, when it sat down there (by the clock
  // performance.now), and the place where it stood before.
  private seat: Station | null = null;
  private satAt = 0;
  private stoodAt = { x: 0, y: 0 };
  // True from the moment the character stands up, or the tab hides, until
  // physics has made its next step: see followPlayer().
  private justStood = false;
  // Whether your character really moved in the last physics step, as the
  // pose shows it: held against a wall it stands, as on the other screens.
  private movedLastStep = false;
  // The hits and hurts that your character plays once: see playOnceFor().
  private readonly oneShots = new OneShots();
  // Where your character turns to, in order: each turn once every hit and
  // hurt that was planned before it was asked for has ended (OneShots.mark),
  // and before those planned after it. See turnTowards().
  private readonly pendingTurns: (FacePoint & { after: number })[] = [];

  // Everyone else in the room, by player id.
  private readonly others = new Map<string, RemotePlayer>();
  private connection: RoomConnection = { state: 'connecting', attempt: 1 };
  private everConnected = false;
  // Your own status text, as the server keeps it.
  private status = '';
  // Whether you have "do not disturb" on: as this page starts it, the same
  // value that its join carries, and from every welcome on as the server
  // keeps it. So your line and your moon show it from the first frame.
  private dnd: boolean;

  constructor(
    client: RoomClient,
    playerName: string,
    dnd: boolean,
    look: number | null,
    people: PeopleList,
    statusField: StatusField,
    board: BoardPanel,
  ) {
    super('room');
    this.client = client;
    this.playerName = playerName;
    this.dnd = dnd;
    this.people = people;
    this.board = board;
    this.statusField = statusField;
    this.look = lookOf(look, playerName);
  }

  preload(): void {
    // art/pack.py writes these eight files.
    this.load.image('study-room', '/tilesets/study_room.png');
    this.load.spritesheet(CHARACTER_TEXTURE, CHARACTER_SHEET, CHARACTER_FRAME);
    this.load.spritesheet(SEATED_TEXTURE, SEATED_SHEET, SEATED_FRAME);
    this.load.spritesheet(ACTIONS_TEXTURE, ACTIONS_SHEET, CHARACTER_FRAME);
    this.load.spritesheet(SIGNS_TEXTURE, SIGNS_SHEET, SIGNS_FRAME);
    this.load.image(ANIMATED_TEXTURE, ANIMATED_SHEET);
    this.load.json(ANIMATED_LIST, ANIMATED_LIST_FILE);
    this.load.tilemapTiledJSON('study-room-map', '/maps/study_room.tmj');
  }

  create(): void {
    const map = this.make.tilemap({ key: 'study-room-map' });
    this.createTileLayers(map);
    this.animatedThings = createAnimatedThings(this, map, TILE_SCALE);
    this.whiteboard = readWhiteboard(map, this.animatedThings);
    // Nobody sits yet: what always plays starts, and the rest show their rest picture.
    this.showAnimated();
    createCharacterAnimations(this);
    this.createPlayer(map);
    this.createCollisionBodies(map);
    this.stations = readStations(map);

    const worldWidth = map.widthInPixels * TILE_SCALE;
    const worldHeight = map.heightInPixels * TILE_SCALE;
    this.physics.world.setBounds(0, 0, worldWidth, worldHeight);
    this.cameras.main.setBackgroundColor(OUTSIDE_COLOUR);
    // The room is exactly one screen, so the camera stays where it is. A
    // bigger map would scroll with your character.
    this.cameras.main.setBounds(0, 0, worldWidth, worldHeight);
    this.cameras.main.startFollow(this.player, true, 0.1, 0.1);

    // Without capture. With it, Phaser calls preventDefault on these letters
    // for the whole window, and they can no longer be typed into any HTML
    // field.
    this.wasd = this.input.keyboard!.addKeys('W,A,S,D', false) as typeof this.wasd;

    // E asks for the seat next to your character, and stands the character up
    // again. A new press of a movement key stands it up too. These are
    // presses, not "is the key down": a key that was already held when the
    // character sat down must not stand it up at once.
    // While you type, your status text or a note for the whiteboard, these
    // keys are letters and nothing else (typing). Held with Ctrl, Alt or
    // Meta, they are the browser's: Ctrl+F finds in the page.
    const unlessTyping = (run: () => void) =>
      onFirstReport((event) => {
        if (!this.typing && !event.ctrlKey && !event.altKey && !event.metaKey) run();
      });
    this.input.keyboard!.addKey('E', false).on('down', unlessTyping(() => this.pressedE()));
    // F shows the status text of a person next to you (pressedF).
    this.input.keyboard!.addKey('F', false).on('down', unlessTyping(() => this.pressedF()));
    // B bonks the person next to you, but not from a seat, and H waves at
    // them, or at the whole room (act).
    this.input.keyboard!.addKey('B', false).on('down', unlessTyping(() => this.act('bonk')));
    this.input.keyboard!.addKey('H', false).on('down', unlessTyping(() => this.act('wave')));
    // R opens the whiteboard in front of your character, and shuts it again
    // (pressedR). A press on the room with the mouse, or with a finger, does
    // the same on the board's picture, and shuts the board anywhere else
    // (pressedRoom).
    this.input.keyboard!.addKey('R', false).on('down', unlessTyping(() => this.pressedR()));
    this.input.on(Phaser.Input.Events.POINTER_DOWN, this.pressedRoom, this);
    for (const key of Object.values(this.wasd)) {
      key.on('down', unlessTyping(() => this.standUp()));
      // For walk(): whether this press began while you typed.
      key.on(
        'down',
        onFirstReport(() => {
          if (this.typing) this.typedKeys.add(key);
          else this.typedKeys.delete(key);
        }),
      );
      key.on(
        'up',
        onFirstReport(() => this.typedKeys.delete(key)),
      );
    }

    // followPlayer() must know when physics has made a step.
    this.physics.world.on(Phaser.Physics.Arcade.Events.WORLD_STEP, () => {
      this.justStood = false;
    });

    // Shown above the seat that E would take: only the key, so that it stays
    // small. Depth 41 is above the names, and placeHint() keeps it off your
    // own name.
    this.hint = this.add
      .text(0, 0, 'E', {
        color: '#ffcf5a',
        fontSize: '12px',
        backgroundColor: '#000000cc',
        padding: { x: 5, y: 2 },
      })
      .setOrigin(0.5, 1)
      .setDepth(41)
      .setVisible(false);
    // The same, with R, over the whiteboard while your character stands
    // where the board is read. followBoard() keeps it off your own name.
    this.boardHint = this.add
      .text(0, 0, 'R', {
        color: '#ffcf5a',
        fontSize: '12px',
        backgroundColor: '#000000cc',
        padding: { x: 5, y: 2 },
      })
      .setOrigin(0.5, 1)
      .setDepth(41)
      .setVisible(false);
    // The same, with F, above the name of the person that the next F would
    // show. Depth 102 is above the bubble, which can lie over that person;
    // the bubble's own person gets its hints on top of the bubble instead
    // (placeHints).
    this.lookHint = this.add
      .text(0, 0, 'F', {
        color: '#ffcf5a',
        fontSize: '12px',
        backgroundColor: '#000000cc',
        padding: { x: 5, y: 2 },
      })
      .setOrigin(0.5, 1)
      .setDepth(102)
      .setVisible(false);
    // The same again, with B and H (only H while you sit: followLook), above
    // the person that they would reach.
    this.actHint = this.add
      .text(0, 0, 'B H', {
        color: '#ffcf5a',
        fontSize: '12px',
        backgroundColor: '#000000cc',
        padding: { x: 5, y: 2 },
      })
      .setOrigin(0.5, 1)
      .setDepth(102)
      .setVisible(false);
    this.bubble = new StatusBubble(this);
    // A sign, the stars, a hit or a hurt that shows when the tab is hidden
    // goes at once. Phaser stops there, and it would go on when the tab
    // comes back.
    this.game.events.on(Phaser.Core.Events.HIDDEN, this.endActions, this);
    this.events.once(Phaser.Scenes.Events.SHUTDOWN, () => {
      this.game.events.off(Phaser.Core.Events.HIDDEN, this.endActions, this);
    });

    // Fixed to the top-left corner of the screen, above everything but an
    // open status bubble (101), the hints "F" and "B H" (102), the signs of a
    // wave and the stars of a bonk (103). The map leaves its top row empty for
    // it.
    this.connectionLabel = this.add
      .text(8, 4, this.connectionText(), {
        color: '#ffffff',
        fontSize: '14px',
        backgroundColor: '#000000aa',
        padding: { x: 6, y: 4 },
      })
      .setScrollFactor(0)
      .setDepth(100);

    const stopListening = this.client.subscribe((event) => this.handleRoomEvent(event));
    this.events.once(Phaser.Scenes.Events.SHUTDOWN, stopListening);
    this.events.once(Phaser.Scenes.Events.DESTROY, stopListening);
    // The page can change its language at any moment, without a reload.
    const stopWords = onLanguageChange(() => this.drawWords());
    this.events.once(Phaser.Scenes.Events.SHUTDOWN, stopWords);
    this.events.once(Phaser.Scenes.Events.DESTROY, stopWords);

    // Arcade physics moves your character after update() has run. Whatever
    // must sit exactly on it is placed after that.
    this.events.on(Phaser.Scenes.Events.POST_UPDATE, this.followPlayer, this);
    // After followPlayer: everyone stands where they are drawn by then.
    this.events.on(Phaser.Scenes.Events.POST_UPDATE, this.followLook, this);

    // The last line, so that no event can arrive before the scene listens.
    this.client.connect(this.player.x, this.player.y);
  }

  update(): void {
    this.walk();
    for (const other of this.others.values()) other.update();
    // For the times, which go on by themselves.
    this.showPeople();
  }

  private followPlayer(): void {
    // A character that sits stays as sitDown() left it: its picture, its
    // name, and the position the client knows, which is where it stood. Only
    // its time goes on.
    if (this.seat) {
      this.playerTag.setTime(sittingTime(performance.now() - this.satAt));
      return;
    }

    // Pose and facing follow what the character really did in the last
    // physics step, not the keys: held against a wall it stands still, and
    // sliding along one it faces the way it slides. Everyone else sees the
    // same, because their screens work it out from the positions they
    // receive. The rounding drops the dust Arcade leaves on a body that is
    // pushed against a wall.
    //
    // A character that has just stood up did not move. Its body still holds
    // the movement from before it sat down until physics makes its next
    // step, and a screen faster than 60 Hz draws frames before that. The
    // same goes for a walk that a hidden tab cut short (endActions).
    const body = this.player.body as Phaser.Physics.Arcade.Body;
    const dx = this.justStood ? 0 : Math.sign(Math.round(body.deltaXFinal()));
    const dy = this.justStood ? 0 : Math.sign(Math.round(body.deltaYFinal()));
    const moved = dx !== 0 || dy !== 0;
    this.movedLastStep = moved;
    this.facing = facingAfter(dx, dy, this.facing);
    // A walk ends every hit and hurt, and a turn that waits for them.
    // Otherwise each plays on until its end, a hit facing the one it hits,
    // and a turn comes after the ones planned before it and before the ones
    // planned after it (turnTowards).
    if (moved) {
      this.oneShots.clear();
      this.pendingTurns.length = 0;
    }
    const now = performance.now();
    this.doDueTurns(now);
    const faceTo = this.oneShots.facingNow(now);
    if (faceTo) this.facing = facingAfter(faceTo.x - this.player.x, faceTo.y - this.player.y, this.facing);
    if (!this.oneShots.play(this.player, this.look, this.facing, now)) {
      showPose(this.player, this.look, moved ? 'walk' : 'stand', this.facing);
    }

    this.player.setDepth(actorDepth(this.player.y));
    this.playerTag.place(this.player.x, this.player.y);

    // Every frame: the client itself decides how often a move really goes out.
    this.client.sendMove(this.player.x, this.player.y, !moved);

    const station = this.stationInReach();
    if (station) this.placeHint(station);
    this.hint.setVisible(station !== null);
  }

  // --- Building the room ------------------------------------------------------

  private createTileLayers(map: Phaser.Tilemaps.Tilemap): void {
    // First the tileset's name in the map file, then the key it was loaded under.
    const tileset = map.addTilesetImage('study-room', 'study-room');
    if (!tileset) throw new Error('Tileset not found in tilemap');

    const groundLayer = map.createLayer('Ground', tileset, 0, 0);
    const structuresLayer = map.createLayer('StructuresBelowActors', tileset, 0, 0);
    const foregroundLayer = map.createLayer('ForegroundAboveActors', tileset, 0, 0);
    if (!groundLayer || !structuresLayer || !foregroundLayer) {
      throw new Error('Required tilemap layer is missing');
    }

    // Characters are drawn over the structures (depth 10): see actorDepth.
    groundLayer.setScale(TILE_SCALE).setDepth(0);
    structuresLayer.setScale(TILE_SCALE).setDepth(10);
    this.sortForeground(map, tileset, foregroundLayer);
  }

  // The foreground holds the parts of the furniture that hide whoever is
  // behind them: the back of an office chair over the person who sits on it,
  // the upper row of the sofa that is seen from the back, the coffee machine
  // over the feet of someone behind the counter. Each row of it is drawn as a
  // character whose feet stand on the row's lower edge would be, and a hair
  // in front of one: it covers whoever stands behind it or exactly on that
  // edge, and a person who stands in front of it is drawn over it. So the
  // floor right below such a part can be walked on.
  private sortForeground(
    map: Phaser.Tilemaps.Tilemap,
    tileset: Phaser.Tilemaps.Tileset,
    foreground: Phaser.Tilemaps.TilemapLayer | Phaser.Tilemaps.TilemapGPULayer,
  ): void {
    // First every row's tiles, then the one layer goes, then a layer for each
    // row: so the map's own list of layers, and the layer it counts as its
    // current one, stay right.
    const rows: { row: number; tiles: { index: number; x: number }[] }[] = [];
    for (let row = 0; row < map.height; row++) {
      const tiles = map.getTilesWithin(0, row, map.width, 1, { isNotEmpty: true }, 'ForegroundAboveActors') ?? [];
      if (tiles.length > 0) rows.push({ row, tiles: tiles.map((tile) => ({ index: tile.index, x: tile.x })) });
    }
    foreground.destroy();
    for (const { row, tiles } of rows) {
      const layer = map.createBlankLayer(`ForegroundAboveActors row ${row}`, tileset, 0, 0);
      if (!layer) throw new Error(`Could not make the foreground's row ${row}`);
      for (const tile of tiles) layer.putTileAt(tile.index, tile.x, row);
      const lowerEdge = (row + 1) * map.tileHeight * TILE_SCALE;
      layer.setScale(TILE_SCALE).setDepth(actorDepth(lowerEdge) + FOREGROUND_AHEAD);
    }
  }

  private createPlayer(map: Phaser.Tilemaps.Tilemap): void {
    // Somewhere in the rectangle of the map's "Spawn" layer: a little random,
    // so that newcomers do not stand exactly on top of each other. The map
    // keeps that rectangle free of furniture, and the whole feet box lands
    // inside it: a character that started inside something solid could walk
    // straight through it.
    const spawnLayer = map.getObjectLayer('Spawn');
    if (!spawnLayer || spawnLayer.objects.length === 0) {
      throw new Error('Spawn object layer is missing or empty');
    }
    const spawn = rectangleOf(spawnLayer.objects[0]);
    const left = Math.ceil(spawn.x) + FEET_WIDTH / 2;
    const right = Math.floor(spawn.x + spawn.width) - FEET_WIDTH / 2;
    const top = Math.ceil(spawn.y) + FEET_HEIGHT;
    const bottom = Math.floor(spawn.y + spawn.height);
    if (left > right || top > bottom) {
      throw new Error('The Spawn rectangle in the map is too small for a character');
    }
    const x = Phaser.Math.Between(left, right) * TILE_SCALE;
    const y = Phaser.Math.Between(top, bottom) * TILE_SCALE;

    // The body is only the feet. The rest of the picture can then overlap a
    // wall or a desk that the character stands in front of.
    this.player = addCharacter(this.physics.add.sprite(x, y, CHARACTER_TEXTURE), this.look)
      .setDepth(actorDepth(y))
      .setBodySize(FEET_WIDTH, FEET_HEIGHT, false)
      .setOffset(
        (CHARACTER_FRAME.frameWidth - FEET_WIDTH) / 2,
        CHARACTER_FRAME.frameHeight - FEET_HEIGHT,
      )
      .setCollideWorldBounds(true);

    this.playerTag = new NameTag(this, this.playerName);
    this.playerTag.place(x, y);
    this.playerTag.setDnd(this.dnd);
  }

  // Turns every rectangle of the map's "Collision" layer into a wall.
  private createCollisionBodies(map: Phaser.Tilemaps.Tilemap): void {
    const collisionLayer = map.getObjectLayer('Collision');
    if (!collisionLayer || collisionLayer.objects.length === 0) {
      throw new Error('Collision object layer is missing or empty');
    }

    const collisionBodies = this.physics.add.staticGroup();

    for (const object of collisionLayer.objects) {
      const { x, y, width, height } = rectangleOf(object);

      // Tiled gives the top-left corner; a zone is placed by its centre.
      const scaledWidth = width * TILE_SCALE;
      const scaledHeight = height * TILE_SCALE;
      const centerX = x * TILE_SCALE + scaledWidth / 2;
      const centerY = y * TILE_SCALE + scaledHeight / 2;
      collisionBodies.add(this.add.zone(centerX, centerY, scaledWidth, scaledHeight));
    }

    this.physics.add.collider(this.player, collisionBodies);
  }

  // --- Your own character -----------------------------------------------------

  // True while you type: your status text in the field beside the room, or
  // a note in the whiteboard's own field. The room's keys are letters then,
  // and nothing else.
  private get typing(): boolean {
    return this.statusField.hasFocus || this.board.hasFocus;
  }

  private walk(): void {
    if (this.seat) return;

    let velocityX = 0;
    let velocityY = 0;
    // While you type your status text, or a note for the whiteboard, the
    // character stands still: Phaser hears every key of the window, also the
    // letters that go into a field.
    // A key that went down while you typed stays a letter until it is let
    // go: a fast typist presses Enter before the last letter is up.
    const walks = (key: Phaser.Input.Keyboard.Key): boolean =>
      key.isDown && !this.typedKeys.has(key);
    if (!this.typing) {
      if (walks(this.wasd.A)) velocityX -= WALK_SPEED;
      if (walks(this.wasd.D)) velocityX += WALK_SPEED;
      if (walks(this.wasd.W)) velocityY -= WALK_SPEED;
      if (walks(this.wasd.S)) velocityY += WALK_SPEED;
    }

    // Without this, walking diagonally would be faster than walking straight.
    if (velocityX !== 0 && velocityY !== 0) {
      velocityX *= Math.SQRT1_2;
      velocityY *= Math.SQRT1_2;
    }

    // The pose follows in followPlayer(), once physics has moved the body.
    this.player.setVelocity(velocityX, velocityY);
  }

  // --- Sitting ------------------------------------------------------------------

  private pressedE(): void {
    if (this.seat) {
      this.standUp();
      return;
    }
    // Who sits where is the server's to decide. The character sits down when
    // the answer arrives: see takeSeat(). Until then nothing changes.
    const station = this.stationInReach();
    if (station) this.client.sendSit(station.name);
  }

  // The seat that E would ask for: the nearest one within reach that nobody
  // has, or null. Where two are equally near, the one that comes first in
  // the map's layer counts. Without a connection there is nobody to ask, so
  // there is no such seat.
  private stationInReach(): Station | null {
    if (this.connection.state !== 'connected') return null;

    const taken = new Set<Station | null>();
    for (const other of this.others.values()) taken.add(other.seat);

    let nearest: Station | null = null;
    let nearestDistance = REACH * TILE_SCALE;
    for (const station of this.stations) {
      if (taken.has(station)) continue;
      const distance = Phaser.Math.Distance.Between(
        this.player.x,
        this.player.y,
        station.x,
        station.y,
      );
      if (distance < nearestDistance) {
        nearest = station;
        nearestDistance = distance;
      }
    }
    return nearest;
  }

  // Puts the hint above a seat, at the height of a name. Where it would
  // cover your own name there, or the moon beside it, it goes on top of them.
  // The hint shows only while you stand, when your tag has no time under the
  // name.
  private placeHint(station: Station): void {
    const tagPoint = tagPointOf(station);
    this.hint.setPosition(tagPoint.x, tagPoint.y + HINT_OFFSET_Y);
    const yours = this.playerTag.bounds;
    this.hintOverYou = Phaser.Geom.Intersects.RectangleToRectangle(this.hint.getBounds(), yours);
    if (this.hintOverYou) this.hint.setY(yours.top - HINT_GAP);
  }

  // F shows the status text of the person F would look at, in a bubble above
  // their name, on your screen only, or "no status" for someone who has none.
  // With the bubble open, F shows the next person in reach, and after the last
  // one it shuts the bubble. While it is open, B and H reach its person.
  private pressedF(): void {
    const person = this.nextToLookAt();
    if (!person) {
      this.shutBubble();
      return;
    }
    this.lookedAt = person;
    const name = person.nameBounds;
    this.bubble.show(person.status, name.centerX, name.top);
  }

  // The person the next F shows, or null. Of everyone within LOOK_REACH, with
  // a status text or without one, nearest first, that is the one after the
  // person the bubble shows; while the bubble is shut, or its person is out
  // of reach, the nearest one. After the last one it is null, and F shuts the
  // bubble. Without a connection nobody is there for sure.
  private nextToLookAt(): RemotePlayer | null {
    if (this.connection.state !== 'connected') return null;

    const inReach: { person: RemotePlayer; distance: number }[] = [];
    for (const other of this.others.values()) {
      const distance = this.distanceTo(other);
      if (distance < LOOK_REACH) inReach.push({ person: other, distance });
    }
    // Where two are equally far, the one who came first counts first.
    inReach.sort((a, b) => a.distance - b.distance);
    const at = inReach.findIndex(({ person }) => person === this.lookedAt);
    return inReach[at + 1]?.person ?? null;
  }

  // How far another character is drawn from yours: on its seat while it sits
  // (the position the client knows is where yours stood up from), and at
  // its feet otherwise.
  private distanceTo(other: RemotePlayer): number {
    const here = this.seat ?? this.player;
    const there = other.position;
    return Phaser.Math.Distance.Between(here.x, here.y, there.x, there.y);
  }

  // On every frame: the bubble stays on its person (keepBubble), the hints
  // show whom the next F would show and whom B and H would reach, and the
  // signs stay over their people. Where both hints mark one person they stand
  // side by side, F first. The "B H" is faint while you have "do not
  // disturb" on, and while a wait runs that an older server named
  // (waitsToAct), and it shows nowhere while the bubble is open on someone
  // who has "do not disturb" on. While you sit it says only "H": someone
  // who sits cannot bonk.
  private followLook(): void {
    this.keepBubble();

    this.hintTops.clear();
    if (this.hint.visible && this.hintOverYou) this.hintTops.set(this.player, this.hint.getBounds().top);
    // The whiteboard's hint, before the signs are placed: it can stand over
    // you too.
    this.followBoard();
    const lookAt = this.nextToLookAt();
    const actAt = this.actionTarget();
    this.actHint.setText(this.seat ? 'H' : 'B H');
    this.actHint.setAlpha(this.waitsToAct() || this.dnd ? WAITING_ALPHA : 1);
    if (lookAt && lookAt === actAt) {
      this.placeHints(lookAt, [this.lookHint, this.actHint]);
    } else {
      this.placeHints(lookAt, [this.lookHint]);
      this.placeHints(actAt, [this.actHint]);
    }

    for (const [person, sign] of this.signs) {
      if (sign.isShown) sign.place(this.positionOf(person).x, this.signTopFor(person));
    }
    for (const [person, stars] of this.dizzy) {
      const at = this.positionOf(person);
      stars.place(at.x, at.y + DIZZY_Y);
    }
  }

  // Where a sign over a person stands: above everything that stands over
  // that person, the name, the hints and an open status bubble, so that it
  // covers none of them. Those keep their places, and the sign is gone again
  // soon. It is not lifted above the hints over someone else, which it can
  // lie on where people stand close: it would stand far from its own person
  // then, and read as the other one's (the guide, section 8, 2026-11-22).
  private signTopFor(person: Person): number {
    let top = Math.min(this.nameBoundsOf(person).top, this.hintTops.get(person) ?? Infinity);
    if (person === this.lookedAt && this.bubble.isShown) top = Math.min(top, this.bubble.top);
    return top;
  }

  // Puts hints side by side over a person, or hides them for nobody: above
  // the name, or on top of the person's status bubble while it is open, so
  // that they cover none of its text. Where the room above the bubble is
  // taken, they stand beside it, level with its lower edge, on the right
  // where that place is free and inside the room, else on the left: under the
  // top wall, and where they would lie on a name tag there, yours or anyone
  // else's, or on the other hint. That is the case at a study table or a side
  // sofa, where a bubble on the lower person reaches up to the upper one.
  // Like the hint of E they keep off your own name and time: where one would
  // still cover them, they all stand above them instead, and stand over you
  // then.
  private placeHints(person: RemotePlayer | null, hints: Phaser.GameObjects.Text[]): void {
    if (!person) {
      for (const hint of hints) hint.setVisible(false);
      return;
    }
    const name = person.nameBounds;
    const width = hints.reduce((sum, hint) => sum + hint.width, 0) + HINT_GAP * (hints.length - 1);
    const height = Math.max(...hints.map((hint) => hint.height));
    const onBubble = person === this.lookedAt && this.bubble.isShown;
    let left = name.centerX - width / 2;
    let bottom = (onBubble ? this.bubble.top : name.top) - HINT_GAP;
    if (onBubble) {
      const taken = this.takenAround(person, hints);
      const free = (x: number, y: number): boolean => {
        const spot = new Phaser.Geom.Rectangle(x, y - height, width, height);
        return !taken.some((rect) => Phaser.Geom.Intersects.RectangleToRectangle(spot, rect));
      };
      if (bottom - height < 0 || !free(left, bottom)) {
        const box = this.bubble.box;
        const roomWidth = this.physics.world.bounds.width;
        const right = box.right + HINT_GAP;
        const leftSide = box.left - HINT_GAP - width;
        const rightFits = right + width <= roomWidth;
        const leftFits = leftSide >= 0;
        left = rightFits && (free(right, box.bottom) || !leftFits || !free(leftSide, box.bottom)) ? right : leftSide;
        bottom = box.bottom;
      }
    }
    for (const hint of hints) {
      hint.setPosition(left + hint.width / 2, bottom).setVisible(true);
      left += hint.width + HINT_GAP;
    }
    let over: Person = person;
    const yours = this.playerTag.bounds;
    if (hints.some((hint) => Phaser.Geom.Intersects.RectangleToRectangle(hint.getBounds(), yours))) {
      for (const hint of hints) hint.setY(yours.top - HINT_GAP);
      over = this.player;
    }
    const top = Math.min(...hints.map((hint) => hint.getBounds().top));
    this.hintTops.set(over, Math.min(this.hintTops.get(over) ?? Infinity, top));
  }

  // What hints on a person's bubble must not cover: your own name tag,
  // everyone else's but that person's, and a hint that is not one of them.
  private takenAround(person: RemotePlayer, hints: Phaser.GameObjects.Text[]): Phaser.Geom.Rectangle[] {
    const taken = [this.playerTag.bounds];
    for (const other of this.others.values()) if (other !== person) taken.push(other.tagBounds);
    for (const hint of [this.lookHint, this.actHint]) {
      if (hint.visible && !hints.includes(hint)) taken.push(hint.getBounds());
    }
    return taken;
  }

  // The bubble stays on its person with the person's text as it is now, also
  // when the text goes empty, and goes when that person is further away than
  // LOOK_LET_GO: with a short pop, or at once.
  private keepBubble(atOnce = false): void {
    const person = this.lookedAt;
    if (!person) return;
    if (this.distanceTo(person) > LOOK_LET_GO) {
      this.shutBubble(atOnce);
      return;
    }
    const name = person.nameBounds;
    this.bubble.follow(person.status, name.centerX, name.top);
  }

  // Shuts the bubble with a short pop, or at once: for a person who has left
  // the room, whose character is gone with the bubble's place.
  private shutBubble(atOnce = false): void {
    this.bubble.hide(atOnce);
    this.lookedAt = null;
  }

  // --- The whiteboard -----------------------------------------------------------

  // R opens the whiteboard while your character stands on the floor in front
  // of it, and shuts an open one from wherever you are. It stands nobody up
  // and never means anything else. Unlike E and F it also works without a
  // connection: what the board can show then is the panel's to say.
  private pressedR(): void {
    if (this.board.isOpen) this.board.shut();
    else if (this.inBoardReach()) this.board.open();
  }

  // A press on the room, with the mouse's main button or with a finger. On
  // the whiteboard's picture, while your character stands in front of the
  // board, it does what R does. Anywhere else it shuts an open board. This
  // is the one place that decides what a press on the canvas does to the
  // board, so one press never opens and shuts.
  private pressedRoom(pointer: Phaser.Input.Pointer): void {
    // Phaser also hears a press on an HTML element that lies over the
    // canvas, like the board's own panel, and this version of it reports
    // such a press as another event. Whatever it reports: only a press on
    // the canvas itself is a press on the room.
    if (pointer.downElement !== this.game.canvas || pointer.button !== 0) return;
    const at = this.cameras.main.getWorldPoint(pointer.x, pointer.y);
    if (this.inBoardReach() && this.whiteboard.picture.contains(at.x, at.y)) this.pressedR();
    else if (this.board.isOpen) this.board.shut();
  }

  // Whether your character stands where the whiteboard is read: its
  // position, the feet or the seat's point, as F measures, lies in the
  // board's rectangle of floor, or no more than `beyond` screen pixels
  // outside it. The edge counts as inside, as in art/pack.py.
  private inBoardReach(beyond = 0): boolean {
    const { x, y } = this.seat ?? this.player;
    const reach = this.whiteboard.reach;
    return (
      x >= reach.left - beyond &&
      x <= reach.right + beyond &&
      y >= reach.top - beyond &&
      y <= reach.bottom + beyond
    );
  }

  // On every frame: the hint of R stands over the whiteboard while you can
  // read it, in every state of the connection: its lower edge a little
  // above the board's picture, in the middle. Where it would cover your own
  // name there, right below the board, it stands above the name instead,
  // like the hint of E, and stands over you then: a sign of your own counts
  // it (signTopFor), though under the top wall the sign has no room above
  // it. An open board shuts when you have walked away (keepBoard). And the
  // board's picture follows the panel also where no message of the room
  // changed it: the panel can say something else about its notes when it
  // shuts.
  private followBoard(): void {
    const canRead = this.inBoardReach();
    this.boardHintOverYou = false;
    if (canRead) {
      const picture = this.whiteboard.picture;
      this.boardHint.setPosition(picture.centerX, picture.top - HINT_GAP);
      const yours = this.playerTag.bounds;
      this.boardHintOverYou = Phaser.Geom.Intersects.RectangleToRectangle(this.boardHint.getBounds(), yours);
      if (this.boardHintOverYou) {
        this.boardHint.setY(yours.top - HINT_GAP);
        const top = this.boardHint.getBounds().top;
        this.hintTops.set(this.player, Math.min(this.hintTops.get(this.player) ?? Infinity, top));
      }
    }
    this.boardHint.setVisible(canRead);
    this.keepBoard();
    if (this.board.holdsNotes !== this.notesShown) this.showAnimated();
  }

  // An open board stays open while your character is near it, and shuts
  // when it is further than BOARD_LET_GO from the floor in front of the
  // board: you walked away, or sat down somewhere.
  private keepBoard(): void {
    if (this.board.isOpen && !this.inBoardReach(BOARD_LET_GO * TILE_SCALE)) this.board.shut();
  }

  // Hands the room's news to the whiteboard's panel: the board's notes at
  // every welcome, each note that comes or goes, the answers to your own
  // note and to your own erase, and that the connection is away. Like every
  // handler of a room's event it does its whole job at once: the panel is
  // plain HTML and waits for no frame. It runs before the event is handled
  // here, so that showAnimated() at the end finds a panel that knows its
  // notes.
  private tellBoard(event: RoomEvent): void {
    const you = this.connection.state === 'connected' ? this.connection.you : null;
    switch (event.type) {
      case 'connection':
        // After 'connected' comes the welcome, which brings the board.
        if (event.connection.state !== 'connected') this.board.disconnected();
        break;
      case 'welcome':
        // A fresh start for the board too. A server from before the
        // whiteboard sends no notes, and takes neither a note nor an erase:
        // the panel then shows its own first note alone.
        this.board.connected(event.notes, this.client.accepts('post_note'), this.client.accepts('erase_note'));
        break;
      case 'note_posted':
        this.board.posted(event.note, event.by === you);
        break;
      case 'note_refused':
        this.board.refused(event.reason);
        break;
      case 'note_erased':
        // The name of who erased it, if that person is still here.
        this.board.erased(event.id, event.by === you, this.others.get(event.by)?.name ?? null);
        break;
      case 'erase_refused':
        this.board.eraseRefused(event.id, event.reason);
        break;
    }
  }

  // --- Bonk and wave ------------------------------------------------------------

  // A bonk or a wave at the person whom B and H reach. With nobody in reach H
  // waves at the whole room, and B does nothing: a bonk needs a person, and
  // the server would refuse one without (gone). On a seat B does nothing
  // either: someone who sits cannot bonk, and the server would refuse it
  // (seated); someone who stands can bonk them. Where "do not disturb"
  // stops it (quietedBy), a moon pops over that person on your own screen
  // only, and nothing is sent. Nothing shows yet otherwise:
  // the server says yes to everyone, you included, and the bonk or the wave
  // shows then (showAction). Nothing is sent, and no moon pops, while you
  // have "do not disturb" on, without a connection, with a server that takes
  // no act, and while a wait runs that an older server named (waitsToAct).
  // There is no wait otherwise. Only a press that comes before the answer
  // to your last action does nothing: it is not kept (RoomClient.sendAct).
  private act(kind: 'bonk' | 'wave'): void {
    // Without a connection, or with a server that takes no act, B and H do
    // nothing at all, as E and F do then: the people on the screen may be
    // gone by now.
    if (!this.client.accepts('act') || this.waitsToAct() || this.dnd) return;
    if (kind === 'bonk' && this.seat) return;
    const quiet = this.quietedBy(kind);
    if (quiet) {
      if (!document.hidden) this.showSign(quiet, 'moon');
      return;
    }
    const target = this.actionTarget();
    if (kind === 'bonk' && !target) return;
    this.client.sendAct(kind, target?.id ?? null);
  }

  // The person with "do not disturb" on who stops a bonk or a wave, or null:
  // the person F's bubble shows, while it is open; with the bubble shut, for
  // B next to people who all have it on, the nearest of them. H next to them
  // waves at the whole room instead.
  private quietedBy(kind: 'bonk' | 'wave'): RemotePlayer | null {
    const chosen = this.chosenByBubble();
    if (chosen) return chosen.dnd ? chosen : null;
    if (kind === 'wave' || this.nearestInReach(false)) return null;
    return this.nearestInReach(true);
  }

  // The person F's bubble shows, while it is open, or null.
  private chosenByBubble(): RemotePlayer | null {
    return this.bubble.isShown ? this.lookedAt : null;
  }

  // True while a wait after your last action runs: the server would refuse
  // the next one. Only a server from before the wait was taken out keeps
  // one, 5 seconds, and names it in its welcome (the guide, section 8,
  // 2026-11-22). With every other server this is never true. The wait
  // starts when your action comes back from the server, so it ends here
  // later than there.
  private waitsToAct(): boolean {
    return performance.now() - this.actedAt < this.actWaitMs;
  }

  // The person B and H would reach. While F's bubble is open, the person it
  // shows: that is how you reach someone further than the nearest, such as
  // the person across a study table. Otherwise the nearest one within
  // LOOK_REACH, measured as F measures, with a status text or without one.
  // Never someone with "do not disturb" on. Null when nobody is in reach, and
  // when the server takes no act: then there is no hint either.
  private actionTarget(): RemotePlayer | null {
    if (!this.client.accepts('act')) return null;
    const chosen = this.chosenByBubble();
    if (chosen) return chosen.dnd ? null : chosen;
    return this.nearestInReach(false);
  }

  // The nearest person within LOOK_REACH whose "do not disturb" is on (dnd)
  // or off (not dnd). Where two are equally near, the one who came first
  // counts.
  private nearestInReach(dnd: boolean): RemotePlayer | null {
    let nearest: RemotePlayer | null = null;
    let nearestDistance = LOOK_REACH;
    for (const other of this.others.values()) {
      if (other.dnd !== dnd) continue;
      const distance = this.distanceTo(other);
      if (distance < nearestDistance) {
        nearest = other;
        nearestDistance = distance;
      }
    }
    return nearest;
  }

  // Someone acted, you or another person, and the server told everyone. A
  // hidden tab shows no sign, stars, hit or hurt, now or later. Nothing shows
  // for a kind of action that this page does not know, or for a person it
  // does not know.
  private showAction(actorId: string, kind: string, targetId: string | null): void {
    const actor = this.personWithId(actorId);
    if (!actor) return;
    const target = targetId === null ? null : this.personWithId(targetId);
    // Your own character moved or stood up after its act went out, maybe
    // stopping again before this answer came. Every other screen gets that
    // move after the act and leaves out its turn and its hit, and so does
    // yours.
    const walkedOn = actor === this.player && this.client.movedAfterAct;
    if (kind === 'wave') {
      // The turn is done also in a hidden tab: it is where the character
      // faces when the tab comes back. Only the sign is left out there.
      if (target && !walkedOn) this.turnTowards(actor, target);
      if (!document.hidden) this.showSign(actor, 'hi');
    } else if (kind === 'bonk' && target) {
      // The one who bonks turns to the other, if it stands still, also in a
      // hidden tab. The one who is bonked does not turn: it flinches the way
      // it faces, and keeps facing that way. The owner's rule of 2026-11-22:
      // not "turn first and get beaten". Where the tab shows, the one who
      // bonks hits, and when the hit lands on this screen the other flinches
      // and three stars circle over their head: someone else's hit waits for
      // the end of their walk, and for a hit or a hurt that they still play.
      // Someone who sits neither hits nor flinches, but the stars circle over
      // the one bonked, sitting or standing; nobody hits or flinches while
      // they walk on.
      if (!walkedOn) this.turnTowards(actor, target);
      if (document.hidden) return;
      const now = performance.now();
      const hits = walkedOn ? null : this.playOnceFor(actor, 'hit', 0, this.positionOf(target));
      const lands = (hits ?? now) + HIT_LANDS_MS;
      const flinches = this.playOnceFor(target, 'hurt', lands - now, null) ?? lands;
      this.showDizzy(target, flinches - now);
    }
  }

  // Three stars circle over the head of someone who was bonked, after
  // delayMs, on the person's own head, so that they never mark someone else.
  // A second bonk keeps them going.
  private showDizzy(person: Person, delayMs: number): void {
    let stars = this.dizzy.get(person);
    if (!stars) {
      stars = new DizzyStars(this);
      this.dizzy.set(person, stars);
    }
    stars.show(delayMs);
  }

  // Plays a hit or a hurt once on a person who does not sit: the pack has no
  // such pictures of someone who sits. A hit faces faceTo when it starts; a
  // flinch has no such point (null) and plays the way the person faces. Your
  // own character does not play it while you walk; someone else's plays it
  // once its walk pose has ended (RemotePlayer.playOnce). A person who plays
  // a hit or a hurt already plays this one after it (OneShots). Returns when
  // it starts, by this page's clock, or null when it does not play.
  private playOnceFor(person: Person, oneShot: OneShot, delayMs: number, faceTo: FacePoint | null): number | null {
    if (person instanceof RemotePlayer) return person.playOnce(oneShot, delayMs, faceTo);
    if (this.seat || this.movedLastStep) return null;
    return this.oneShots.plan(oneShot, performance.now() + delayMs, faceTo);
  }

  // Your own character or someone else's, by player id, or null.
  private personWithId(id: string): Person | null {
    if (this.connection.state === 'connected' && id === this.connection.you) return this.player;
    return this.others.get(id) ?? null;
  }

  // Where a person is drawn: on its seat while it sits, at its feet otherwise.
  // The place at this moment, as a copy, also for your own character: a hit
  // that starts later faces where the one it hits was when the bonk came to
  // this screen, not where you have walked to since.
  private positionOf(person: Person): { x: number; y: number } {
    if (person instanceof RemotePlayer) return person.position;
    const { x, y } = this.seat ?? this.player;
    return { x, y };
  }

  private nameBoundsOf(person: Person): Phaser.Geom.Rectangle {
    return person instanceof RemotePlayer ? person.nameBounds : this.playerTag.nameBounds;
  }

  // Turns a character that stands still towards the one it waves at or
  // bonks. Your own character does not turn while it walks or sits, nor does
  // anyone else's. One that plays a hit or a hurt, or waits to, turns once
  // those have ended, before any planned later (OneShots.mark), as on the
  // other screens (RemotePlayer.face). Turns that wait keep their order: a
  // newer one takes the place of the last only where nothing was planned
  // between them. The one who is bonked never turns.
  private turnTowards(actor: Person, target: Person): void {
    const { x, y } = this.positionOf(target);
    if (actor instanceof RemotePlayer) {
      actor.face(x, y);
      return;
    }
    if (this.seat || this.movedLastStep) return;
    const now = performance.now();
    this.doDueTurns(now);
    const after = this.oneShots.mark;
    if (!this.oneShots.doneThrough(after, now)) {
      const last = this.pendingTurns[this.pendingTurns.length - 1];
      if (last && last.after === after) this.pendingTurns.pop();
      this.pendingTurns.push({ x, y, after });
      return;
    }
    // Nothing planned before it is left, and no turn waits any more.
    this.facing = facingAfter(x - this.player.x, y - this.player.y, this.facing);
    showPose(this.player, this.look, 'stand', this.facing);
  }

  // Does every waiting turn of your character whose hits and hurts before it
  // have ended, oldest first.
  private doDueTurns(now: number): void {
    for (;;) {
      const turn = this.pendingTurns[0];
      if (!turn || !this.oneShots.doneThrough(turn.after, now)) return;
      this.pendingTurns.shift();
      this.facing = facingAfter(turn.x - this.player.x, turn.y - this.player.y, this.facing);
    }
  }

  // Pops a sign up over a person: over where the person is drawn, which is
  // the middle of the name but for a long name next to a side wall, where
  // the name is pushed into the room and its middle can stand over someone
  // else. A person shows one sign at a time: a newer one takes the older
  // one's place.
  private showSign(person: Person, sign: Sign): void {
    let shown = this.signs.get(person);
    if (!shown) {
      shown = new ActionSign(this);
      this.signs.set(person, shown);
    }
    shown.show(sign, this.positionOf(person).x, this.signTopFor(person));
  }

  // Ends every sign, the stars, and every hit and hurt at once: the tab was
  // hidden. Your own character stands again where it stands still, and does
  // the turn that waited for its hits and hurts, as everyone else's does
  // when the tab comes back (RemotePlayer.endOneShot): it faces the right
  // way then.
  private endActions(): void {
    // Your own character stands still in a hidden tab: physics makes no step
    // there. But no frame runs to say so (followPlayer), and the answer to
    // your own wave or bonk, if it arrives there, must turn it as the other
    // screens do. A walk that the tab cut short ends here. The body still
    // holds its speed and its last step: the first frame after the tab comes
    // back would else walk one step more, or read the old step, and turn the
    // character back. And the others are told at once where it stopped: the
    // client's timer for the last place of a walk runs late in a hidden tab,
    // and on their screens that move would end the character's flinch after
    // a bonk that came before it.
    this.movedLastStep = false;
    if (!this.seat) {
      this.player.setVelocity(0, 0);
      this.justStood = true;
      this.client.sendMove(this.player.x, this.player.y, true);
    }
    for (const sign of this.signs.values()) sign.end();
    for (const stars of this.dizzy.values()) stars.end();
    for (const other of this.others.values()) other.endOneShot();
    // The turns that wait all come now, in order, so the last one stays.
    const turn = this.pendingTurns[this.pendingTurns.length - 1];
    this.endOwnOneShot();
    if (turn && !this.seat) {
      this.facing = facingAfter(turn.x - this.player.x, turn.y - this.player.y, this.facing);
      showPose(this.player, this.look, 'stand', this.facing);
    }
  }

  // Ends your own character's hits and hurts, and drops the turn that waits
  // for them.
  private endOwnOneShot(): void {
    this.pendingTurns.length = 0;
    if (this.oneShots.isEmpty) return;
    this.oneShots.clear();
    if (!this.seat) showPose(this.player, this.look, 'stand', this.facing);
  }

  // Draws your own character as another one of the characters, at once and
  // not on the next frame: a welcome can come while the tab is hidden, and a
  // character on a seat is not drawn anew on every frame. Its hits and hurts
  // have ended by then: a welcome ends them (removeEveryone).
  private showLook(look: number): void {
    if (look === this.look) return;
    this.look = look;
    if (!this.seat) {
      showPose(this.player, look, 'stand', this.facing);
      return;
    }
    // On a seat the new picture starts at its first frame. What plays for
    // the seat rests for this moment and starts again with it, so that a
    // punch and its bag stay in step.
    showSeated(this.player, look, this.seat.pose);
    this.showAnimated(false);
    this.showAnimated();
  }

  private sitDown(station: Station): void {
    this.seat = station;
    this.movedLastStep = false;
    this.oneShots.clear();
    this.pendingTurns.length = 0;
    this.stoodAt = { x: this.player.x, y: this.player.y };

    // A character on a seat does not move, so it needs no body. At most seats'
    // points the feet would also lie in the furniture's solid rectangle (at a
    // punching bag they stand on the free mat beside it): without its body the
    // character is neither stopped there nor pushed out of it.
    this.player.disableBody();
    this.player.setPosition(station.x, station.y).setDepth(actorDepth(station.y));
    showSeated(this.player, this.look, station.pose);
    this.satAt = performance.now();
    const tagPoint = tagPointOf(station);
    this.playerTag.place(tagPoint.x, tagPoint.y);
    this.playerTag.setTime(sittingTime(0));
    this.hint.setVisible(false);
  }

  // The server gave your character a seat: the answer to sendSit().
  private takeSeat(name: string): void {
    // Already seated: this answers the sit that follows a welcome. For the
    // server, and so for everyone else, you sat down just now: the time
    // starts again.
    if (this.seat) {
      this.satAt = performance.now();
      this.playerTag.setTime(sittingTime(0));
      return;
    }
    const station = this.stationNamed(name);
    if (station) this.sitDown(station);
  }

  // Standing up needs no permission: it happens here at once, and the
  // server is told. Everything is done now and nothing is left for
  // followPlayer(): a message from the server can stand the character up
  // while the tab is hidden.
  private standUp(): void {
    if (!this.seat) return;
    this.seat = null;
    this.oneShots.clear();
    this.pendingTurns.length = 0;

    // Back to where it stood, with its body, and facing the viewer.
    const { x, y } = this.stoodAt;
    this.facing = 'down';
    this.justStood = true;
    showPose(this.player, this.look, 'stand', this.facing);
    this.player.enableBody(true, x, y, false, false);
    this.player.setDepth(actorDepth(y));
    this.playerTag.setTime(null);
    this.playerTag.place(x, y);
    this.client.sendStand(x, y);
    // Standing up with E or a movement key is no message from the server, so
    // handleRoomEvent() does not see it.
    this.showAnimated();
  }

  // Sets every animated object from who sits where: an object that plays for
  // a seat plays while someone has that seat, yourself or anyone else, and
  // shows its rest picture while nobody has it. Who has a seat changes with
  // the events of the room and with your own standing up, so this runs after
  // every event and at the end of standUp(). It looks at the whole room each
  // time, so no change can be missed: a person who closes the window comes
  // as player_left, not as player_stood. withYou false leaves your own seat
  // out for once: what plays for it rests, and starts from its first frame
  // at the next call (showLook).
  // One object plays for the whiteboard, not for a seat: the board with
  // notes. It shows over the blank board on the wall while the board holds
  // a note, as the panel says (followBoard asks again on every frame).
  private showAnimated(withYou = true): void {
    const takenBy = new Map<string, object>();
    if (this.seat && withYou) takenBy.set(this.seat.name, this.player);
    for (const other of this.others.values()) {
      if (other.seat) takenBy.set(other.seat.name, other);
    }
    this.notesShown = this.board.holdsNotes;
    if (this.notesShown) takenBy.set(this.whiteboard.name, this.board);
    for (const thing of this.animatedThings) thing.showFor(takenBy);
  }

  // --- What the RoomClient reports ---------------------------------------------

  // Each case does its whole job here and now, and leaves nothing for
  // update(): update() does not run while the tab is hidden, but events keep
  // arriving.
  private handleRoomEvent(event: RoomEvent): void {
    // Everyone else is first put where they are by the clock: a turn towards
    // someone and the bubble's reach are measured from where a person is
    // drawn. A hidden tab draws no frame, so nobody was moved there since
    // the last one, and a tab that has just come back has not drawn its
    // first frame yet.
    for (const other of this.others.values()) other.update();
    // The whiteboard's panel hears the news first: see tellBoard(). No fault
    // of the panel may stop the room's own handling of the message.
    try {
      this.tellBoard(event);
    } catch (error) {
      console.error("[room] the whiteboard's panel failed at a message:", error);
    }
    switch (event.type) {
      case 'connection':
        this.connection = event.connection;
        if (event.connection.state === 'connected') this.everConnected = true;
        this.drawConnection();
        break;
      case 'welcome':
        // Every welcome is a fresh start: whoever was here before is rebuilt
        // from the list. You are never in it; the check is only a precaution.
        this.removeEveryone();
        for (const player of event.players) {
          if (player.id !== event.you) this.addOther(player);
        }
        // What the server has for you. After an ordinary join that is
        // nothing: no status text and no seat. When this connection took the
        // place of your connection before, it is that one's text and seat.
        // A browser whose own text is another one sends it right after this,
        // and the answer puts it on your line.
        this.status = event.status;
        this.keepSeat(event.station, event.seated_for);
        this.actWaitMs = event.act_wait * 1000;
        this.dnd = event.dnd;
        this.playerTag.setDnd(this.dnd);
        // The character that the server has for you, or the one of your name
        // where it has none: a server from before the choice ignored yours.
        this.showLook(lookOf(event.look, this.playerName));
        this.drawConnection();
        break;
      case 'player_joined':
        this.addOther(event.player);
        this.drawConnection();
        break;
      case 'player_moved':
        this.others.get(event.id)?.moveTo(event.x, event.y);
        break;
      case 'player_left':
        this.removeOther(event.id);
        this.drawConnection();
        break;
      case 'player_sat':
        if (this.connection.state === 'connected' && event.id === this.connection.you) {
          this.takeSeat(event.station);
        } else {
          // A player this page does not know is not there for it. With a
          // seat that this page's map does not have, the player stays where
          // it stands.
          const other = this.others.get(event.id);
          const station = this.stationNamed(event.station);
          if (!other || !station) break;
          // Your own seat went to someone else. That can only happen between
          // a welcome and the answer to keepSeat(): stand up at once, so
          // that no screen shows two people on one seat.
          if (station === this.seat) this.standUp();
          other.sit(station, performance.now());
        }
        break;
      case 'sit_refused':
        // Someone else has that seat. After E that changes nothing: the
        // character still stands. A character that sits on that seat stands
        // up. That is only a precaution: the server tells this page who has
        // the seat before it refuses, and the page stands up then.
        if (this.seat?.name === event.station) this.standUp();
        break;
      case 'player_stood':
        this.others.get(event.id)?.stand(event.x, event.y);
        break;
      case 'player_status': {
        const other = this.others.get(event.id);
        if (other) {
          other.status = event.status;
          // A bubble on that person shows the new text now, or "no status"
          // for an empty one. If that person is further away than LOOK_LET_GO
          // by then, it goes instead, in a hidden tab at once: its pop would
          // wait for the tab to come back, and show the old text then.
          if (other === this.lookedAt) this.keepBubble(document.hidden);
        } else if (this.connection.state === 'connected' && event.id === this.connection.you) {
          this.status = event.status;
        }
        break;
      }
      case 'player_acted':
        // Your own action came back: a wait that the server named starts now.
        if (this.connection.state === 'connected' && event.id === this.connection.you) {
          this.actedAt = performance.now();
        }
        this.showAction(event.id, event.kind, event.target);
        break;
      case 'act_refused': {
        // After wait, an older server's wait still ran, so wait again from now.
        // After busy, the target switched "do not disturb" on a moment ago: a
        // moon pops over them, as when this page knew it in time. After
        // quiet nothing changes: your own player_dnd is on its way. After
        // seated, your character sat down before the server got the bonk:
        // nothing changes either. After gone, the target is gone from this
        // screen by now too, or will be at the next message. A reason this
        // page does not know is a refusal all the same.
        if (event.reason === 'wait') this.actedAt = performance.now();
        const target = event.target === null ? null : this.others.get(event.target);
        if (event.reason === 'busy' && target && !document.hidden) this.showSign(target, 'moon');
        break;
      }
      case 'player_dnd':
        if (this.connection.state === 'connected' && event.id === this.connection.you) {
          this.dnd = event.dnd;
          this.playerTag.setDnd(this.dnd);
        } else {
          this.others.get(event.id)?.setDnd(event.dnd);
        }
        break;
      case 'note_posted':
      case 'note_refused':
      case 'note_erased':
      case 'erase_refused':
        // The whiteboard's news: tellBoard() has handed it to the panel. The
        // board on the wall follows in showAnimated(), below.
        break;
      default: {
        // tsc fails here when a new kind of event is not handled above.
        const unhandled: never = event;
        return unhandled;
      }
    }
    this.showPeople();
    this.showAnimated();
    // A message can seat your character, away from an open whiteboard.
    this.keepBoard();
  }

  private addOther(player: Player): void {
    this.removeOther(player.id);
    const seat = player.station === null ? null : this.stationNamed(player.station);
    // The server says for how long the player has sat. Its clock is not this
    // page's clock, so that becomes a moment on this page's clock. The
    // server counts whole seconds and drops the rest; with half a second
    // added, this page is at most half a second off, early or late.
    const satAt = performance.now() - (player.seated_for + 0.5) * 1000;
    this.others.set(player.id, new RemotePlayer(this, player, seat, satAt));
  }

  // Hands the list beside the room its lines: you first, then the others. It
  // is called after every event and on every frame, and the list changes the
  // page only when a line has changed.
  private showPeople(): void {
    const now = performance.now();
    const doing = (seat: Station | null, satAt: number): string =>
      seat ? words().doing(activityOn(seat), sittingTime(now - satAt)) : '';
    const lines: PersonLine[] = [
      { name: this.playerName, you: true, doing: doing(this.seat, this.satAt), status: this.status, dnd: this.dnd },
    ];
    for (const other of this.others.values()) {
      lines.push({
        name: other.name,
        you: false,
        doing: doing(other.seat, other.satAt),
        status: other.status,
        dnd: other.dnd,
      });
    }
    this.people.show(lines);
  }

  private stationNamed(name: string): Station | null {
    return this.stations.find((station) => station.name === name) ?? null;
  }

  // After a welcome, your screen and the server must agree on your seat.
  // The welcome says which seat the server has for you: the seat of your
  // connection before, when this connection took its place, and none
  // otherwise.
  private keepSeat(station: string | null, seatedFor: number): void {
    if (!this.seat) {
      // You stood up while the connection was away, or the answer to your
      // sit never came.
      if (station !== null) this.client.sendStand(this.player.x, this.player.y);
      return;
    }
    if (this.seat.name === station) {
      // You kept the seat, and the time on it goes on. The server says for
      // how long you have sat, and its word counts: this page's clock may
      // have stood still while the computer slept. addOther() explains the
      // half second.
      this.satAt = performance.now() - (seatedFor + 0.5) * 1000;
      this.playerTag.setTime(sittingTime(performance.now() - this.satAt));
      return;
    }

    // The server has you standing. Your character keeps its seat only if the
    // server gives it again.
    const seat = this.seat;
    const taken = [...this.others.values()].some((other) => other.seat === seat);
    // Someone else has it by now: stand up at once, so that no screen shows
    // two people on one seat. Otherwise ask for it again.
    if (taken) this.standUp();
    else this.client.sendSit(seat.name);
  }

  private removeOther(id: string): void {
    const other = this.others.get(id);
    if (!other) return;
    if (other === this.lookedAt) this.shutBubble(true);
    this.signs.get(other)?.destroy();
    this.signs.delete(other);
    this.dizzy.get(other)?.destroy();
    this.dizzy.delete(other);
    other.destroy();
    this.others.delete(id);
  }

  // A welcome builds the room anew: everyone else goes, and so does every
  // sign, the stars, and every hit and hurt, your own too, with the turn that
  // waits for them.
  private removeEveryone(): void {
    for (const id of [...this.others.keys()]) this.removeOther(id);
    this.signs.get(this.player)?.end();
    this.dizzy.get(this.player)?.end();
    this.endOwnOneShot();
  }

  private drawConnection(): void {
    this.connectionLabel.setText(this.connectionText());
  }

  // Writes everything that the room says in words again, in the language
  // that shows now: the connection label, the lines of the list, the times
  // under the names and "no status" in an open bubble. The whole job is done
  // in this call, as for an event of the room. The hints are the names of
  // keys and the signs are pictures: they stay.
  private drawWords(): void {
    this.drawConnection();
    this.showPeople();
    if (this.seat) this.playerTag.setTime(sittingTime(performance.now() - this.satAt));
    for (const other of this.others.values()) other.update();
    this.keepBubble();
  }

  // What the connection label says, in the language that shows now
  // (src/words/): "Connecting…", "Connected · 3 here", and so on.
  private connectionText(): string {
    const connection = this.connection;
    switch (connection.state) {
      case 'connecting':
        if (this.everConnected) return words().reconnecting;
        // A first attempt that fails usually means that the server is slow to
        // answer or cannot be reached: it may be starting, or, on Render's
        // free plan, waking up after 15 minutes without traffic, which takes
        // about a minute.
        return connection.attempt === 1 ? words().connecting : words().stillConnecting;
      case 'connected':
        return words().connected(this.others.size + 1, this.client.reconnects);
      case 'full':
        return words().roomFull(ROOM_SIZE, DEFAULT_TIMING.roomFullRetryMs / 1000);
      case 'failed':
        return words().failed;
      default: {
        const unhandled: never = connection;
        return unhandled;
      }
    }
  }
}

// Makes a listener for a key's 'down' or 'up' event that runs once for every
// key event: the first time Phaser reports it, and never for a repeat of the
// keyboard. Phaser itself drops the repeats that the keyboard sends while a
// key is held. But it forgets that a key is held when the window loses the
// focus, and would take the next repeat for a press. And it reports one key
// event more than once: it keeps the key events of a frame in a list, and
// goes through the whole list again at every new key event. By then the
// focus may be somewhere else, so only the first report counts.
function onFirstReport(run: (event: KeyboardEvent) => void) {
  const seen = new WeakSet<KeyboardEvent>();
  return (_key: Phaser.Input.Keyboard.Key, event: KeyboardEvent): void => {
    if (event.repeat || seen.has(event)) return;
    seen.add(event);
    run(event);
  };
}

// Reads the seats: the points of the map's "Stations" layer. art/pack.py has
// checked them, so anything else here is a map that was not packed.
function readStations(map: Phaser.Tilemaps.Tilemap): Station[] {
  const layer = map.getObjectLayer('Stations');
  if (!layer) throw new Error('Stations object layer is missing');

  return layer.objects.map((object) => {
    const kind: unknown = object.properties?.kind;
    const pose: unknown = object.properties?.pose;
    if (
      object.point !== true ||
      !object.name ||
      typeof object.x !== 'number' ||
      typeof object.y !== 'number' ||
      !isSeatKind(kind) ||
      !isSeatPose(pose)
    ) {
      throw new Error(`Unreadable seat in the map: ${object.name || object.id}`);
    }
    return { name: object.name, x: object.x * TILE_SCALE, y: object.y * TILE_SCALE, kind, pose };
  });
}

// Reads the whiteboard: the one rectangle of the map's "Board" layer, which
// is the floor from which the board is read, and the frame of the animated
// object that plays for that rectangle's name, which is the board's picture
// on the wall. art/pack.py has checked both, so anything else here is a map
// that was not packed.
function readWhiteboard(map: Phaser.Tilemaps.Tilemap, things: AnimatedThing[]): Whiteboard {
  const layer = map.getObjectLayer('Board');
  if (!layer || layer.objects.length === 0) {
    throw new Error('Board object layer is missing or empty');
  }
  const object = layer.objects[0];
  const { x, y, width, height } = rectangleOf(object);
  const notes = things.find((thing) => thing.plays === object.name);
  if (!object.name || !notes) {
    throw new Error('The whiteboard in the map has no name, or no picture plays for it');
  }
  return {
    name: object.name,
    reach: new Phaser.Geom.Rectangle(x * TILE_SCALE, y * TILE_SCALE, width * TILE_SCALE, height * TILE_SCALE),
    picture: notes.bounds,
  };
}

// Reads one rectangle of the map, in the map's own pixels.
// Anything else in its place (a point, an ellipse, a rotated shape) is a
// mistake in the map, and the scene says so instead of guessing.
function rectangleOf(object: Phaser.Types.Tilemaps.TiledObject): Rectangle {
  const { x, y, width, height } = object;
  const label = object.name || object.id;

  if (object.rectangle !== true) {
    throw new Error(`Unsupported shape in the map: ${label}`);
  }
  if (
    typeof x !== 'number' ||
    typeof y !== 'number' ||
    typeof width !== 'number' ||
    typeof height !== 'number' ||
    !Number.isFinite(x) ||
    !Number.isFinite(y) ||
    !Number.isFinite(width) ||
    !Number.isFinite(height) ||
    width <= 0 ||
    height <= 0
  ) {
    throw new Error(`Invalid rectangle in the map: ${label}`);
  }
  if ((object.rotation ?? 0) !== 0) {
    throw new Error(`Rotated rectangle in the map is unsupported: ${label}`);
  }
  return { x, y, width, height };
}
