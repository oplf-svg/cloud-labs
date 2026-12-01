import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import deploys from "../../packages/core/data/deploys.json";
import places from "../../packages/core/data/places.json";
import { COPIES, ON, copiesOf, onlyOn } from "../src/text/places.ts";
import { WORDS } from "../src/text/recordings.ts";
import { WORLD } from "../src/text/stages.ts";
import { LANGS } from "../src/text/types.ts";

const read = (path: string) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
// The same forms that a deploy asks of the host it got.
const FORMS: Record<string, string> = { aws: "[a-z0-9]{8,20}\\.cloudfront\\.net", azure: "[a-z0-9-]{1,60}\\.(?:[0-9]+\\.)?azurestaticapps\\.net" };

describe("where the copies are", () => {
  it("has an address for every copy, or says that it is off", () => {
    expect(Object.keys(places)).toEqual(WORLD.site);
    for (const [id, host] of Object.entries(places)) expect(host, id).toMatch(new RegExp(`^(?:off|${FORMS[id]})$`));
    expect(ON.length).toBeGreaterThan(0);
  });

  it("are where the newest deploy on file says it put each copy that is on", () => {
    const hosts: Record<string, string> = Object.assign({}, ...deploys.runs.map((run) => run.hosts));
    for (const [id, host] of Object.entries(places)) expect(host, id).toBe(hosts[id] ?? "off");
    // Taken one deploy after the other, so the newest one decides for each copy.
    expect(deploys.runs.map(({ number, attempt }) => number * 100 + attempt)).toEqual(deploys.runs.map(({ number, attempt }) => number * 100 + attempt).toSorted((a, b) => a - b));
  });

  it("asks for the same form as a deploy does", () => {
    for (const form of Object.values(FORMS)) expect(read("deploy/deploy.py")).toContain(form);
    for (const host of ["AWS_HOST", "example.com", "d111111abcdef8.cloudfront.net.example.com", "d111111abcdef8.cloudfront.net/", "https://d111111abcdef8.cloudfront.net"]) expect(host).not.toMatch(new RegExp(`^(?:off|${FORMS["aws"]})$`));
    expect("d111111abcdef8.cloudfront.net").toMatch(new RegExp(`^(?:off|${FORMS["aws"]})$`));
  });

  it("names one copy for each cloud that serves the site, and gives no address for one that is off", () => {
    const both = { aws: "a.cloudfront.net", azure: "b.azurestaticapps.net" };
    expect(copiesOf(both, ["aws", "azure"])).toEqual([{ id: "aws", host: "a.cloudfront.net" }, { id: "azure", host: "b.azurestaticapps.net" }]);
    expect(copiesOf({ ...both, aws: "off" }, ["aws", "azure"])).toEqual([{ id: "aws" }, { id: "azure", host: "b.azurestaticapps.net" }]);
    expect(() => copiesOf(both, ["aws"])).toThrow(/azure does not serve/);
    expect(() => copiesOf({ aws: "a.cloudfront.net" }, ["aws", "azure"])).toThrow(/copy on azure/);
    expect(() => copiesOf({ ...both, azure: "" }, ["aws", "azure"])).toThrow(/copy on azure/);
    expect(COPIES.map(({ id }) => id)).toEqual(WORLD.site);
    expect([onlyOn(copiesOf(both, ["aws", "azure"])), onlyOn(copiesOf({ ...both, aws: "off" }, ["aws", "azure"])), ON]).toEqual([["aws", "azure"], ["azure"], onlyOn(COPIES)]);
  });

  it("is on the page: one link to each copy and to its list, and the words about plans only if all are on", () => {
    const page = read("pages/src/pages/[...lang]/how.astro");
    for (const part of ["how.places.built(named(ON, lang), ON.length === 1)", "{ON.length === COPIES.length && <p>{how.places.plan}</p>}", "href={`https://${host}${to(lang)}`}", "href={`https://${host}/files.txt`}", ") : how.places.off(named([id], lang))}"]) expect(page, part).toContain(part);
    expect(read("pages/src/layouts/Page.astro")).toContain("{words.footer.served(named(ON, lang))}");
    for (const lang of LANGS) for (const said of [WORDS[lang].how.places.built("Somewhere Else", true), WORDS[lang].how.places.copy("Somewhere Else"), WORDS[lang].how.places.off("Somewhere Else"), WORDS[lang].footer.served("Somewhere Else")]) expect(said, lang).toContain("Somewhere Else");
    expect([true, false].map((one) => WORDS.es.how.places.built("X", one).includes("lo sirve X"))).toEqual([true, false]);
  });
});
