import { describe, expect, it } from "vitest";
import { crossings } from "../src/pictures/blueprint.ts";
import { WIDTH } from "../src/pictures/draw.ts";
import { checkEnvironments, subjectsOf, trustOf, type Subject } from "../src/pictures/keyless.ts";
import { COST, RESOURCES, STACK_FILES, SUBJECTS, WORKFLOWS } from "../src/pictures/lab.ts";
import { keys } from "../src/pictures/pictures.ts";
import type { Resource } from "../src/pictures/resources.ts";
import type { Job } from "../src/pictures/workflows.ts";
import { LANGS } from "../src/text/types.ts";

const TIERS = subjectsOf([SUBJECTS]);
const [COSTS] = subjectsOf([COST]) as [Subject];
const ALL = [...TIERS, COSTS];
/** The same resources, with the lines of one block's body changed. */
const edit = (type: string, name: string, change: (body: string[]) => string[], resources = RESOURCES): Resource[] =>
  resources.map((one) => (one.type === type && one.name === name ? { ...one, body: change(one.body) } : one));
const job = (id: string, environment: string | null, clouds: string[]): Job => ({ id, needs: [], environment, secrets: [], clouds, deploys: false, reads: [], condition: null });
const texts = (lang: (typeof LANGS)[number]) => {
  const { plan, steps, rows } = keys(lang);
  return [...plan.shapes.flatMap((shape) => shape.lines.map((line) => line.text)), ...steps.flatMap((step) => [step.from, step.to, step.label, ...step.evidence]), ...rows.flat()];
};

