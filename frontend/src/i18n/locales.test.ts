import { describe, expect, it } from "vitest";
import i18n from "@/i18n";

type Tree = { [key: string]: string | Tree };

const files = import.meta.glob<Tree>(["./locales/*.json", "../features/*/locales/*.json"], {
  eager: true,
  import: "default",
});
const sources = import.meta.glob<string>(["../**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}"], {
  eager: true,
  import: "default",
  query: "?raw",
});

const flatten = (tree: Tree, prefix = ""): [string, string][] =>
  Object.entries(tree).flatMap(([key, value]) =>
    typeof value === "string" ? [[prefix + key, value]] : flatten(value, `${prefix}${key}.`),
  );

const words = new Map<string, Record<string, Map<string, string>>>();
for (const [path, tree] of Object.entries(files)) {
  const [, feature, language = ""] = /(?:features\/([\w-]+)\/)?locales\/(\w+)\.json$/.exec(path) ?? [];
  const namespace = feature ?? "common";
  words.set(namespace, { ...words.get(namespace), [language]: new Map(flatten(tree)) });
}

const PLURAL = /_(zero|one|two|few|many|other)$/;
const FORMS = {
  en: ["one", "other"],
  ar: ["zero", "one", "two", "few", "many", "other"],
};
const base = (key: string) => key.replace(PLURAL, "");
const placeholders = (text: string) =>
  [...new Set([...text.matchAll(/{{\s*(\w+)\s*}}/g)].map(([, name]) => name))].sort();

const get = (namespace: string, language: "en" | "ar") =>
  words.get(namespace)?.[language] ?? new Map<string, string>();

it("finds every feature", () => expect(words.size).toBeGreaterThanOrEqual(12));

describe.each([...words.keys()])("%s", (namespace) => {
  const en = get(namespace, "en");
  const ar = get(namespace, "ar");
  const plurals = [...new Set([...en.keys(), ...ar.keys()].filter((key) => PLURAL.test(key)).map(base))];

  it("has the same keys in both languages", () => {
    const keys = (all: Map<string, string>) => [...new Set([...all.keys()].map(base))].sort();
    expect(keys(ar)).toEqual(keys(en));
  });

  it("has every plural form of each language, and no other", () => {
    for (const language of ["en", "ar"] as const) {
      const all = get(namespace, language);
      for (const key of plurals) {
        const forms = [...all.keys()].filter((name) => PLURAL.test(name) && base(name) === key);
        expect(forms.sort(), `${language} ${key}`).toEqual(FORMS[language].map((f) => `${key}_${f}`).sort());
      }
    }
  });

  it("uses the same placeholders", () => {
    for (const [key, text] of ar) {
      const other = en.get(PLURAL.test(key) ? `${base(key)}_other` : key) ?? "";
      const expected = placeholders(other);
      if (key.endsWith("_zero")) {
        // "Nothing is owed" needs neither the number nor the amount.
        expect(expected, key).toEqual(expect.arrayContaining(placeholders(text)));
        continue;
      }
      // "One transfer" and "two transfers" are words in Arabic, so these forms may leave the number out.
      const wordsForNumber = /_(one|two)$/.test(key);
      const ignoreCount = (names: (string | undefined)[]) =>
        wordsForNumber ? names.filter((name) => name !== "count") : names;
      expect(ignoreCount(placeholders(text)), key).toEqual(ignoreCount(expected));
    }
  });

  it("has no empty text, and no Arabic text that was left in English", () => {
    for (const [key, text] of [...en, ...ar]) expect(text.trim(), key).not.toBe("");
    for (const [key, text] of ar) {
      if (key === "switchLanguage" || !/[A-Za-z]{2}/.test(en.get(key) ?? "")) continue;
      expect(text, key).toMatch(/[\u0600-\u06ff]/);
    }
  });
});

it("defines every key that the code names", () => {
  const missing: string[] = [];
  const has = (namespace: string, key: string) =>
    get(namespace, "en").has(key) || get(namespace, "en").has(`${key}_other`);
  for (const [path, source] of Object.entries(sources)) {
    const used = [...source.matchAll(/useTranslation\("([\w-]+)"/g)].map(([, name]) => name ?? "");
    for (const [, name = ""] of source.matchAll(/\bt\(\s*"([^"]+)"/g)) {
      const [namespace, key] = name.includes(":") ? name.split(":") : [null, name];
      const places = namespace ? [namespace] : [...used, "common", "organisations"];
      if (!places.some((place) => has(place, key))) missing.push(`${path}: ${name}`);
    }
  }
  expect(missing).toEqual([]);
});

it("picks the right Arabic form for real numbers", async () => {
  await i18n.loadNamespaces("collections");
  await i18n.changeLanguage("ar");
  const ar = get("collections", "ar");
  for (const [count, form] of [
    [0, "zero"],
    [1, "one"],
    [2, "two"],
    [3, "few"],
    [10, "few"],
    [11, "many"],
    [99, "many"],
    [100, "other"],
    [103, "few"],
  ] as const) {
    const text = ar.get(`payers_${form}`)?.replace("{{count}}", String(count));
    expect(i18n.t("collections:payers", { count })).toBe(text);
  }
  await i18n.changeLanguage("en");
});
