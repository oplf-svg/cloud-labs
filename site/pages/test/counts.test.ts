import { readFileSync, readdirSync } from "node:fs";
import { expect, it } from "vitest";
import list from "../../packages/core/data/clouds.json";
import { CLOUDS, everyCloud, named } from "../src/text/clouds.ts";
import { FIRST, LATEST, WORDS, recorderData } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

// A cloud joins by one line in clouds.json. So no text counts them, and none names two of them by hand: that would be wrong on
// the day when one joins, and no test would see it.
const NUMBER = "two|three|four|five|both|all \\w+|dos|tres|cuatro|cinco|ambas|deux|trois|quatre|cinq|\\d+";
const COUNTED = new RegExp(`(?<!\\p{L})(?:${NUMBER})(?: (?:the|las|les|of the))? (?:clouds?|nubes?)(?!\\p{L})`, "iu");
const inHand = (text: string) => list.clouds.filter(({ name }) => new RegExp(`(?<!\\p{L})${name}(?!\\p{L})`, "u").test(text)).length;
const counts = (text: string) => COUNTED.test(text) || inHand(text) > 1;

const SRC = new URL("../src/", import.meta.url);
const files = readdirSync(SRC, { recursive: true, encoding: "utf8" }).filter((name) => /\.(?:ts|astro)$/.test(name));

it("counts no clouds, and names no two of them by hand", () => {
  expect(files).toEqual(expect.arrayContaining(["text/en.ts", "text/es.ts", "text/fr.ts", "text/claims.ts", "text/notes.ts", "text/recordings.ts", "layouts/Page.astro", "pages/[...lang]/index.astro"]));
  for (const file of files) {
    const texts = readFileSync(new URL(file, SRC), "utf8").match(/"(?:[^"\\\n]|\\.)*"|`[^`]*`/g) ?? [];
    for (const text of texts) expect(counts(text), `${file}: ${text}`).toBe(false);
  }
});

it.each(["signs in to three clouds", "All three clouds", "Both clouds", "on 3 clouds", "en tres nubes", "Las tres nubes", "ambas nubes", "à trois clouds", "les deux clouds", "AWS and Azure", "AWS, Azure y Google Cloud", "sur Azure et Google Cloud"])("would notice: %s", (text) => {
  expect(counts(text)).toBe(true);
});

it.each(["On Azure it does not know the other identities", "cloud by cloud", "eight ways", "in three languages", "Each line is one cloud or one part of the system"])("has nothing against: %s", (text) => {
  expect(counts(text)).toBe(false);
});

it("takes the names from the list, and those of a run from that run", () => {
  expect(LANGS.map((lang) => everyCloud(lang))).toEqual(["AWS, Azure and Google Cloud", "AWS, Azure y Google Cloud", "AWS, Azure et Google Cloud"]);
  expect(LANGS.map((lang) => named(["azure", "aws"], lang))).toEqual(["AWS and Azure", "AWS y Azure", "AWS et Azure"]);
  const next = (counts: boolean) => everyCloud("en", [...CLOUDS, { id: "oci", name: "Oracle Cloud", counts }]);
  expect([next(false), next(true)]).toEqual(["AWS, Azure and Google Cloud", "AWS, Azure, Google Cloud and Oracle Cloud"]);
  for (const lang of LANGS) {
    const { description, hero, recorder } = WORDS[lang];
    for (const say of [description, hero.lead, recorder.firstAbout]) expect(say("Somewhere Else"), lang).toContain("Somewhere Else");
    expect(recorder.latestAbout("five answers", "Somewhere Else", "Run 9"), lang).toMatch(/^Run 9, .*Somewhere Else.*five answers/);
    const about = (id: string) => recorderData(lang).recordings.find((recording) => recording.id === id)!.about;
    for (const [id, run] of [["first", FIRST], ["latest", LATEST]] as const) {
      const on = run.lanes.map((lane) => lane.id);
      expect(about(id), lang).toContain(named(on, lang));
      for (const { name } of list.clouds.filter((cloud) => !on.includes(cloud.id))) expect(about(id), lang).not.toContain(name);
    }
  }
  // The first run asked fewer clouds than the latest, so the line above compares something.
  expect(FIRST.lanes.length).toBeLessThan(LATEST.lanes.length);
});