describe("A1, how GitHub reaches each cloud without a key", () => {
  it("has a row for every subject of subjects.json and cost.json, and no other", () => {
    const subjects = [...Object.entries(SUBJECTS).flatMap(([repo, tiers]) => Object.keys(tiers).map((tier) => `${repo}/${tier}`)), ...Object.entries(COST).flatMap(([repo, tiers]) => Object.keys(tiers).map((tier) => `${repo}/${tier}`))];
    expect(subjects).toHaveLength(16);
    for (const lang of LANGS) {
      const { rows } = keys(lang);
      expect(rows.map(([repo, environment]) => `${repo}/${environment}`).toSorted()).toEqual(ALL.map((one) => `${one.repo}/${one.environment}`).toSorted());
    }
  });

  it("draws each environment once, with the repos that have a subject for it", () => {
    const { plan } = keys("en");
    const boxes = plan.shapes.filter((shape) => shape.id.startsWith("env-"));
    expect(boxes.map((shape) => shape.id.slice(4)).toSorted()).toEqual([...new Set(ALL.map((one) => one.environment))].toSorted());
    for (const shape of boxes) {
      const repos = ALL.filter((one) => one.environment === shape.id.slice(4)).map((one) => one.repo);
      expect(shape.lines.map((line) => line.text).join(" "), shape.id).toContain(repos.length === 1 ? repos[0]! : `${repos.length} repos`);
    }
  });

  it("names each identity as the Terraform code makes it", () => {
    const { rows } = keys("en");
    for (const [repo, environment, aws, azure, gcp] of rows) {
      const subject = ALL.find((one) => one.repo === repo && one.environment === environment)!;
      if (subject === COSTS) expect([aws, azure, gcp]).toEqual(["gha-cloud-labs-cost", "id-gha-cloud-labs-cost", "none"]);
      else expect([aws, azure, gcp]).toEqual([`gha-${repo}-${subject.tier}`, `id-gha-${repo}-${subject.tier}`, subject.tier]);
    }
  });

  it("shows no number that GitHub gives the owner or a repo", () => {
    for (const lang of LANGS) for (const text of texts(lang)) expect(text, text).not.toMatch(/\d{5,}|@/);
  });

  it("quotes for each label lines that are in the code", () => {
    const { steps } = keys("en");
    expect(steps.map((step) => step.to)).toEqual(["AWS (AWS IAM)", "Azure (Microsoft Entra ID)", "Google Cloud (Workload Identity Federation)"]);
    for (const step of steps) {
      expect(step.evidence.length, step.to).toBeGreaterThan(0);
      for (const said of step.evidence) {
        const [where, ...rest] = said.split(": ");
        // A local of a file, quoted with the file's path.
        if (where!.endsWith(".tf")) {
          expect(STACK_FILES[where!]!.split("\n").map((line) => line.trim().replace(/\s+=\s+/, " = ")), said).toContain(rest.join(": "));
          continue;
        }
        const [type, name] = where!.split(".");
        const block = RESOURCES.find((one) => one.type === type && one.name === name)!;
        expect(block.body.map((line) => line.trim().replace(/\s+=\s+/, " = ")), said).toContain(rest.join(": "));
      }
    }
  });

  it("stops at a subject of another form, of another repo, or twice", () => {
    expect(() => subjectsOf([{ a: { plan: "repo:oplf-svg@1/a@2:environment:plan:ref:refs/heads/dev" } }])).toThrow("exact form");
    expect(() => subjectsOf([{ a: { plan: "repo:oplf-svg@1/b@2:environment:plan:ref:refs/heads/main" } }])).toThrow("exact form");
    expect(() => subjectsOf([{ a: { plan: "repo:oplf-svg@1/a@2:environment:plan:ref:refs/heads/main" } }, { a: { plan: "repo:oplf-svg@1/a@2:environment:plan:ref:refs/heads/main" } }])).toThrow("twice");
  });

  it("stops at a job of a workflow that signs in from an environment with no subject, or from none", () => {
    expect(() => checkEnvironments("cloud-labs", WORKFLOWS.flatMap(({ jobs }) => jobs), ALL)).not.toThrow();
    expect(() => checkEnvironments("cloud-labs", [job("x", "staging", ["aws"])], ALL)).toThrow("no subject");
    expect(() => checkEnvironments("cloud-labs", [job("x", null, ["azure"])], ALL)).toThrow("without an environment");
    expect(() => checkEnvironments("cloud-labs", [job("x", null, [])], ALL)).not.toThrow();
    // A subject that is gone takes its environment's jobs with it.
    expect(() => checkEnvironments("cloud-labs", WORKFLOWS.flatMap(({ jobs }) => jobs), ALL.filter((one) => one.environment !== "plan"))).toThrow("no subject");
  });

  it("stops where a cloud's code no longer says what its label says", () => {
    expect(() => trustOf(edit("aws_iam_role", "ci", (body) => body.filter((line) => !line.includes(':ref"'))), ALL, COSTS, STACK_FILES)).toThrow("0 lines");
    expect(() => trustOf(edit("azurerm_federated_identity_credential", "ci", (body) => body.map((line) => line.replace("each.value.subject", "var.any"))), ALL, COSTS, STACK_FILES)).toThrow("0 lines");
    expect(() => trustOf(edit("google_iam_workload_identity_pool_provider", "github", (body) => body.map((line) => line.replace("Accepts 16", "Accepts 17"))), ALL, COSTS, STACK_FILES)).toThrow("16 subjects");
    expect(() => trustOf(edit("aws_iam_role", "ci", (body) => body.map((line) => line.replace("-${each.value.tier}", ""))), ALL, COSTS, STACK_FILES)).toThrow("repo and tier");
    expect(() => trustOf(RESOURCES.map((one) => (one.type === "azurerm_user_assigned_identity" && one.name === "ci" ? { ...one, many: "for_each = toset([])" } : one)), ALL, COSTS, STACK_FILES)).toThrow("one for each subject");
    expect(() => trustOf(RESOURCES.filter((one) => !(one.type === "aws_iam_role" && one.name === "cost")), ALL, COSTS, STACK_FILES)).toThrow("aws_iam_role.cost");
    const gcp = "bootstrap/gcp/identities.tf";
    expect(() => trustOf(RESOURCES, ALL, COSTS, { ...STACK_FILES, [gcp]: STACK_FILES[gcp]!.replace('&& assertion.ref == \\"refs/heads/main\\"', "") })).toThrow("to main");
  });

  it("is laid out within 288, with no link through a box, and with the icon only where it is on", () => {
    for (const lang of LANGS) {
      const { plan } = keys(lang);
      expect(crossings(plan)).toEqual([]);
      for (const shape of plan.shapes) expect(shape.x >= 0 && shape.x + shape.w <= WIDTH, shape.id).toBe(true);
      expect(plan.links.map((link) => link.to)).toEqual(["identity-aws", "identity-azure", "identity-gcp"]);
      expect(plan.shapes.filter((shape) => shape.icon).map((shape) => shape.id)).toEqual(["identity-aws"]);
      expect(keys(lang, undefined, false).plan.shapes.filter((shape) => shape.icon)).toEqual([]);
    }
  });
});

describe("A1's boxes", () => {
  it("never break a name of an environment or a repo", () => {
    for (const lang of LANGS) {
      for (const shape of keys(lang).plan.shapes.filter((one) => one.id.startsWith("env-"))) expect(shape.lines[0]!.text, shape.id).toBe(shape.id.slice(4));
    }
  });
});

describe("A1's files", () => {
  it("are each named with the start of its SHA-256", async () => {
    const { createHash } = await import("node:crypto");
    const { readFileSync } = await import("node:fs");
    const { STACK_FILES } = await import("../src/pictures/lab.ts");
    const { WORDS } = await import("../src/text/recordings.ts");
    const sha = (path: string) => createHash("sha256").update(readFileSync(new URL(path, import.meta.url), "utf8")).digest("hex").slice(0, 12);
    for (const lang of LANGS) expect(keys(lang).files.map(({ file }) => file), lang).toEqual(["subjects.json", "cost.json", WORDS[lang].how.run.joined(Object.keys(STACK_FILES).length)]);
    expect(keys("en").files.slice(0, 2).map(({ print }) => print)).toEqual([sha("../../../bootstrap/subjects.json"), sha("../../../bootstrap/cost.json")]);
  });
});
