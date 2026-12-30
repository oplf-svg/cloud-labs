import { describe, expect, it } from "vitest";
import { crossings } from "../src/pictures/blueprint.ts";
import { WIDTH } from "../src/pictures/draw.ts";
import { checkEnvironments, hub, HUB_WIDTH, subjectsOf, trustOf, type Subject } from "../src/pictures/keyless.ts";
import type { Shape } from "../src/pictures/blueprint.ts";
import { readFileSync } from "node:fs";
import { WORDS } from "../src/text/recordings.ts";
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
      if (role.many) expect(named.filter((one) => one !== "—" && !/^gha-cloud-labs-(?:arena|cost|live-aws|dns|undo|think|site)$/.test(one!)).length, role.name).toBe(TIERS.length);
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
    expect(() => trusted(edit("google_iam_workload_identity_pool_provider", "github", (body) => body.map((line) => line.replace("Accepts 18", "Accepts 19"))))).toThrow("18 subjects");
    expect(() => trusted(edit("aws_iam_role", "ci", (body) => body.map((line) => line.replace("-${each.value.tier}", ""))))).toThrow("repo and tier");
    expect(() => trusted(RESOURCES.map((one) => (one.type === "azurerm_user_assigned_identity" && one.name === "ci" ? { ...one, many: "for_each = toset([])" } : one)))).toThrow("one for each subject");
    // A role more that trusts GitHub is followed, and stops the build if its subject's file is not there.
    const more = { ...RESOURCES.find((one) => one.type === "aws_iam_role" && one.name === "cost")!, name: "more", body: ['  name = "gha-more"', '          "${local.issuer}:sub" = local.more_subject', '          "${local.issuer}:ref" = "refs/heads/main"'] };
    expect(() => trusted([...RESOURCES, more])).toThrow("0 definitions of local.more_subject");
    const aws = "bootstrap/aws/live.tf";
    expect(() => trusted([...RESOURCES, more], { ...STACK_FILES, [aws]: `${STACK_FILES[aws]}\nlocals {\n  more_subject = jsondecode(file("\${path.module}/../more.json"))["cloud-labs"]["more"]\n}\n` })).toThrow("reads more.json, which the pictures do not have");
    const gcp = "bootstrap/gcp/identities.tf";
    expect(() => trusted(RESOURCES, { ...STACK_FILES, [gcp]: STACK_FILES[gcp]!.replace('&& assertion.ref == \\"refs/heads/main\\"', "") })).toThrow("to main");
    // Its subjects: the tiers', then single ones, the cost one among them, each once, each followed to its file.
    const condition = (from: string, to: string) => () => trusted(RESOURCES, { ...STACK_FILES, [gcp]: STACK_FILES[gcp]!.replace(from, to) });
    expect(condition("[local.cost_subject, local.live_subject, local.site_subject]", "[local.cost_subject, local.live_subject, local.site_subject, local.identities]")).toThrow("other subjects");
    expect(condition("[local.cost_subject, local.live_subject, local.site_subject]", "[local.live_subject]")).toThrow("other subjects");
    expect(condition("[local.cost_subject, local.live_subject, local.site_subject]", "[local.cost_subject, local.live_subject, local.site_subject, local.cost_subject]")).toThrow("other subjects");
    expect(condition("[local.cost_subject, local.live_subject, local.site_subject]", "[local.cost_subject, local.live_subject, local.site_subject, local.more_subject]")).toThrow("0 definitions of local.more_subject");
    // The live feed's own subject on Google: no tier, and no other cloud trusts it.
    expect(Object.fromEntries(keys("en").rows.map(([repo, environment, ...rest]) => [`${repo}/${environment}`, rest]))["cloud-labs/live-gcp"]).toEqual(["—", "—", "none"]);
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
    for (const lang of LANGS) expect(keys(lang).files.map(({ file }) => file), lang).toEqual(["subjects.json", "cost.json", "arena.json", "dns.json", "live-aws.json", "live-gcp.json", "live.json", "repair.json", "site.json", "undo.json", WORDS[lang].how.run.joined(Object.keys(STACK_FILES).length)]);
    expect(keys("en").files.slice(0, 10).map(({ print }) => print)).toEqual(["subjects", "cost", "arena", "dns", "live-aws", "live-gcp", "live", "repair", "site", "undo"].map((name) => sha(`../../../bootstrap/${name}.json`)));
    // In the order of the files: the tiers first, then cost, then the other single ones, as the clouds' code reads them.
    expect(keys("en").rows.map(([repo, environment]) => `${repo}/${environment}`).slice(-9)).toEqual(["cloud-labs/cost", "cloud-labs/arena", "cloud-labs/dns", "cloud-labs/live-aws", "cloud-labs/think", "cloud-labs/site", "cloud-labs/undo", "cloud-labs/live", "cloud-labs/live-gcp"]);
  });
});

