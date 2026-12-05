import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CLAIMS } from "../src/text/claims.ts";
import { CLOUDS } from "../src/text/clouds.ts";
import { WORDS } from "../src/text/recordings.ts";
import { where, whereSaid } from "../src/text/stages.ts";
import { LANGS } from "../src/text/types.ts";

const CSS = readFileSync(new URL("../src/styles/site.css", import.meta.url), "utf8");
const BLUEPRINT = readFileSync(new URL("../src/components/Blueprint.astro", import.meta.url), "utf8");

/** The variables of one block of site.css: :root, and :root inside the dark scheme. */
function tokens(block: string): Record<string, string> {
  return Object.fromEntries([...block.matchAll(/--([a-z0-9-]+):\s*(#[0-9a-f]{6});/gi)].map(([, name, value]) => [name!, value!.toLowerCase()]));
}
const LIGHT = tokens(CSS.slice(CSS.indexOf(":root {"), CSS.indexOf("@media (prefers-color-scheme: dark)")));
const DARK_OWN = tokens(CSS.slice(CSS.indexOf("@media (prefers-color-scheme: dark)"), CSS.indexOf("*, *::before")));
const DARK = { ...LIGHT, ...DARK_OWN };

const luminance = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
};
export const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].toSorted((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
};

const TEXT = ["aws", "azure", "gcp"];
const MARKS = ["aws-mark", "gcp-blue", "gcp-red", "gcp-yellow", "gcp-green"];

describe("Colours A, each cloud's own colour", () => {
  it("has every colour of every cloud, in both schemes", () => {
    // Each scheme names every one itself: none is taken from the other by chance.
    for (const scheme of [LIGHT, DARK_OWN]) for (const name of [...TEXT, ...MARKS]) expect(scheme[name], name).toMatch(/^#[0-9a-f]{6}$/);
    // The clouds' own colours where they pass, as the owner gave them; a tint where they do not.
    expect([LIGHT["aws"], DARK["aws"], DARK["aws-mark"]]).toEqual(["#232f3e", "#ff9900", "#ff9900"]);
    expect([LIGHT["gcp-blue"], DARK["gcp-blue"], DARK["gcp"], LIGHT["gcp-red"], DARK["gcp-red"], DARK["gcp-yellow"], DARK["gcp-green"]]).toEqual(["#4285f4", "#4285f4", "#4285f4", "#ea4335", "#ea4335", "#fbbc05", "#34a853"]);
  });

  it("passes AA for text, and 3:1 for every mark and line, on paper and on panel, light and dark", () => {
    for (const [scheme, colours] of [["light", LIGHT], ["dark", DARK]] as const) {
      for (const ground of ["paper", "panel"]) {
        for (const name of TEXT) expect(contrast(colours[name]!, colours[ground]!), `${scheme} ${name} on ${ground}`).toBeGreaterThanOrEqual(4.5);
        for (const name of MARKS) expect(contrast(colours[name]!, colours[ground]!), `${scheme} ${name} on ${ground}`).toBeGreaterThanOrEqual(3);
      }
      // A step's number is written in --paper on its cloud's colour.
      for (const name of TEXT) expect(contrast(colours["paper"]!, colours[name]!), `${scheme} the number on ${name}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("gives each cloud one colour, and Google's red, yellow and green only to marks that are not text", () => {
    expect([...CSS.matchAll(/^\[data-cloud="([a-z]+)"\] \{ --accent: var\(--([a-z]+)\); \}$/gm)].map(([, cloud, colour]) => [cloud, colour])).toEqual(CLOUDS.map((cloud) => [cloud.id, cloud.id]));
    for (const rule of CSS.split("\n").filter((line) => /var\(--(?:gcp-(?:red|yellow|green)|aws-mark)\)/.test(line))) expect(rule, rule).toMatch(/^svg\.blueprint \.brand \.[a-z-]+ \{ fill: var\(--[a-z-]+\); \}$/);
    // The marks have no words, and say nothing to machines.
    expect(BLUEPRINT).toMatch(/<g class="brand" aria-hidden="true">/);
    expect(BLUEPRINT).toContain('const BRAND: Record<string, string[]> = { aws: ["aws", "aws-mark"], azure: ["azure"], gcp: ["gcp-blue", "gcp-red", "gcp-yellow", "gcp-green"] };');
  });

  it("names each cloud on /proof/ in its colour, with the same sentence to the letter", () => {
    let named = 0;
    for (const lang of LANGS) {
      const { proof } = WORDS[lang];
      for (const claim of CLAIMS) {
        const { on, off, notYet } = where(claim, lang);
        const before = [on && proof.on(on), off && proof.failed(off), notYet && proof.notYet(notYet)].filter(Boolean).join(" ");
        const pieces = whereSaid(claim, lang, proof);
        expect(pieces.map((piece) => piece.text).join(""), `${lang} ${claim.id}`).toBe(before);
        for (const piece of pieces.filter((one) => one.cloud)) {
          expect(piece.text, `${lang} ${claim.id}`).toBe(CLOUDS.find((cloud) => cloud.id === piece.cloud)!.name);
          named += 1;
        }
      }
    }
    expect(named).toBeGreaterThan(0);
  });
});

describe("Colours B, every cloud named where it is named", async () => {
  const { cloudPieces } = await import("../src/text/cloudtext.ts");
  const { LIVE, SKILLS } = await import("../src/text/glance.ts");
  const page = (name: string) => readFileSync(new URL(`../src/pages/[...lang]/${name}.astro`, import.meta.url), "utf8");

  it("cuts out each whole name of a cloud, and leaves the text the same to the letter", () => {
    expect(cloudPieces("On AWS, Azure and Google Cloud.")).toEqual([{ text: "On " }, { text: "AWS", cloud: "aws" }, { text: ", " }, { text: "Azure", cloud: "azure" }, { text: " and " }, { text: "Google Cloud", cloud: "gcp" }, { text: "." }]);
    // Not inside a word, a path or an address, and not half a name.
    for (const text of ["aws/live.tf", "bootstrap/azure/live.tf", "AWSome", "aws.amazon.com", "Google Cloudy", "Google alone", "live-AWS", "the cloud azure"]) expect(cloudPieces(text), text).toEqual([{ text }]);
    expect(cloudPieces("")).toEqual([]);
  });

  it("names each cloud in its colour in every text that /proof/, /at-a-glance/ and /live/ put through it", () => {
    const texts = LANGS.flatMap((lang) => [
      ...CLAIMS.flatMap((claim) => [claim.claim[lang], claim.limit?.[lang] ?? ""]),
      ...LIVE.flatMap((item) => [item.what[lang], item.check[lang], item.limit?.[lang] ?? ""]),
      ...SKILLS.flatMap((row) => [row.done[lang], row.limit?.[lang] ?? ""]),
      WORDS[lang].live.privacy("AWS a.example, Azure b.example"),
    ]);
    let named = 0;
    for (const text of texts) {
      const pieces = cloudPieces(text);
      expect(pieces.map((piece) => piece.text).join(""), text).toBe(text);
      for (const piece of pieces.filter((one) => one.cloud)) {
        expect(piece.text).toBe(CLOUDS.find((cloud) => cloud.id === piece.cloud)!.name);
        named += 1;
      }
    }
    // /proof/ 2 names every cloud in its limit, in each language.
    for (const lang of LANGS) expect(cloudPieces(CLAIMS.find((claim) => claim.id === "stop-not-started")!.limit![lang]).filter((one) => one.cloud).map((one) => one.cloud), lang).toEqual(CLOUDS.map(({ id }) => id));
    expect(named).toBeGreaterThan(20);
    // Where the pages put them.
    expect(page("proof")).toContain("<p class=\"limit\">{proof.limit}{colon(lang)}<CloudText text={claim.limit[lang]} /></p>");
    expect(page("proof")).toContain("<p><CloudText text={proof.at(cloudName(cloud), day(lang, date))} /></p>");
    for (const part of ["<p><CloudText text={item.what[lang]} /></p>", "<CloudText text={item.check[lang]} />", "<CloudText text={item.limit[lang]} />", "<CloudText text={row.done[lang]} />", "<CloudText text={row.limit[lang]} />"]) expect(page("at-a-glance"), part).toContain(part);
    expect(page("live")).toContain('<p class="after quiet-text hosts"><CloudText text={live.privacy(');
    // A link to a copy or a receiver says its host in its cloud's colour (text, 4.5:1, which the test above holds).
    expect(CSS).toContain("ul.inline a[data-cloud] { color: var(--accent); text-decoration-color: var(--accent); }");
  });
});
