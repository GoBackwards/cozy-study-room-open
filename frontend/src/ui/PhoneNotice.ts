// PHONE NOTICE. The room listens to keys only, so on a phone or a tablet a
// character cannot walk yet. A short notice says so, above the name form
// and above the room: index.html has the two elements (class
// "phone-notice"), style.css shows them only on a device whose main input
// is a finger, and words/ has the two sentences. Everywhere else they take
// no room at all.
//
// This file is the one thing that a style sheet cannot do: a tablet or a
// folding laptop can have a keyboard although its main input is a finger. So
// the first real key of the room takes the notice away, for as long as the
// page lives. It knows neither Phaser nor the connection.
//
// When phones are supported, all of it goes: this file and its call in
// main.ts (and the two lines there that change one band for the other),
// the two elements, the rules in style.css, phoneNotice and
// phoneNoticeShort in words/ and their two lines in PageWords.ts. Each
// place is marked "PHONE NOTICE".

// The keys that the room listens to (RoomScene), by their place on the
// keyboard: they are the keys that someone with a keyboard presses there.
const ROOM_KEYS = new Set(['KeyW', 'KeyA', 'KeyS', 'KeyD', 'KeyE', 'KeyF', 'KeyB', 'KeyH', 'KeyR']);

// On the page's root element while a keyboard has been seen (style.css).
const SEEN_CLASS = 'keyboard-seen';

// True while the key goes into a text field. A phone's on-screen keyboard
// shows only for a text field, and what it types there proves no keyboard.
function intoTextField(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target instanceof HTMLTextAreaElement || target.isContentEditable) return true;
  // The characters to choose from are radio buttons: no text goes there.
  return target instanceof HTMLInputElement && target.type !== 'radio';
}

// Takes the notice away at the first key of the room that a person presses
// outside a text field: that key came from a keyboard.
export function hidePhoneNoticeAtAKey(): void {
  const listen = (event: KeyboardEvent): void => {
    if (!event.isTrusted || !ROOM_KEYS.has(event.code) || intoTextField(event.target)) return;
    document.documentElement.classList.add(SEEN_CLASS);
    window.removeEventListener('keydown', listen, true);
  };
  window.addEventListener('keydown', listen, true);
}
