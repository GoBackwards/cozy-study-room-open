// A text field and an input method. Whoever writes Chinese, Japanese or
// Korean types the sound of a word, and an input method turns it into the
// word: the letters "ni" stand in the field, underlined, until they have
// become "你". Enter is the key that takes the word. That Enter belongs to
// the input method, and must not send the field's text as well, which is
// only half written. This file knows neither Phaser nor the connection.

// True for a key that an input method took for itself. A browser gives such
// a key the key code 229, whatever key it was.
//
// isComposing does not say the same. Safari reports the Enter that takes a
// word after the word has ended, and isComposing is false by then. And it is
// true for every key that comes while a word stands open, also for one that
// the input method left alone. A phone's keyboard keeps the word being typed
// open in every language, and its Enter, which is meant to send, can come as
// such a key.
//
// Where the page's own code acts on a key, this test is what keeps it off a
// key of the input method: the status field asks it for Tab, which it
// handles itself (StatusField).
export function takenByInputMethod(event: KeyboardEvent): boolean {
  return event.keyCode === 229;
}

// Keeps the Enter that an input method took from sending the field's form.
// By the browsers' own rule no form is sent for that key anyway, so in a
// real browser this changes nothing: it only makes sure. One case that
// nobody tried could be an exception: Safari with a Korean input method
// (docs/DEVELOPMENT.md, section 9, "Typing with an input method, and other
// browsers"). No real input method was tried. The check of it sends a
// made-up key, the key code 229 together with the character of Enter, which
// no input method sends. A plain Enter sends as before.
export function leaveEnterToInputMethod(field: HTMLInputElement): void {
  field.addEventListener('keydown', (event) => {
    // Some browsers name the key "Process" then, so the key's place on the
    // keyboard is asked too.
    const enter = event.key === 'Enter' || event.code === 'Enter' || event.code === 'NumpadEnter';
    if (enter && takenByInputMethod(event)) event.preventDefault();
  });
}
