import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { FIRST, LATEST, WORDS, recorderData, toMark } from "../src/text/recordings.ts";
import { en } from "../src/text/en.ts";
import { es } from "../src/text/es.ts";
import { colon, typeset } from "../src/text/typeset.ts";
import { everyText } from "./every-text.ts";
import { TYPED } from "./typed.ts";

const SRC = fileURLToPath(new URL("../src/", import.meta.url));
const files = (readdirSync(SRC, { recursive: true }) as string[]).filter((path) => /\.(?:ts|astro)$/.test(path)).toSorted();
const read = (path: string) => readFileSync(SRC + path, "utf8");

describe("French as it is printed", () => {
  const set = (fr: string) => typeset({ fr }).fr;

  it("sets the apostrophe, and the spaces that do not break", () => {
    expect(set("L'erreur : « qu'a-t-il lu ? » Rien ; c'est tout !")).toBe("L’erreur\u00A0: «\u00A0qu’a-t-il lu\u00A0?\u00A0» Rien\u00A0; c’est tout\u00A0!");
    expect(set("d'« un » à l'1, à 02:17, 95 %")).toBe("d’«\u00A0un\u00A0» à l’1, à 02:17, 95\u00A0%");
    for (const text of ["L'erreur : rien !", "« oui »"]) expect(set(set(text))).toBe(set(text));
  });

  it("notices what is only typed", () => {
    for (const text of ["l'un", "d'« un »", "lu ?", "lu?", "lu !", "lu ; oui", "lu : oui", "lu: oui", "Limite:", "95 %", "95%", "« lu\u00A0»", "«\u00A0lu »", "«lu»"]) expect(text).toMatch(TYPED);
    for (const text of ["l’un", "lu\u00A0?", "lu\u00A0: oui", "«\u00A0lu\u00A0»", "02:17", "lu, oui.", "95\u00A0%"]) expect(text).not.toMatch(TYPED);
  });

  it("leaves everything else as it is", () => {
    const address = "https://example.com/l'un ?";
    const value = { en: "isn't : it ?", es: "«qué» : ?", fr: "l'un", number: 5, list: [{ href: address, text: { en: "isn't", fr: "l'un" } }], none: null, not: undefined };
    expect(typeset(value)).toEqual({ ...value, fr: "l’un", list: [{ href: address, text: { en: "isn't", fr: "l’un" } }] });
    expect(JSON.stringify([WORDS.en, WORDS.es])).toBe(JSON.stringify([en, es]));
    // Not one letter of what the test itself said.
    const said = recorderData("fr").recordings.filter(({ real }) => real).map(({ marks }) => marks.map(({ what }) => what));
    expect(said).toEqual([LATEST, FIRST].map((run) => run.checks.map(({ what }) => what)));
    const what = "read another project's state : yes ?";
    expect(toMark({ ...LATEST.checks[0]!, what }, WORDS.fr).what).toBe(what);
  });

  it("reaches every French text of the site", () => {
    const all = everyText().map(([path, { fr }]) => [path, fr] as const);
    for (const [path, fr] of all) expect(fr, path).not.toMatch(TYPED);
    const signs = all.map(([, fr]) => fr).join("");
    expect(signs.match(/’/g)!.length).toBeGreaterThan(100);
    expect(signs.match(/\u00A0/g)!.length).toBeGreaterThan(30);
    for (const part of ["words.", "words.recorder.player.", "recordings.", "claims.", "notes."]) expect(all.filter(([path, fr]) => path.startsWith(part) && /[’\u00A0]/.test(fr)).length, part).toBeGreaterThan(0);
  });

  it("is passed by nothing: the words come from one place, and no page puts a sign of its own between two texts", () => {
    expect(files.length).toBeGreaterThan(15);
    expect(files.filter((path) => /from "[^"]*\/fr\.ts"/.test(read(path)))).toEqual(["text/words.ts"]);
    // A sign that nobody can see in a text would be one that nobody has read.
    for (const path of files) expect(read(path), path).not.toMatch(/[\u00A0\u00AD\u2000-\u200F\u202F\u2060\uFEFF]/);
    const pages = files.filter((path) => path.endsWith(".astro"));
    for (const path of pages) expect(read(path).split("\n---\n")[1] ?? "", path).not.toMatch(/\}\s*[:;?!](?=[\s<$`]|$)/);
    // Nor the script of /live/, which puts words on the page itself.
    expect(read("live/client.ts")).not.toMatch(/\$\{[^}]*\}\s*[:;?!](?=[\s$`])/);
    expect([colon("en"), colon("es"), colon("fr")]).toEqual([": ", ": ", "\u00A0: "]);
  });
});

// Where one language has its word for a term, the others have theirs. `also`: other English that the same word may stand for.
const TERMS: { term: string; en: RegExp; es?: RegExp; fr: RegExp; also?: RegExp; never?: RegExp }[] = [
  { term: "rehearsed", en: /\brehears/i, es: /\bensay/i, fr: /\bess(?:ai|ay)/i, also: /\btr(?:y|ied)\b/i, never: /\brépét|\bmises? en scène/i },
  { term: "check", en: /\bcheck(?:s|ed)?\b(?! data)/i, es: /\bcompr(?:ob|ueb)/i, fr: /\bcontrôl/i, never: /\bvérification/i },
  { term: "checked data", en: /\bchecked data\b/i, es: /\bverific/i, fr: /\bvérifi/i },
  { term: "on a plan", en: /\bon (?:[a-z]+ ){0,2}plans?\b/i, fr: /\bsur [a-zé]+ offres?\b/i, never: /\butilis[a-zé]* [a-zé]+ offres?\b/i },
  { term: "own identity", en: /\bown identity\b|\bidentity of (?:its|their) own\b/i, es: /\bpropia identidad\b|\bidentidad propia\b/i, fr: /\b(?:sa|leur) propre identité(?!\p{L})/iu, never: /\bidentité propre\b/i },
  { term: "claim", en: /\bclaim/i, es: /\bafirma/i, fr: /\baffirm/i, never: /\bdéclaration/i },
  { term: "setup", en: /\bsetup\b/i, es: /\bpreparación\b/i, fr: /\bmise en place\b/i, also: /\bsetting this up\b/i, never: /\binstallation/i },
  { term: "stand-in", en: /\bstand-ins?\b/i, es: /\bsustitutos?\b/i, fr: /\bdoublures?\b/i },
  { term: "proof", en: /\bproof\b|\bevidence\b/i, es: /\bevidencias?\b/i, fr: /\bpreuves?\b/i },
];

describe("one term, one translation", () => {
  const all = everyText();

  for (const { term, en: english, es: spanish, fr: french, also, never } of TERMS) {
    it(term, () => {
      const found = all.filter(([, text]) => english.test(text.en));
      expect(found.length).toBeGreaterThan(0);
      for (const [path, text] of found) {
        if (spanish) expect(text.es, path).toMatch(spanish);
        expect(text.fr, path).toMatch(french);
        if (never) expect(text.fr, path).not.toMatch(never);
      }
      for (const [path, text] of all) {
        if (french.test(text.fr) && !also?.test(text.en)) expect(text.en, path).toMatch(english);
        if (spanish?.test(text.es) && !also?.test(text.en)) expect(text.en, path).toMatch(english);
      }
    });
  }
});

describe("Spanish keeps one gender", () => {
  it("says la pull request, never el pull request", () => {
    for (const [path, text] of everyText()) expect(text.es, path).not.toMatch(/\b(?:el|un|los|unos|del|al|este|ese|mismos?|primeros?|nuevos?|públicos?)\s+pull\s+requests?\b/i);
  });
});
