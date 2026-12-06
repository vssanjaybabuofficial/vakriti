import { describe, expect, it } from "vitest";
import en from "./locales/en.json";
import ta from "./locales/ta.json";
import hi from "./locales/hi.json";

type Tree = { [k: string]: string | Tree };
function flatten(o: Tree, prefix = ""): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(o)) {
    if (typeof v === "string") out[prefix + k] = v;
    else Object.assign(out, flatten(v, `${prefix}${k}.`));
  }
  return out;
}
const placeholders = (s: string) => (s.match(/\{\{\s*[\w.]+\s*\}\}/g) ?? []).map((p) => p.replace(/\s/g, "")).sort();

const EN = flatten(en as Tree);
const LOCALES = { ta: flatten(ta as Tree), hi: flatten(hi as Tree) };

describe("i18n parity", () => {
  for (const [lang, dict] of Object.entries(LOCALES)) {
    it(`${lang} has exactly the English keys`, () => {
      expect(Object.keys(dict).filter((k) => !(k in EN))).toEqual([]);
      expect(Object.keys(EN).filter((k) => !(k in dict))).toEqual([]);
    });
    it(`${lang} keeps every {{placeholder}}`, () => {
      const bad = Object.keys(EN).filter((k) => JSON.stringify(placeholders(EN[k])) !== JSON.stringify(placeholders(dict[k] ?? "")));
      expect(bad).toEqual([]);
    });
    it(`${lang} has no empty strings`, () => {
      expect(Object.entries(dict).filter(([, v]) => !v.trim()).map(([k]) => k)).toEqual([]);
    });
  }
  it("every plural key has both _one and _other", () => {
    const keys = Object.keys(EN);
    const bad = keys.filter((k) => k.endsWith("_one") && !keys.includes(k.replace(/_one$/, "_other")));
    expect(bad).toEqual([]);
  });
});