describe("A1 outwards, with GitHub in the middle", () => {
  const inside = (a: Shape, b: Shape) => a.x >= b.x && a.y >= b.y && a.x + a.w <= b.x + b.w && a.y + a.h <= b.y + b.h;
  const apart = (a: Shape, b: Shape) => a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y;
  /** Whether a point is on a shape's edge. */
  const onEdge = ([x, y]: [number, number], s: Shape) =>
    ((Math.abs(x - s.x) < 0.5 || Math.abs(x - s.x - s.w) < 0.5) && y >= s.y && y <= s.y + s.h) || ((Math.abs(y - s.y) < 0.5 || Math.abs(y - s.y - s.h) < 0.5) && x >= s.x && x <= s.x + s.w);

  it("draws the same boxes as the stack, from the same data, exactly HUB_WIDTH wide", () => {
    for (const lang of LANGS) {
      const { plan, outwards } = keys(lang);
      expect(outwards.width, lang).toBe(HUB_WIDTH);
      const said = (shapes: Shape[]) => shapes.map((one) => [one.id, one.lines.map((line) => line.text).join(" ")]).toSorted();
      // The same words, though broken at other places.
      expect(said(outwards.shapes).map(([id, text]) => [id, text!.replace(/\s+/g, " ")]), lang).toEqual(said(plan.shapes).map(([id, text]) => [id, text!.replace(/\s+/g, " ")]));
      for (const shape of outwards.shapes) expect(shape.x >= 0 && shape.y >= 0 && shape.x + shape.w <= HUB_WIDTH && shape.y + shape.h <= outwards.height, `${lang} ${shape.id}`).toBe(true);
      expect(crossings(outwards), lang).toEqual([]);
      expect(outwards.shapes.filter((shape) => shape.icon).map((shape) => shape.id)).toEqual(["identity-aws"]);
    }
  });

  it("puts GitHub between the first two clouds, at the height of each, and the third below it", () => {
    for (const lang of LANGS) {
      const { outwards } = keys(lang);
      const at = (id: string) => outwards.shapes.find((one) => one.id === id)!;
      const [github, aws, azure, gcp] = [at("github"), at("cloud-aws"), at("cloud-azure"), at("cloud-gcp")];
      expect(aws.x + aws.w, lang).toBeLessThan(github.x);
      expect(github.x + github.w, lang).toBeLessThan(azure.x);
      for (const side of [aws, azure]) expect(Math.abs(side.y + side.h / 2 - (github.y + github.h / 2)), `${lang} ${side.id}`).toBeLessThan(1);
      expect(gcp.y, lang).toBeGreaterThan(github.y + github.h);
      expect(Math.abs(gcp.x + gcp.w / 2 - (github.x + github.w / 2)), lang).toBeLessThan(1);
    }
  });

  it("starts every link on GitHub's edge and ends it on the edge of its cloud's identities, numbered as the steps", () => {
    for (const lang of LANGS) {
      const { outwards, steps } = keys(lang);
      const at = (id: string) => outwards.shapes.find((one) => one.id === id)!;
      expect(outwards.links.map((link) => [link.n, link.from, link.to]), lang).toEqual([[1, "github", "identity-aws"], [2, "github", "identity-azure"], [3, "github", "identity-gcp"]]);
      expect(outwards.links.map((link) => link.n)).toEqual(steps.map((step) => step.n));
      for (const link of outwards.links) {
        expect(link.kind).toBe("control");
        expect(onEdge(link.points[0]!, at("github")), `${lang} ${link.n} starts`).toBe(true);
        expect(onEdge(link.points.at(-1)!, at(link.to)), `${lang} ${link.n} ends`).toBe(true);
        // Its number between the two, outside every box.
        const [x, y] = link.marker;
        for (const shape of outwards.shapes) expect(x > shape.x + 8 && x < shape.x + shape.w - 8 && y > shape.y + 8 && y < shape.y + shape.h - 8, `${lang} ${link.n} on ${shape.id}`).toBe(false);
      }
    }
  });

  it("overlaps no two boxes, and keeps each box in its own area", () => {
    for (const lang of LANGS) {
      const { outwards } = keys(lang);
      const areas = outwards.shapes.filter((one) => one.kind === "cloud" || one.kind === "boundary");
      const boxes = outwards.shapes.filter((one) => !areas.includes(one));
      for (const [i, a] of areas.entries()) for (const b of areas.slice(i + 1)) expect(apart(a, b), `${lang} ${a.id} and ${b.id}`).toBe(true);
      for (const [i, a] of boxes.entries()) for (const b of boxes.slice(i + 1)) expect(apart(a, b), `${lang} ${a.id} and ${b.id}`).toBe(true);
      for (const box of boxes) {
        const home = box.id.startsWith("env-") ? "github" : `cloud-${box.id.slice("identity-".length)}`;
        expect(inside(box, areas.find((one) => one.id === home)!), `${lang} ${box.id}`).toBe(true);
      }
    }
  });

  it("never breaks an environment's name: a longer one stands alone in its row", () => {
    const { trusts } = trustOf(RESOURCES, STACK_FILES, BOOTSTRAP_JSON);
    const long = [...ALL, { repo: "cloud-labs", tier: "x", environment: "nightly-destroy-xx" }];
    const plan = hub(long, trusts, WORDS.en.how.keys.picture);
    for (const shape of plan.shapes.filter((one) => one.id.startsWith("env-"))) expect(shape.lines[0]!.text, shape.id).toBe(shape.id.slice(4));
  });

  it("is shown by the page only where it is drawn at its full size, else the stack", () => {
    const css = readFileSync(new URL("../src/styles/site.css", import.meta.url), "utf8");
    expect(css).toContain(`@container keyless (min-width: ${HUB_WIDTH}px)`);
    expect(css).toContain(`.keyless svg#keys-outwards { display: none; max-width: ${HUB_WIDTH}px; }`);
    const page = readFileSync(new URL("../src/pages/[...lang]/how.astro", import.meta.url), "utf8");
    expect(page).toContain('<Blueprint id="keys-outwards" plan={keyless.outwards} labelledby="keys" describedby="keys-lead" twin="keys-picture" />');
    expect(page).toContain('<Blueprint id="keys-picture" plan={keyless.plan} labelledby="keys" describedby="keys-lead" twin="keys-outwards" />');
  });
});
