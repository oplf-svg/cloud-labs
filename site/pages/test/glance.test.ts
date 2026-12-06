import { existsSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import PLACES from "../../packages/core/data/places.json";
import { CLAIMS } from "../src/text/claims.ts";
import { BUILDING, COPIES, LIVE, RECEIVERS, SKILLS } from "../src/text/glance.ts";

const links = [...LIVE.flatMap((item) => item.links), ...SKILLS.flatMap((row) => row.evidence)].map(({ href }) => href);
const LABS = "https://github.com/oplf-svg/cloud-labs/";

describe("/at-a-glance/", () => {
  it("points to files and folders of this repo that exist", () => {
    const mine = links.filter((href) => /^https:\/\/github\.com\/oplf-svg\/cloud-labs\/(blob|tree)\/main\//.test(href));
    expect(mine.length).toBeGreaterThan(5);
    for (const href of mine) expect(existsSync(new URL(`../../../${href.replace(/^.*\/(?:blob|tree)\/main\//, "")}`, import.meta.url)), href).toBe(true);
  });

  it("points to claims that are on the page of proof", () => {
    const ids = new Set(CLAIMS.map((claim) => claim.id));
    const anchors = links.filter((href) => href.startsWith("/proof/#"));
    expect(anchors.length).toBeGreaterThan(3);
    for (const href of anchors) expect(ids.has(href.slice("/proof/#".length)), href).toBe(true);
  });

  it("links only to this site, to GitHub at a fixed place, or to the copies and receivers on file", () => {
    const hosts = new Set([...COPIES.map(({ host }) => host), ...Object.values(RECEIVERS).map((url) => new URL(url).host)]);
    for (const href of links) {
      if (href.startsWith("/")) continue;
      const url = new URL(href);
      expect(url.protocol, href).toBe("https:");
      if (url.host === "github.com") expect(href, href).toMatch(new RegExp(`^(${LABS}(blob|tree)/main/|${LABS}(pull|actions/runs)/\\d+$|https://github\\.com/oplf-svg/webhook-platform/(blob/[0-9a-f]{40}/|pull/\\d+$))`));
      else expect(hosts.has(url.host), href).toBe(true);
    }
  });

  it("shows every copy and every receiver, each link in its cloud's colour", () => {
    expect(COPIES.map(({ cloud }) => cloud)).toEqual(["aws", "azure", "gcp"]);
    for (const { host } of COPIES) expect(host).toMatch(/^[a-z0-9.-]+$/);
    expect(Object.keys(RECEIVERS).sort()).toEqual(["aws", "azure", "gcp"]);
    // The addresses that the newest deploy named, the same as the pages' own list of the copies.
    expect(Object.fromEntries(COPIES.map(({ cloud, host }) => [cloud, host]))).toEqual(PLACES);
    for (const id of ["copies", "live", "receivers"]) {
      const links = LIVE.find((item) => item.id === id)!.links.filter((link) => !link.href.startsWith("/"));
      expect(links.map((link) => link.cloud).toSorted(), id).toEqual(["aws", "azure", "gcp"]);
      for (const link of links) expect(new URL(link.href).host, id).toBe(link.cloud && id === "receivers" ? new URL(RECEIVERS[link.cloud as "aws"]).host : PLACES[link.cloud as "aws"]);
    }
    const page = readFileSync(new URL("../src/pages/[...lang]/at-a-glance.astro", import.meta.url), "utf8");
    expect(page).toContain("<a href={go(link.href)} data-cloud={link.cloud}>");
    expect(readFileSync(new URL("../src/styles/site.css", import.meta.url), "utf8")).toContain("ul.inline a[data-cloud] { color: var(--accent); text-decoration-color: var(--accent); }");
  });

  it("names the repos that are being built, and counts the claims rather than saying a number", () => {
    expect(BUILDING.map(({ repo }) => repo)).toEqual(["k8s-platform-lab", "ai-ops-agent", "event-pipeline-lab"]);
    const page = readFileSync(new URL("../src/pages/[...lang]/at-a-glance.astro", import.meta.url), "utf8");
    expect(page).toContain("glance.claims.stand(countOf(CLAIMS), CLAIMS.length)");
  });

  it("is in the menu and on the home page", () => {
    expect(readFileSync(new URL("../src/layouts/Page.astro", import.meta.url), "utf8")).toContain('path: "/at-a-glance/"');
    expect(readFileSync(new URL("../src/pages/[...lang]/index.astro", import.meta.url), "utf8")).toContain('to(lang, "/at-a-glance/")');
  });
});

describe("links say where they go in words", () => {
  it("names no link on this page by its address", () => {
    const hosts = [...COPIES.map(({ host }) => host), ...Object.values(RECEIVERS).map((url) => new URL(url).host)];
    for (const item of LIVE) for (const link of item.links) for (const lang of ["en", "es", "fr"] as const) for (const host of hosts) expect(link.text[lang], link.href).not.toContain(host);
  });

  it("gives every claim a short name of its own, so no two links to claims read the same", () => {
    for (const lang of ["en", "es", "fr"] as const) {
      const names = CLAIMS.map((claim) => claim.name[lang]);
      expect(new Set(names).size, lang).toBe(CLAIMS.length);
      for (const name of names) expect(name.length, name).toBeLessThanOrEqual(50);
    }
  });
});
