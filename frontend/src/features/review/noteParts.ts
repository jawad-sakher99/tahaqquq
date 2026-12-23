export interface NotePart {
  text: string;
  kind: "plain" | "code" | "wrong";
}

const SEPARATORS = "[\\s\\-\\u2010-\\u2015_\\u0640]*";

/** Every way a payer may write one character of a code: any case, Arabic digits, O for 0, I or L for 1. */
function spellings(character: string): string {
  if (!/\d/.test(character)) return character;
  const digit = Number(character);
  const lookalikes = digit === 0 ? "O" : digit === 1 ? "IL" : "";
  return `[${character}${String.fromCharCode(0x660 + digit, 0x6f0 + digit)}${lookalikes}]`;
}

/** Finds the code in the note, or the code with one wrong character. This only marks text; the API decides what matches. */
export function findCode(note: string, reference: string) {
  const characters = Array.from(reference.replace(/[^0-9A-Z]/gi, ""));
  const search = (wildcard: number) => {
    const pattern = characters.map((character, index) =>
      index === wildcard ? "([\\p{L}\\p{N}])" : spellings(character),
    );
    return new RegExp(pattern.join(SEPARATORS), "diu").exec(note);
  };
  const exact = search(-1);
  if (exact) return { start: exact.index, end: exact.index + exact[0].length, wrong: null };
  // The first two characters are always TQ.
  for (let index = 2; index < characters.length; index += 1) {
    const near = search(index);
    const wrong = near?.indices?.[1];
    if (near && wrong) return { start: near.index, end: near.index + near[0].length, wrong };
  }
  return null;
}

/** Cuts a bank note into plain text, codes, and the one character of a code that is wrong. */
export function noteParts(note: string, references: string[]): NotePart[] {
  const found = references
    .map((reference) => findCode(note, reference))
    .filter((match) => match !== null)
    .sort((a, b) => a.start - b.start);
  const parts: NotePart[] = [];
  let position = 0;
  const add = (end: number, kind: NotePart["kind"]) => {
    if (end > position) parts.push({ text: note.slice(position, end), kind });
    position = Math.max(position, end);
  };
  for (const { start, end, wrong } of found) {
    if (start < position) continue;
    add(start, "plain");
    if (wrong) {
      add(wrong[0], "code");
      add(wrong[1], "wrong");
    }
    add(end, "code");
  }
  add(note.length, "plain");
  return parts;
}
