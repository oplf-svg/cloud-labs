import { describe, expect, it } from "vitest";
import { mustBeThisBuild } from "./look-at.mjs";

const ENV = { GITHUB_REPOSITORY: "owner/repo", GITHUB_RUN_ID: "1", GITHUB_RUN_NUMBER: "7" };
const github = (jobs, newest = 7) => async (url) => ({ ok: true, json: async () => (url.includes("/jobs") ? { jobs } : { workflow_runs: [{ run_number: newest }] }) });

describe("whether a live copy has to list this run's files", () => {
  it.each([["aws", "deploy-aws"], ["azure", "deploy-azure"], ["gcp", "release-gcp"]])("%s: by what became of %s", async (cloud, name) => {
    expect(await mustBeThisBuild(cloud, ENV, github([{ name, conclusion: "success" }]))).toBe(true);
    for (const conclusion of ["skipped", "failure", "cancelled"]) expect(await mustBeThisBuild(cloud, ENV, github([{ name, conclusion }]))).toBe(false);
  });

  it("does not once a newer push has a run", async () => {
    expect(await mustBeThisBuild("aws", ENV, github([{ name: "deploy-aws", conclusion: "success" }], 8))).toBe(false);
  });

  it("asks with the run's token where there is one, and without a header where there is none", async () => {
    const asked = [];
    const send = async (url, options) => { asked.push(options.headers); return github([{ name: "deploy-aws", conclusion: "success" }])(url); };
    await mustBeThisBuild("aws", { ...ENV, GITHUB_TOKEN: "t" }, send);
    await mustBeThisBuild("aws", ENV, send);
    expect(asked).toEqual([{ Authorization: "Bearer t" }, { Authorization: "Bearer t" }, {}, {}]);
  });

  it("does when GitHub does not say", async () => {
    expect(await mustBeThisBuild("aws", ENV, async () => ({ ok: false, status: 403 }))).toBe(true);
    expect(await mustBeThisBuild("aws", ENV, async () => { throw new Error("no line"); })).toBe(true);
  });
});
