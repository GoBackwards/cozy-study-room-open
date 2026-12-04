// The words of the whiteboard, in both languages. The Chinese has the type
// of the English: a text that is missing stops the compiler. index.ts hands
// them out as words().board.
//
// A note's own text, and the name under it, are whatever their writer typed:
// they are no words of the page and stay as they are in every language. When
// a note was written is said by the browser's own Intl formatters ("5 minutes
// ago", a date); only the first minute has a word here.

import { en as page } from './en';
import { zh as pageInChinese } from './zh';

// A name inside a sentence may hold a mark that turns every letter after it
// right to left (U+202E), or letters of a script that runs that way, and
// would turn the page's own words around it. Between these two characters it
// keeps its direction to itself: U+2068 ("first strong isolate") and U+2069
// ("pop directional isolate"). They are made here, so that no character that
// cannot be seen stands in this file.
const FIRST_STRONG = String.fromCharCode(0x2068);
const POP = String.fromCharCode(0x2069);
const alone = (name: string): string => `${FIRST_STRONG}${name}${POP}`;

const en = {
  // The panel's name, also for a screen reader.
  title: 'Whiteboard',
  close: 'Close the whiteboard',
  // How many notes hang on the board, and how many it holds at most. The
  // page's own first note is not counted and always shows: at nothing the
  // words say that nobody has pinned a note, not that there is none.
  count: (notes: number, most: number): string =>
    notes === 0 ? 'Nobody has pinned a note yet' : `${notes} of ${most} notes`,
  // The field for a new note, and its button.
  label: 'Leave a note',
  pin: 'Pin it',
  // The button on a note. It needs two presses: after the first it asks.
  erase: 'Erase',
  eraseAgain: 'Erase? Press again',
  // The same button for a screen reader, which reads it without the note.
  eraseOf: (name: string): string => `Erase the note from ${alone(name)}`,
  eraseAgainOf: (name: string): string => `Erase the note from ${alone(name)}? Press again`,
  // A note that was written less than a minute ago.
  justNow: 'just now',
  // The line of news: what just happened on the board.
  posted: 'Your note is on the board.',
  postedBy: (name: string): string => `${alone(name)} pinned a note.`,
  erased: 'Note erased.',
  erasedBy: (name: string): string => `${alone(name)} erased a note.`,
  erasedBySomeone: 'Someone erased a note.',
  // Why a note did not go on the board. "other" is for a reason that this
  // page does not know.
  refused: {
    empty: 'Write something first.',
    full: 'The board is full. Erase a note to make room.',
    unsaved: 'The note could not be kept. Try again in a moment.',
    other: 'The note did not go on the board.',
  },
  // Why a note was not erased.
  eraseRefused: {
    gone: 'That note was erased already.',
    unsaved: 'The note could not be erased. Try again in a moment.',
    other: 'The note was not erased.',
  },
  // What the line says for as long as it is so: without a connection, and
  // with a server from before the whiteboard.
  offline: 'Not connected. You can read these notes, but not pin or erase.',
  olderServer: 'This room cannot keep notes yet.',
  // Who can read the board. The room has no accounts: its link is the key.
  readers: "Anyone with this room's link can read and erase these notes.",
  // The first note of every board: the page's own, for visitors who come
  // alone. It is no note of the server's, and nobody can erase it. It does
  // not promise that notes are kept: the server may forget them when it
  // starts again (docs/DEVELOPMENT.md, section 2, "The whiteboard").
  //
  // It names the keys as the page under the room names them, and the status
  // field and the invite button by the words that are written on them:
  // "What are you doing?" and "Copy invite link", in Chinese “你在做什么？”
  // and “复制邀请链接”. Where the field stands would not find it: beside the
  // room in a wide window, under it in one narrower than 1200 pixels. Those
  // words are taken from the page's own (statusQuestion and copyInvite in
  // en.ts and zh.ts), so that a change there needs none here. The names of
  // what the keys do (to move, to sit, to wave, to bonk) are written out:
  // they stand inside the help sentence of en.ts and zh.ts, and a change
  // there must be made here too.
  firstNote:
    'Welcome! This is a small room for friends who study or work side by side. ' +
    `Walk with W A S D, sit down with E, and tell the others what you are up to in the "${page.statusQuestion}" field. ` +
    `To bring friends, press "${page.copyInvite}" and send them the link. ` +
    'Here alone? Open the same link in a second window under another name, and try a wave (H) or a bonk (B). ' +
    'Leave a note here for whoever comes next.',
  // Who signed it: whoever made the site, which "the room's maker" would
  // not say. A room is made by the friend who opened it.
  firstNoteBy: 'Pinned by the maker of this site',
};

// In Chinese a note is a paper (便条, counted with 张) that is pinned (贴) and
// torn off (撕). 擦, to wipe, is what one does to writing on a board, and
// does not go with a paper: every text that speaks of erasing says 撕.
const zh: typeof en = {
  title: '白板',
  close: '关闭白板',
  count: (notes, most) => (notes === 0 ? '还没有人贴便条' : `已贴 ${notes} 张，最多 ${most} 张`),
  label: '留张便条',
  pin: '贴上',
  erase: '撕掉',
  eraseAgain: '再按一次就撕掉',
  eraseOf: (name) => `撕掉 ${alone(name)} 的便条`,
  eraseAgainOf: (name) => `再按一次，就撕掉 ${alone(name)} 的便条`,
  justNow: '刚刚',
  posted: '便条贴上去了。',
  postedBy: (name) => `${alone(name)} 贴了一张便条。`,
  erased: '便条撕掉了。',
  erasedBy: (name) => `${alone(name)} 撕掉了一张便条。`,
  erasedBySomeone: '有人撕掉了一张便条。',
  refused: {
    empty: '先写点什么吧。',
    full: '白板贴满了，先撕掉一张吧。',
    unsaved: '便条没能留下，请稍后再试。',
    other: '便条没有贴上。',
  },
  eraseRefused: {
    gone: '那张便条已经被撕掉了。',
    unsaved: '便条没能撕掉，请稍后再试。',
    other: '便条没有撕掉。',
  },
  offline: '未连接。可以看便条，暂时不能贴，也不能撕。',
  olderServer: '这个房间暂时还不能留便条。',
  readers: '有这个房间链接的人，都能看到并撕掉这些便条。',
  firstNote:
    '欢迎！这是一个给朋友们一起自习、一起工作的小房间。' +
    `用 W A S D 移动，按 E 坐下，在“${pageInChinese.statusQuestion}”的输入框里填上你的状态。` +
    `想叫朋友来，就点“${pageInChinese.copyInvite}”，把链接发给他们。` +
    '只有你一个人？再开一个窗口打开同一个链接，换个名字进来，试试打招呼（H）和敲头（B）。' +
    '也可以在这里给后来的人留张便条。',
  firstNoteBy: '网站作者留',
};

export const board = { en, zh };
