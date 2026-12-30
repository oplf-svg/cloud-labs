import { describe, expect, it } from "vitest";
import { ROWS } from "../../scripts/import-repairs.mjs";
import { en } from "../src/text/en.ts";
import { es } from "../src/text/es.ts";
import { fr } from "../src/text/fr.ts";

describe("what /hands-off/ lists", () => {
  // A kind without a sentence would break the page on the first real issue of that kind. Rehearsals are not in that list.
  it("has a sentence in each language for every kind that is counted", () => {
    const listed = Object.entries(ROWS as Record<string, string>).filter(([, row]) => row !== "rehearsal").map(([kind]) => kind);
    for (const words of [en, es, fr]) {
      const kinds = words.handsoff.behind.kinds as Record<string, string>;
      expect(listed.filter((kind) => !kinds[kind]?.trim())).toEqual([]);
    }
  });
});
