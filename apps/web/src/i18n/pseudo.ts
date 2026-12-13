/**
 * Pseudo-locale text: accented, bracketed and about 30% longer than English,
 * so untranslated text (plain ASCII) and clipped layouts are visible on screen.
 * Interpolations (`{{name}}`), nesting (`$t(key)`) and numbered component
 * tags (`<0>`, `<1/>`) are kept unchanged so they still resolve. Named `Trans`
 * tags (`<bold>`) are not; catalogs use numbered tags.
 */
const ACCENTS: Record<string, string> = {
  a: "á", b: "ƀ", c: "ç", d: "ð", e: "é", f: "ƒ", g: "ĝ", h: "ĥ", i: "î", j: "ĵ",
  k: "ķ", l: "ļ", m: "ɱ", n: "ñ", o: "ö", p: "þ", r: "ŕ", s: "š", t: "ţ", u: "û",
  q: "ʠ", v: "ṽ", w: "ŵ", x: "ẋ", y: "ý", z: "ž",
  A: "Å", B: "Ɓ", C: "Ç", D: "Ð", E: "É", G: "Ĝ", H: "Ĥ", I: "Î", J: "Ĵ", K: "Ķ", L: "Ļ",
  F: "Ƒ", M: "Ṁ", N: "Ñ", O: "Ö", P: "Þ", Q: "Ǫ", R: "Ŕ", S: "Š", T: "Ţ", U: "Û",
  V: "Ṽ", W: "Ŵ", X: "Ẋ", Y: "Ý", Z: "Ž",
};

const PLACEHOLDER = /(\{\{[^}]*\}\}|\$t\([^)]*\)|<\/?\d+\/?>)/;

export function pseudoLocalize(text: string): string {
  const accented = text
    .split(PLACEHOLDER)
    .map((part, i) => (i % 2 === 1 ? part : part.replace(/[A-Za-z]/g, (c) => ACCENTS[c])))
    .join("");
  const padding = "~".repeat(Math.ceil(text.length * 0.3));
  return `[${accented}${padding}]`;
}

export type Catalog = { [key: string]: string | Catalog };

export function pseudoCatalog(catalog: Catalog): Catalog {
  return Object.fromEntries(
    Object.entries(catalog).map(([key, value]) => [
      key,
      typeof value === "string" ? pseudoLocalize(value) : pseudoCatalog(value),
    ]),
  );
}
