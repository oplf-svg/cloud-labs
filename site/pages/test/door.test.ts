import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import DOOR from "../../packages/core/data/arena.json";
import DOMAIN from "../../packages/core/data/domain.json";
import PLACES from "../../packages/core/data/places.json";
import { NAME, checkDoors, readState, startAnswer, whereAt } from "../src/arena/door.ts";

const fixture = (name: string) => JSON.parse(readFileSync(new URL(`../fixtures/door/${name}.json`, import.meta.url), "utf8"));
const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

describe("the arena's door", () => {
  it("has its two addresses in one file, each in AWS's form, or none", () => {
    const address = "https://abcdefghij0123456789.lambda-url.eu-west-2.on.aws";
    const other = "https://klmnopqrst0123456789.lambda-url.eu-west-2.on.aws";
    expect(() => checkDoors(DOOR)).not.toThrow();
    for (const [start, read] of [[null, null], [address, null], [null, address], [address, other]] as const) expect(() => checkDoors({ start, read })).not.toThrow();
    expect(() => checkDoors({ start: address, read: address })).toThrow(/one address/);
    for (const host of ["https://d111111abcdef8.cloudfront.net", "https://read.oplf.dev"]) {
      expect(() => checkDoors({ start: address, read: host }), host).not.toThrow();
      expect(() => checkDoors({ start: host, read: null }), host).toThrow();
    }
    for (const wrong of ["", "https://example.com/", "https://example.com/state", "https://*.cloudfront.net", "https://a.example:8443", "https://localhost", "https://a.example https://b.example", "https://a.example;", `${address}/`, address.replace("https", "http"), `x ${address}`]) {
      expect(() => checkDoors({ start: wrong, read: null }), wrong).toThrow();
      expect(() => checkDoors({ start: null, read: wrong }), wrong).toThrow();
    }
  });
  it("is asked only from the copy on AWS, and on the domain once it is known which copy answered", () => {
    expect(whereAt(PLACES.aws)).toBe("aws");
    expect(whereAt(`${DOMAIN.copies.aws}.${DOMAIN.domain}`)).toBe("aws");
    expect(whereAt(DOMAIN.domain)).toBe("domain");
    for (const host of [PLACES.azure, PLACES.gcp, `azure.${DOMAIN.domain}`, "localhost", `x.${PLACES.aws}`]) expect(whereAt(host), host).toBe("other");
  });
  it("lets the pages of AWS alone call it: not Azure's, not Google's", () => {
    for (const path of ["../../deploy/staticwebapp.config.json", "../../deploy/hosting.json"]) expect(read(path)).not.toContain("lambda-url");
    for (const path of ["../../deploy/staticwebapp.config.json", "../../deploy/hosting.json"]) for (const address of [DOOR.start, DOOR.read] as (string | null)[]) if (address) expect(read(path)).not.toContain(address);
    expect(read("../../infra/aws/main.tf")).toContain("core/data/arena.json");
    expect(read("../astro.config.mjs")).toContain("core/data/arena.json");
  });
});

describe("what the door says", () => {
  it("is open only if it says so in so many words", () => {
    expect(readState(fixture("closed"))).toMatchObject({ on: false, state: "free", left: 20, round: null });
    expect(readState(fixture("open"))).toMatchObject({ on: true, left: 19 });
    for (const on of ["true", 1, undefined, null]) expect(readState({ ...fixture("open"), on })?.on, String(on)).toBe(false);
  });
  it("takes the moment of writing from written, and from nothing else, in every state", () => {
    const { written, ...rest } = fixture("open");
    expect(readState(fixture("open"))).toMatchObject({ written: 1798459000, lease: 1798459600 });
    expect(readState({ ...rest, time: written })).toBeNull();
    expect(readState({ on: false, state: "stuck" })).toBeNull();
  });
  it("is nothing if it cannot be read", () => {
    for (const answer of [null, "{}", [], {}, { on: true }, { ...fixture("open"), state: "<b>" }, { ...fixture("open"), left: -1 }, { ...fixture("open"), written: "now" }, { ...fixture("open"), lease: undefined }, { error: "trouble" }]) expect(readState(answer), JSON.stringify(answer)).toBeNull();
  });
  it("names a round only in the form of a name", () => {
    expect(readState({ ...fixture("open"), round: "20261228-120004-e41jrq" })!.round).toBe("20261228-120004-e41jrq");
    for (const round of ["none", "../x", "20261228-120004-E41JRQ", "20261228-120004-e41jrq/x", 3]) expect(readState({ ...fixture("open"), round })!.round).toBeNull();
    expect(NAME.test("off")).toBe(false);
  });
  it("answers a start with a round or with a fixed word", () => {
    expect(startAnswer(202, { round: "20261228-120004-e41jrq" })).toEqual({ round: "20261228-120004-e41jrq" });
    expect(startAnswer(fixture("limit").status, fixture("limit").body)).toEqual({ refused: "yours" });
    for (const word of ["day", "busy"]) expect(startAnswer(409, { error: word })).toEqual({ refused: word });
    expect(startAnswer(503, { error: "off" })).toEqual({ refused: "off" });
    for (const [status, body] of [[202, {}], [202, { round: "<x>" }], [200, { round: "20261228-120004-e41jrq" }], [403, { error: "origin" }], [500, null], [409, { error: "<b>" }]] as const) expect(startAnswer(status, body)).toEqual({ refused: "trouble" });
  });

});
