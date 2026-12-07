import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import domain from "../../packages/core/data/domain.json";
import { DOMAIN, FRONT, NAMES, WAYS, canonical, price } from "../src/text/front.ts";
import { SERVING } from "../src/text/places.ts";

const read = (path: string) => readFileSync(new URL(`../../../${path}`, import.meta.url), "utf8");
// The dns stack's own list. The pages cannot import it: a page that read dns/ would not start the site when it changes
// (triggers.test.ts), and the site's workflow is not the agents' to change. So the site keeps its copy, and this keeps the two
// the same; ci runs it on every pull request, one that changes only dns/ too.
const NAMES_JSON = JSON.parse(read("dns/names.json")) as { domain: string; copies: Record<string, { name: string }>; front?: unknown };

describe("the domain", () => {
  it("is the dns stack's, with the same name for each copy", () => {
    expect(DOMAIN).toBe(NAMES_JSON.domain);
    expect(domain.copies).toEqual(Object.fromEntries(Object.entries(NAMES_JSON.copies).map(([id, { name }]) => [id, name])));
    expect(NAMES).toEqual({ aws: "aws.oplf.dev", azure: "azure.oplf.dev", gcp: "gcp.oplf.dev" });
    for (const id of SERVING) expect(NAMES[id], id).toMatch(/^[a-z0-9-]+\.oplf\.dev$/);
  });

  it("is named as the pages' own address only once the dns stack has the front door there", () => {
    // The dns stack's "front" describes the front door; it is there before the apex is, since only the owner's variable and an
    // approved dns run make the record, and the repo cannot know that. So it is needed for front, never enough: a person sets
    // front once the apex answers, and the deploy to AWS then asks it.
    if (FRONT) expect(NAMES_JSON.front, "dns/names.json has no front door").toBeTruthy();
    expect(FRONT).toBe(false);
    expect(canonical(false, "/es/proof/")).toBeUndefined();
    expect(canonical(true, "/es/proof/")).toBe("https://oplf.dev/es/proof/");
    expect(canonical(true, "/")).toBe("https://oplf.dev/");
  });
});

describe("the ways to keep the front door up", () => {
  it("has each of the three steps once, in order, and sources for what was only compared", () => {
    expect(WAYS.filter(({ step }) => step).map(({ step }) => step)).toEqual([1, 2, 3]);
    for (const way of WAYS) {
      if (way.source) expect(way.source, way.way.en).toMatch(/^https:\/\/[a-z0-9.-]+\//);
      if (!way.step) expect(way.source, way.way.en).toBeDefined();
      expect(way.month, way.way.en).toBeGreaterThanOrEqual(0);
    }
  });

  it("writes a price as each language does, and says when it is a sum or only the lowest", () => {
    const of = (month: number, kind?: "about" | "from") => (["en", "es", "fr"] as const).map((lang) => price({ ...WAYS[0]!, month, price: kind }, lang));
    expect(of(0)).toEqual(["0", "0", "0"]);
    expect(of(8.8, "about")).toEqual(["≈ 8.8", "≈ 8,8", "≈ 8,8"]);
    expect(of(5, "from")).toEqual(["≥ 5", "≥ 5", "≥ 5"]);
  });
});
