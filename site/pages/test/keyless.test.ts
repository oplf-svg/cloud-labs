import { describe, expect, it } from "vitest";
import { crossings } from "../src/pictures/blueprint.ts";
import { WIDTH } from "../src/pictures/draw.ts";
import { checkEnvironments, subjectsOf, trustOf, type Subject } from "../src/pictures/keyless.ts";
import { BOOTSTRAP_JSON, COST, RESOURCES, STACK_FILES, SUBJECTS, WORKFLOWS } from "../src/pictures/lab.ts";
import { keys } from "../src/pictures/pictures.ts";
import type { Resource } from "../src/pictures/resources.ts";
import type { Job } from "../src/pictures/workflows.ts";
import { LANGS } from "../src/text/types.ts";

const TIERS = subjectsOf([SUBJECTS]);
const [COSTS] = subjectsOf([COST]) as [Subject];
/** Every subject that the bootstrap trusts, as its code reads them. */
const { subjects: ALL } = trustOf(RESOURCES, STACK_FILES, BOOTSTRAP_JSON);
const trusted = (resources: Resource[], files = STACK_FILES, json = BOOTSTRAP_JSON) => trustOf(resources, files, json);
/** The same resources, with the lines of one block's body changed. */
const edit = (type: string, name: string, change: (body: string[]) => string[], resources = RESOURCES): Resource[] =>
  resources.map((one) => (one.type === type && one.name === name ? { ...one, body: change(one.body) } : one));
const job = (id: string, environment: string | null, clouds: string[]): Job => ({ id, needs: [], environment, secrets: [], clouds, deploys: false, reads: [], condition: null });
const texts = (lang: (typeof LANGS)[number]) => {
  const { plan, steps, rows } = keys(lang);
  return [...plan.shapes.flatMap((shape) => shape.lines.map((line) => line.text)), ...steps.flatMap((step) => [step.from, step.to, step.label, ...step.evidence]), ...rows.flat()];
};

