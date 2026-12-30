import { readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { SPECS, without } from "./ran.mjs";

const report = (status) => ({ suites: SPECS.map((file) => ({ specs: [], suites: [{ specs: [{ file, tests: [{ status: status(file) }] }] }] })) });

describe("the browser tests", () => {
  it("are the files that are expected, the look at each cloud's pages among them", () => {
    expect(readdirSync(new URL("../e2e/", import.meta.url)).filter((name) => name.endsWith(".spec.ts")).toSorted()).toEqual(SPECS);
    expect(SPECS).toContain("seen.spec.ts");
  });

  it("are missed when a file ran nothing, or skipped all of it", () => {
    expect(without(report(() => "expected"))).toEqual([]);
    expect(without(report((file) => (file === "seen.spec.ts" ? "skipped" : "expected")))).toEqual(["seen.spec.ts"]);
    expect(without({ suites: [] })).toEqual(SPECS);
  });
});
