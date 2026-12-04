// Which language the page shows, and its words.
//
// Every text that a person sees or that a screen reader reads lives in this
// folder, once for each language: en.ts and zh.ts hold the page's words, and
// a part with many words of its own has a file of its own (character.ts,
// board.ts). The Chinese has the type of the English, so the compiler stops
// when one language lacks a text.
//
// Code asks words() at the moment it draws, and never keeps the answer in a
// field: that is what lets the page change its language without a reload.
// This folder knows neither Phaser, nor the page, nor the connection.

import { board } from './board';
import { character } from './character';
import { en } from './en';
import { zh } from './zh';

export type Language = 'en' | 'zh';

const english = { ...en, character: character.en, board: board.en };
export type Words = typeof english;
const chinese: Words = { ...zh, character: character.zh, board: board.zh };
const ALL: Record<Language, Words> = { en: english, zh: chinese };

let current: Language = 'en';
const listeners = new Set<() => void>();

// The language that shows now.
export function language(): Language {
  return current;
}

// The words of the language that shows now.
export function words(): Words {
  return ALL[current];
}

// Shows another language, and calls everyone who asked to be told. Each of
// them draws its words again in that call.
export function setLanguage(next: Language): void {
  if (next === current) return;
  current = next;
  for (const listener of [...listeners]) listener();
}

// Calls the listener after every change of the language. Returns the
// function that ends it.
export function onLanguageChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function isLanguage(value: unknown): value is Language {
  return value === 'en' || value === 'zh';
}

// The language for a list such as navigator.languages, most wanted first:
// the first entry that is Chinese or English decides, and every other
// language is passed over. Any Chinese is the Chinese page, also zh-TW: it
// is the only Chinese there is. A list without the two gives English.
export function languageFor(tags: readonly string[]): Language {
  for (const tag of tags) {
    const first = tag.toLowerCase().split('-')[0];
    if (first === 'zh') return 'zh';
    if (first === 'en') return 'en';
  }
  return 'en';
}
