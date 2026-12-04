// The button that switches "do not disturb" on and off. While it is on, nobody
// can bonk or wave at you, and you cannot either. It is plain HTML beside the
// game's canvas (index.html has the element), and knows neither Phaser nor the
// connection: main.ts hands on what it changes.
//
// Its label stays "Do not disturb"; aria-pressed says whether it is on, as the
// WAI-ARIA pattern for a toggle button asks, and the page's style shows it.

export class DndSwitch {
  private readonly button: HTMLButtonElement;

  // on: how it starts. change runs after every click with the new value, and
  // done after a click with the mouse, to give the keyboard back to the game.
  // Space or Enter on the focused button leave the focus where it is: a
  // screen reader then says the new state, which it reads only on the
  // focused element, and the game takes W A S D from there anyway.
  constructor(button: HTMLButtonElement, on: boolean, change: (on: boolean) => void, done: () => void) {
    this.button = button;
    this.set(on);
    button.addEventListener('click', (event) => {
      const next = !this.isOn;
      this.set(next);
      change(next);
      // A click from the keyboard, or from a screen reader, counts no clicks.
      if (event.detail > 0) done();
    });
    // A browser clicks a focused button again at every repeat of a held
    // Enter, more than 20 times a second, and each click is told to the whole
    // room. So only the press itself counts. Space clicks once, when it is
    // let go.
    button.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && event.repeat) event.preventDefault();
    });
  }

  get isOn(): boolean {
    return this.button.getAttribute('aria-pressed') === 'true';
  }

  // Shows the button after a welcome from a server that takes "do not
  // disturb", and takes it away after a welcome from one that does not.
  // Until the first welcome it keeps its place without showing, so that
  // nothing beside it moves when it comes. Through a break in the connection
  // it stays: a click then goes out with the next join (RoomClient.setDnd).
  offer(available: boolean): void {
    this.button.hidden = !available;
    this.button.classList.toggle('waiting', false);
  }

  private set(on: boolean): void {
    this.button.setAttribute('aria-pressed', on ? 'true' : 'false');
  }
}
