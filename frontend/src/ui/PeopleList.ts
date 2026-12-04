// The list of who is in the room, and what each person is doing. It is plain
// HTML beside the game's canvas (index.html has the element), so it knows
// neither Phaser nor the connection: the scene hands it the lines.

import { language, onLanguageChange, words } from '../words';

export type PersonLine = {
  name: string;
  you: boolean;
  // For example "at the computer · 12 min". Empty for a person who stands.
  doing: string;
  // The person's status text, as the server keeps it. Empty when there is
  // none.
  status: string;
  // Whether the person has "do not disturb" on.
  dnd: boolean;
};

export class PeopleList {
  private readonly list: HTMLElement;
  // The people that the page shows now, and their lines as one text with
  // the language they were written in, to see whether anything has changed.
  private people: PersonLine[] = [];
  private shown = '';

  constructor(list: HTMLElement) {
    this.list = list;
    // The list writes two things in words itself, "(you)" and what the moon
    // says: at a change of the language it writes its lines again. What a
    // person is doing comes in words from the scene, which hands in new
    // lines at the same change.
    onLanguageChange(() => this.show(this.people));
  }

  // Shows these people, in this order. Safe to call on every frame: the page
  // is only touched when a line or the page's language has changed.
  show(people: PersonLine[]): void {
    const wanted = JSON.stringify([language(), people]);
    if (wanted === this.shown) return;

    this.people = people;
    this.shown = wanted;
    this.list.replaceChildren(...people.map(lineFor));
  }
}

// textContent, never innerHTML: a name is whatever its owner typed.
function lineFor(person: PersonLine): HTMLElement {
  const line = document.createElement('li');
  line.append(part('person-name', person.name));
  if (person.you) line.append(part('person-you', words().you));
  if (person.dnd) line.append(moon());
  if (person.doing !== '') line.append(part('person-doing', person.doing));
  if (person.status !== '') line.append(part('person-status', person.status));
  return line;
}

// "Do not disturb": the small moon that stands beside the name in the room,
// here on the name's own line. A line of its own would make the list taller
// at every switch, and under the room the button above the list would move
// away from under the pointer. A screen reader reads the words.
function moon(): HTMLElement {
  const element = document.createElement('span');
  element.className = 'person-dnd';
  element.title = words().dndOn;
  element.append(part('visually-hidden', words().dndOn));
  return element;
}

function part(className: string, text: string): HTMLElement {
  const element = document.createElement('span');
  element.className = className;
  element.textContent = text;
  return element;
}
