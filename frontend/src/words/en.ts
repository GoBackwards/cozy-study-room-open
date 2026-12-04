// The page's words in English. zh.ts holds the same in Chinese, under the
// same names. A plain text is a string. A text with a number in it is a
// small function, so that each language can put the number where it belongs.
// The names of keys (W A S D, E, F, B, H) are the same in every language.
export const en = {
  // For <html lang>: a screen reader picks its voice by it, and a browser
  // its font.
  htmlLang: 'en',
  // The tab's title.
  title: 'Cozy Study Room',

  // --- The name form and the notices ---------------------------------------

  nameQuestion: 'What should we call you?',
  // Under the name field, when the link had no room in it.
  nameNewRoom: 'This starts a new room. To join friends instead, open the link they sent you.',
  enterRoom: 'Enter the room',
  // PHONE NOTICE (ui/PhoneNotice.ts): on a device without a keyboard. The
  // short one stands above the name form and must stay two lines on a
  // phone. The long one stands above the room: what does not work yet, what
  // does, and what to do. "Here" and not "on your phone": a tablet gets it
  // too.
  phoneNoticeShort: 'This room needs a keyboard for now. To walk and sit, open this link on a computer.',
  phoneNotice:
    "This room needs a keyboard for now, so you can't walk around here yet. Your name, your status and the invite link still work, and you can watch the room. To walk and sit, open this link on a computer.",
  // VITE_BACKEND_URL is a setting's name and the address is an example: both
  // stay as they are in every language.
  noServer:
    'This build has no usable server address. Set VITE_BACKEND_URL (for example https://your-backend.onrender.com) and build again.',
  // One sentence with a link in it, in three parts: the text before the
  // link, the link, and the text after it. So the link can stand wherever
  // the language wants it.
  brokenLinkBefore: 'This room link looks broken. Ask for the link again, or ',
  brokenLinkNew: 'start a new room',
  brokenLinkAfter: '.',

  // --- Beside the room: the status field, the buttons, the list ------------

  // What a screen reader calls the list of people.
  peopleLabel: 'People in the room',
  // In the empty status field, and the field's name for a screen reader.
  statusQuestion: 'What are you doing?',
  copyInvite: 'Copy invite link',
  // On the same button, for a moment after a click.
  linkCopied: 'Link copied',
  // Above the link in the browser's own dialog, where the browser keeps the
  // clipboard to itself.
  copyPrompt: 'Copy this link and send it to your friends:',
  // The button's label, which stays while the button is pressed.
  dnd: 'Do not disturb',
  // The moon in the list: its tooltip, and what a screen reader reads.
  dndOn: 'do not disturb',
  // After your own name in the list, with what stands between the two.
  you: ' (you)',
  // What a person on each kind of seat is doing (SeatKind in
  // entities/seat.ts).
  activity: {
    table: 'at the table',
    computer: 'at the computer',
    sofa: 'on the sofa',
    'bean-bag': 'on a bean bag',
    bench: 'on the bench',
    treadmill: 'on the treadmill',
    'punching-bag': 'at the punching bag',
  },
  // How long someone has been sitting: under the name in the room, and after
  // the activity in the list. "now" in the first minute, then "12 min", and
  // "1 h 05" from an hour on. minutes is always less than 60 beside hours.
  satNow: 'now',
  satMinutes: (minutes: number) => `${minutes} min`,
  satHours: (hours: number, minutes: number) => `${hours} h ${String(minutes).padStart(2, '0')}`,
  // The line of someone who sits, in the list: "at the computer · 12 min".
  doing: (activity: string, time: string) => `${activity} · ${time}`,

  // --- Under the room ------------------------------------------------------

  // It must stay one line in a window 960 pixels wide, beside "Change name",
  // the credit, the feedback link and the switch: a second line would make
  // the room smaller. So it is short: "F for a status" and "R for the
  // board", since the feedback link came (2026-12-04); "F to see a status"
  // and "R to read the board" left 3 pixels to spare at that width.
  help: 'W A S D to move, E to sit, F for a status, B to bonk, H to wave, R for the board.',
  changeName: 'Change name',
  // In front of the name "LimeZu". The name and its link stay in index.html:
  // the art pack's license asks for both.
  creditBy: 'Art by ',
  // The link that opens a mail to whoever runs the site, and the mail's
  // subject. One short word: the line under the room has little room left.
  feedback: 'Feedback',
  feedbackSubject: 'Feedback on Cozy Study Room',
  // On the switch at the footer's right end: the other language's own name,
  // in its own letters, so that whoever cannot read this page finds their
  // language. And that language's tag for the button's lang attribute (the
  // htmlLang of zh.ts), by which a screen reader says the name right.
  otherLanguage: '中文',
  otherLanguageTag: 'zh-CN',

  // --- In the room ---------------------------------------------------------

  // In F's bubble, for someone who has no status text.
  noStatus: 'no status',
  // The connection label at the room's top left.
  connecting: 'Connecting…',
  stillConnecting: 'Still connecting. This can take a minute…',
  reconnecting: 'Reconnecting…',
  // people counts you. reconnects says how often this page came back after
  // it lost the connection.
  connected: (people: number, reconnects: number) =>
    `Connected · ${people === 1 ? 'just you' : `${people} here`}` +
    (reconnects > 0 ? ` · reconnected ${reconnects}×` : ''),
  // people: how many a room holds. seconds: how long until the next try.
  roomFull: (people: number, seconds: number) =>
    `This room is full (${people} people). Trying again every ${seconds} seconds…`,
  failed: 'Something went wrong. Please reload the page.',
};