describe("A1, how GitHub reaches each cloud without a key", () => {
  it("has a row for every subject that the bootstrap trusts, and no other", () => {
    // subjects.json and cost.json for every cloud, and each receiver's own file for its cloud alone.
    const files = Object.values(BOOTSTRAP_JSON).filter((data) => Object.values(data as object).every((tiers) => typeof tiers === "object" && Object.values(tiers as object).every((one) => typeof one === "string" && one.startsWith("repo:"))));
    const subjects = files.flatMap((data) => Object.entries(data as Record<string, Record<string, string>>).flatMap(([repo, tiers]) => Object.keys(tiers).map((tier) => `${repo}/${tier}`)));
    expect(ALL.map((one) => `${one.repo}/${one.tier}`).toSorted()).toEqual(subjects.toSorted());
    expect(ALL.map((one) => `${one.repo}/${one.tier}`)).toEqual(expect.arrayContaining([...TIERS, COSTS].map((one) => `${one.repo}/${one.tier}`)));
    for (const lang of LANGS) {
      const { rows } = keys(lang);
      expect(rows.map(([repo, environment]) => `${repo}/${environment}`).toSorted()).toEqual(ALL.map((one) => `${one.repo}/${one.environment}`).toSorted());
    }
  });

  it("has a row for every AWS role and every Azure credential that trusts GitHub, so that none can be left out", () => {
    const { rows } = keys("en");
    const roles = RESOURCES.filter((one) => one.stack === "bootstrap/aws" && one.type === "aws_iam_role" && one.body.some((line) => /:sub"\s*=/.test(line)));
    const named = rows.map((row) => row[2]);
    for (const role of roles) {
      const name = /^\s*name\s*=\s*"([^"]+)"/.exec(role.body.find((line) => /^\s*name\s*=/.test(line))!)![1]!;
      if (role.many) expect(named.filter((one) => one !== "—" && !/^gha-cloud-labs-(?:cost|live-aws)$/.test(one!)).length, role.name).toBe(TIERS.length);
      else expect(named, role.name).toContain(name);
    }
    const credentials = RESOURCES.filter((one) => one.stack === "bootstrap/azure" && one.type === "azurerm_federated_identity_credential");
    expect(credentials.length).toBeGreaterThanOrEqual(3);
    expect(rows.filter((row) => row[3] !== "—")).toHaveLength(TIERS.length + credentials.filter((one) => !one.many).length);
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

  it("names each identity as the Terraform code makes it, and — where a cloud does not trust the subject", () => {
    const { rows } = keys("en");
    const by = Object.fromEntries(rows.map(([repo, environment, ...rest]) => [`${repo}/${environment}`, rest]));
    for (const one of TIERS) expect(by[`${one.repo}/${one.environment}`]).toEqual([`gha-${one.repo}-${one.tier}`, `id-gha-${one.repo}-${one.tier}`, one.tier]);
    expect(by["cloud-labs/cost"]).toEqual(["gha-cloud-labs-cost", "id-gha-cloud-labs-cost", "none"]);
    // Each receiver's deploy, by its own cloud alone (read by a person from bootstrap/aws/live.tf and bootstrap/azure/live.tf).
    expect(by["cloud-labs/live"]).toEqual(["—", "id-gha-cloud-labs-live", "—"]);
    expect(by["cloud-labs/live-aws"]).toEqual(["gha-cloud-labs-live-aws", "—", "—"]);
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

  it("stops where a cloud's code no longer says what its label says, or names a subject it cannot follow", () => {
    expect(() => trusted(edit("aws_iam_role", "ci", (body) => body.filter((line) => !line.includes(':ref"'))))).toThrow("0 lines");
    expect(() => trusted(edit("aws_iam_role", "live_aws", (body) => body.filter((line) => !line.includes(':ref"'))))).toThrow("0 lines");
    expect(() => trusted(edit("azurerm_federated_identity_credential", "ci", (body) => body.map((line) => line.replace("each.value.subject", "var.any"))))).toThrow("cannot follow");
    expect(() => trusted(edit("azurerm_federated_identity_credential", "live", (body) => body.map((line) => line.replace("local.live_subject", "local.other_subject"))))).toThrow("0 definitions of local.other_subject");
    expect(() => trusted(edit("google_iam_workload_identity_pool_provider", "github", (body) => body.map((line) => line.replace("Accepts 16", "Accepts 17"))))).toThrow("16 subjects");
    expect(() => trusted(edit("aws_iam_role", "ci", (body) => body.map((line) => line.replace("-${each.value.tier}", ""))))).toThrow("repo and tier");
    expect(() => trusted(RESOURCES.map((one) => (one.type === "azurerm_user_assigned_identity" && one.name === "ci" ? { ...one, many: "for_each = toset([])" } : one)))).toThrow("one for each subject");
    // A role more that trusts GitHub is followed, and stops the build if its subject's file is not there.
    const more = { ...RESOURCES.find((one) => one.type === "aws_iam_role" && one.name === "cost")!, name: "more", body: ['  name = "gha-more"', '          "${local.issuer}:sub" = local.more_subject', '          "${local.issuer}:ref" = "refs/heads/main"'] };
    expect(() => trusted([...RESOURCES, more])).toThrow("0 definitions of local.more_subject");
    const aws = "bootstrap/aws/live.tf";
    expect(() => trusted([...RESOURCES, more], { ...STACK_FILES, [aws]: `${STACK_FILES[aws]}\nlocals {\n  more_subject = jsondecode(file("\${path.module}/../more.json"))["cloud-labs"]["more"]\n}\n` })).toThrow("reads more.json, which the pictures do not have");
    const gcp = "bootstrap/gcp/identities.tf";
    expect(() => trusted(RESOURCES, { ...STACK_FILES, [gcp]: STACK_FILES[gcp]!.replace('&& assertion.ref == \\"refs/heads/main\\"', "") })).toThrow("to main");
    expect(() => trusted(RESOURCES, { ...STACK_FILES, [gcp]: STACK_FILES[gcp]!.replace("[local.cost_subject]", "[local.cost_subject, local.live_subject]") })).toThrow("other subjects");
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
    // Every file of bootstrap/ that the code reads a subject from, and no other.
    for (const lang of LANGS) expect(keys(lang).files.map(({ file }) => file), lang).toEqual(["subjects.json", "cost.json", "live-aws.json", "live.json", WORDS[lang].how.run.joined(Object.keys(STACK_FILES).length)]);
    expect(keys("en").files.slice(0, 4).map(({ print }) => print)).toEqual(["subjects", "cost", "live-aws", "live"].map((name) => sha(`../../../bootstrap/${name}.json`)));
    // In the order of the files: the tiers first, then cost, then the receivers'.
    expect(keys("en").rows.map(([repo, environment]) => `${repo}/${environment}`).slice(-3)).toEqual(["cloud-labs/cost", "cloud-labs/live-aws", "cloud-labs/live"]);
  });
});
