import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import DOMAIN from "../../packages/core/data/domain.json";
import PLACES from "../../packages/core/data/places.json";
import RECEIVERS from "../../packages/core/data/receivers.json";
import { CLOUDS, MOST, PLACEHOLDERS, checkReceivers, filterLive, isFullLive, readAtOf, receiverFor } from "../src/live/receiver.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const LIVE = JSON.parse(read("../fixtures/receiver/live.json"));
const MANY = JSON.parse(read("../fixtures/receiver/live-51.json"));
const policy = (receiver: string) => `connect-src 'self' https://api.github.com ${receiver}`;

describe("L1, each copy reads its own cloud's receiver", () => {
  // Red until the release fills in every address, so that the placeholders can never be merged.
  it("names every receiver's real address", () => {
    expect(PLACEHOLDERS).toEqual([]);
  });

  it("picks the receiver by the address the page is served from, and none elsewhere", () => {
    expect(receiverFor(PLACES.azure)).toBe(RECEIVERS.azure);
    expect(receiverFor(PLACES.aws)).toBe(RECEIVERS.aws);
    // Google's copy reads its own once it is public; while it is off, it has no address, and "off" is none.
    expect(receiverFor(PLACES.gcp)).toBe(PLACES.gcp === "off" ? null : RECEIVERS.gcp);
    expect(receiverFor("oplf-cloud-labs.web.app")).toBe(PLACES.gcp === "oplf-cloud-labs.web.app" ? RECEIVERS.gcp : null);
    for (const host of ["localhost", "127.0.0.1", `x.${PLACES.azure}`, PLACES.azure.toUpperCase(), "", "off"]) expect(receiverFor(host), host).toBeNull();
    expect(new Set(Object.values(RECEIVERS)).size).toBe(3);
  });

  it("picks it by the copy's own name under the domain too, but not by the domain itself, which any copy may answer", () => {
    expect(CLOUDS.map((cloud) => receiverFor(`${DOMAIN.copies[cloud]}.${DOMAIN.domain}`))).toEqual(CLOUDS.map((cloud) => (PLACES[cloud] === "off" ? null : RECEIVERS[cloud])));
    expect(receiverFor("aws.oplf.dev")).toBe(RECEIVERS.aws);
    for (const host of [DOMAIN.domain, `www.${DOMAIN.domain}`, `x.aws.${DOMAIN.domain}`, `aws.${DOMAIN.domain}.example.com`, "aws", "AWS.oplf.dev"]) expect(receiverFor(host), host).toBeNull();
  });

  it("reads a receiver's answer through the same filter as GitHub's, newest first", () => {
    const runs = filterLive(LIVE);
    expect(runs.map((run) => [run.id, run.workflow, run.event, run.result, run.attempt, run.started])).toEqual([
      ["46147271161", "site", "push", "running", 2, null],
      ["46147271162", "ci", "pull_request", "unknown", 1, "2026-12-01T15:10:05Z"],
      ["46147271160", "nightly-destroy", "schedule", "success", 1, "2026-12-01T02:17:44Z"],
    ]);
    expect(isFullLive(LIVE)).toBe(false);
  });

  it("takes 50 runs at most, and says when the answer was that full", () => {
    expect(MOST).toBe(50);
    expect(filterLive(MANY)).toHaveLength(50);
    expect(isFullLive(MANY)).toBe(true);
  });

  it("trusts nothing it sends: names, paths, numbers and times", () => {
    const one = (patch: Record<string, unknown>) => filterLive({ ...LIVE, runs: [{ ...LIVE.runs[0], ...patch }] });
    expect(one({ workflow: "<img src=x onerror=alert(1)>" })[0]!.workflow).toBe("unknown");
    expect(one({ workflow: "../../evil" })[0]!.workflow).toBe("unknown");
    expect(one({ workflow: "deploy" })[0]!.workflow).toBe("unknown");
    expect(one({ event: "<b>" })[0]!.event).toBe("unknown");
    expect(one({ conclusion: "javascript:alert(1)" })[0]!.result).toBe("unknown");
    expect(one({ run: "46147271160" })).toEqual([]);
    expect(one({ run: -1 })).toEqual([]);
    expect(one({ created_at: "2026-12-01T02:17:41.5Z" })).toEqual([]);
    expect(one({ attempt: 1000 })[0]!.attempt).toBe(1);
    expect(() => filterLive({ ...LIVE, repository: "someone/else" })).toThrow("not about this repo");
    expect(() => filterLive({ ...LIVE, runs: "many" })).toThrow("no list of runs");
    expect(() => filterLive(null)).toThrow();
  });

  it("lets each copy call only its own receiver: the page names all, each copy's header only its own", () => {
    const config = read("../astro.config.mjs");
    expect(config).toContain("`connect-src 'self' https://api.github.com ${RECEIVERS.azure} ${RECEIVERS.aws} ${RECEIVERS.gcp}${DOORS}`");
    const azure = JSON.parse(read("../../deploy/staticwebapp.config.json")).globalHeaders["content-security-policy"];
    expect(azure).toBe(policy(RECEIVERS.azure));
    expect(azure).not.toContain(RECEIVERS.aws);
    expect(azure).not.toContain(RECEIVERS.gcp);
    for (const rule of JSON.parse(read("../../deploy/hosting.json")).headers) expect(rule.headers["content-security-policy"]).toBe(policy(RECEIVERS.gcp));
    const aws = read("../../infra/aws/headers.js");
    expect(aws).toContain(`const policy = "${policy("/* receiver *//* door */")}";`);
    expect(aws).not.toContain(RECEIVERS.azure);
    expect(aws).not.toContain(RECEIVERS.gcp);
    expect(read("../../infra/aws/main.tf")).toContain('receiver = jsondecode(file("${path.module}/../../packages/core/data/receivers.json")).aws');
  });

  it("sets the header that CloudFront's function adds on every answer, with the receiver filled in", async () => {
    const code = read("../../infra/aws/headers.js").replace('/* receiver *//* door */"', `${RECEIVERS.aws}"`);
    const handler = new Function(`${code}; return handler;`)() as (event: { response: { headers: Record<string, { value: string }> } }) => { headers: Record<string, { value: string }> };
    const answer = handler({ response: { headers: { "content-type": { value: "text/html" } } } });
    expect(answer.headers["content-security-policy"]).toEqual({ value: policy(RECEIVERS.aws) });
    expect(answer.headers["content-type"]).toEqual({ value: "text/html" });
    expect(answer.headers["x-copy"]).toEqual({ value: "aws" });
  });

  it("adds the arena's two addresses to the policy of the copy on AWS, once there are any", () => {
    const doors = "https://abcdefghij0123456789.lambda-url.eu-west-2.on.aws https://klmnopqrst0123456789.lambda-url.eu-west-2.on.aws";
    const code = read("../../infra/aws/headers.js").replace('/* receiver *//* door */"', `${RECEIVERS.aws} ${doors}"`);
    const handler = new Function(`${code}; return handler;`)() as (event: { response: { headers: object } }) => { headers: Record<string, { value: string }> };
    expect(handler({ response: { headers: {} } }).headers["content-security-policy"]!.value).toBe(`${policy(RECEIVERS.aws)} ${doors}`);
    expect(read("../../infra/aws/tests/site.tftest.hcl")).toContain("core/data/arena.json");
  });

  it("has every copy say which copy it is, with a header of the site's own, on every answer", () => {
    // Behind the front door, the clouds' own headers tell apart AWS alone; this one is the site's, and the same on all three.
    expect(JSON.parse(read("../../deploy/staticwebapp.config.json")).globalHeaders["x-copy"]).toBe("azure");
    const rules = JSON.parse(read("../../deploy/hosting.json")).headers;
    expect(rules.length).toBeGreaterThan(0);
    for (const rule of rules) expect(rule.headers["x-copy"]).toBe("gcp");
    expect(read("../../infra/aws/headers.js")).toContain("response.headers['x-copy'] = { value: 'aws' };");
  });

  it("stops at receivers that are not addresses, or one address for two clouds", () => {
    const gcp = "https://c.example.org";
    expect(() => checkReceivers({ aws: "https://a.example.org", azure: "https://a.example.org", gcp })).toThrow("aws and azure have one address");
    expect(() => checkReceivers({ aws: "https://a.example.org", azure: "https://b.example.org", gcp: "https://b.example.org" })).toThrow("azure and gcp have one address");
    expect(() => checkReceivers({ aws: gcp, azure: "https://b.example.org", gcp })).toThrow("aws and gcp have one address");
    expect(() => checkReceivers({ aws: "http://a.example.org", azure: "https://b.example.org", gcp })).toThrow("aws");
    expect(() => checkReceivers({ aws: "https://a.example.org/live", azure: "https://b.example.org", gcp })).toThrow("aws");
    expect(() => checkReceivers({ aws: "https://a.example.org", azure: "https://b.example.org", gcp: "https://c.example.org/" })).toThrow("gcp");
    expect(() => checkReceivers({ aws: "https://a.example.org", azure: "https://b.example.org", gcp })).not.toThrow();
  });

  it("takes the receiver's own time, to the second, and nothing else as one", () => {
    expect(readAtOf(LIVE)).toBe("2026-12-01T15:22:03Z");
    expect(readAtOf({ read_at: "2026-12-01T15:22:03Z" })).toBe("2026-12-01T15:22:03Z");
    for (const read of ["2026-02-31T00:00:00Z", "2026-12-01 15:22:03Z", "<b>", 5, null, "2026-12-01T15:22:03.1234567890Z"]) expect(() => readAtOf({ read_at: read }), String(read)).toThrow("time of its own");
  });

  it("sets what anyone sends as text, never as HTML, in every script of /live/", () => {
    for (const name of ["client.ts", "view.ts", "feed.ts", "receiver.ts"]) {
      expect(read(`../src/live/${name}`), name).not.toMatch(/\.(?:innerHTML|outerHTML)\b|insertAdjacentHTML|document\.write|createContextualFragment|setHTMLUnsafe/);
    }
  });

  it("knows every cloud of the site, and their addresses", () => {
    expect(CLOUDS.toSorted()).toEqual(Object.keys(PLACES).toSorted());
    expect(Object.keys(RECEIVERS).toSorted()).toEqual(Object.keys(PLACES).toSorted());
  });
});
