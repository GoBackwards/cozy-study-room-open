import type { en } from './en';

// The page's words in Chinese (Simplified). The type is that of en.ts: a
// text that is missing here or misspelled stops the compiler, and so does a
// function that asks for a number that the English does not give. A function
// that leaves a number out still compiles: the compiler would not see that
// the count of reconnects is gone from the Chinese label, so a reader must.
// en.ts says what each text is for.
export const zh: typeof en = {
  htmlLang: 'zh-CN',
  // The words with which the owner describes the project in Chinese
  // elsewhere, so that a reader who comes from there sees at once that this
  // is the page it meant.
  title: 'Cozy Study Room · 多人在线自习室',

  // --- The name form and the notices ---------------------------------------

  nameQuestion: '怎么称呼你？',
  nameNewRoom: '这是一个新房间。要加入朋友的房间，请打开他们发给你的链接。',
  enterRoom: '进入房间',
  phoneNoticeShort: '这个房间目前需要键盘。想走动和坐下，请在电脑上打开这个链接。',
  phoneNotice:
    '这个房间目前需要键盘，所以在这里还不能走动。名字、状态和邀请链接照常可用，也可以看看房间里的动静。想走动和坐下，请在电脑上打开这个链接。',
  noServer:
    '这个版本没有可用的服务器地址。请设置 VITE_BACKEND_URL（例如 https://your-backend.onrender.com），然后重新构建。',
  brokenLinkBefore: '这个房间链接好像有问题。请让朋友再发一次，或者',
  brokenLinkNew: '新开一个房间',
  brokenLinkAfter: '。',

  // --- Beside the room: the status field, the buttons, the list ------------

  peopleLabel: '房间里的人',
  statusQuestion: '你在做什么？',
  copyInvite: '复制邀请链接',
  linkCopied: '链接已复制',
  copyPrompt: '复制这个链接，发给朋友：',
  // The word that QQ uses for exactly this: a state that the others see.
  dnd: '请勿打扰',
  dndOn: '请勿打扰',
  // Chinese brackets are as wide as a letter and bring their own room, so
  // no space stands in front.
  you: '（我）',
  activity: {
    table: '在书桌前',
    computer: '在电脑前',
    sofa: '在沙发上',
    'bean-bag': '在懒人沙发上',
    bench: '在长凳上',
    treadmill: '在跑步机上',
    'punching-bag': '在沙袋前',
  },
  // "Just now", not "has just sat down": on a treadmill and at a punching
  // bag nobody sits. No spaces, for under a name every pixel counts. The
  // minutes have no second digit (1小时05分 reads like a clock), and a whole
  // hour has no minutes at all.
  satNow: '刚刚',
  satMinutes: (minutes) => `${minutes}分钟`,
  satHours: (hours, minutes) => (minutes === 0 ? `${hours}小时` : `${hours}小时${minutes}分`),
  doing: (activity, time) => `${activity} · ${time}`,

  // --- Under the room ------------------------------------------------------

  help: 'W A S D 移动，E 坐下，F 查看状态，B 敲头，H 打招呼，R 看白板。',
  changeName: '改名',
  creditBy: '美术素材：',
  feedback: '反馈',
  feedbackSubject: '关于 Cozy Study Room 的反馈',
  otherLanguage: 'English',
  otherLanguageTag: 'en',

  // --- In the room ---------------------------------------------------------

  noStatus: '暂无状态',
  connecting: '连接中…',
  stillConnecting: '还在连接，可能需要一分钟…',
  reconnecting: '重新连接中…',
  connected: (people, reconnects) =>
    `已连接 · ${people === 1 ? '只有你一人' : `${people} 人在线`}` +
    (reconnects > 0 ? ` · 已重连 ${reconnects} 次` : ''),
  roomFull: (people, seconds) => `房间已满（${people} 人），每 ${seconds} 秒重试一次…`,
  failed: '出了点问题，请刷新页面。',
};
