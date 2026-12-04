// The words of choosing your character, in both languages. The Chinese has
// the type of the English: a text that is missing stops the compiler.
// index.ts hands them out as words().character.
const en = {
  // The name of the group of characters in the name form.
  groupName: 'Your character',
  // What a screen reader calls one of them. The characters have no names,
  // so it is a number, counted from 1.
  numbered: (number: number) => `Character ${number}`,
};

const zh: typeof en = {
  groupName: '你的角色',
  numbered: (number) => `角色 ${number}`,
};

export const character = { en, zh };
