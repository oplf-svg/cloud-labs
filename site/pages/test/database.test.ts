import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { blueprints } from "../src/pictures/pictures.ts";
import { WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

// /how/ says under the blueprint of Azure who the live feed's database lets in. Its firewall is set by live/deploy/deploy.py,
// not by Terraform, so no picture can draw it; this test holds the sentence to the code. If the rule changes, the test turns
// red until the words say what the new rule lets in.
const DEPLOY = readFileSync(new URL("../../../live/deploy/deploy.py", import.meta.url), "utf8");

describe("the live feed's database on Azure, as /how/ describes it", () => {
  it("has exactly one firewall rule in the code, Azure's own for any Azure service", () => {
    const set = DEPLOY.split("\n").filter((line) => /^FIREWALL\s*=/.test(line));
    expect(set).toEqual(['FIREWALL = {"azure-services": ("0.0.0.0", "0.0.0.0")}']);
  });

  it("says so under the blueprint that draws the database, and nowhere else", () => {
    for (const lang of LANGS) {
      const notes = Object.fromEntries(blueprints(lang).map(({ cloud, notes }) => [cloud, notes]));
      expect(notes.azure, lang).toEqual([WORDS[lang].how.map.database]);
      for (const [cloud, own] of Object.entries(notes)) if (cloud !== "azure") expect(own, `${lang} ${cloud}`).toEqual([]);
    }
  });

  it("says that all of Azure may reach it, never that only the app may", () => {
    // As written: WORDS sets French typography (apostrophes, spaces) when it is printed.
    const said = Object.fromEntries(LANGS.map((lang) => [lang, WORDS[lang].how.map.database.replace(/\u2019/g, "'").replace(/[\u00a0\u202f]/g, " ")]));
    expect(said.en).toContain("from any computer in Azure, not only from our app");
    expect(said.es).toContain("desde cualquier ordenador de Azure, no solo desde nuestra app");
    expect(said.fr).toContain("depuis n'importe quel ordinateur dans Azure, pas seulement depuis notre app");
    for (const lang of LANGS) expect(said[lang], lang).toMatch(/TLS/);
  });
});
