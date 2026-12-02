// A1: how GitHub reaches each cloud without a key. Drawn from bootstrap/subjects.json and bootstrap/cost.json (who may sign in:
// one subject for each repo and kind of work) and from the bootstrap's Terraform (how each cloud trusts those subjects, and
// the name of each identity). Nothing is typed by hand: a subject that no box shows, a box with no subject, or a cloud whose
// code no longer says what a label says stops the build. The subjects' numeric ids are never shown.
import { breakLines } from "./map.ts";
import type { Blueprint, Drawn, Shape } from "./blueprint.ts";
import { crossings } from "./blueprint.ts";
import { WIDTH } from "./draw.ts";
import { iconPath, OFFICIAL } from "./icons.ts";
import type { Resource } from "./resources.ts";
import type { Job } from "./workflows.ts";

/** One subject: who may sign in, as GitHub writes it in the token, without its ids. */
export interface Subject {
  repo: string;
  /** The kind of work, as subjects.json and cost.json name it. */
  tier: string;
  environment: string;
}

const SUBJECT = /^repo:([a-z0-9-]+)@[0-9]+\/([a-z0-9-]+)@[0-9]+:environment:([a-z-]+):ref:refs\/heads\/main$/;

/** Every subject of both files, in their order. Stops at one that is not the exact form the clouds expect. */
export function subjectsOf(files: Record<string, Record<string, string>>[]): Subject[] {
  const out: Subject[] = [];
  for (const file of files) {
    for (const [repo, tiers] of Object.entries(file)) {
      for (const [tier, subject] of Object.entries(tiers)) {
        const hit = SUBJECT.exec(subject);
        if (!hit || hit[2] !== repo) throw new Error(`the subject of ${repo}/${tier} is not of the exact form`);
        if (out.some((one) => one.repo === repo && one.tier === tier)) throw new Error(`${repo}/${tier} twice`);
        out.push({ repo, tier, environment: hit[3]! });
      }
    }
  }
  return out;
}

export type Cloud = "aws" | "azure" | "gcp";
export const CLOUDS: Cloud[] = ["aws", "azure", "gcp"];

/** How one cloud trusts the subjects, from its code: the name of each one's identity, and the lines that prove the label. */
export interface Trust {
  cloud: Cloud;
  /** The name of the identity of a subject, as the code makes it; for Google, the tier the pool gives the token. */
  name: (subject: Subject) => string;
  /** How the names are made, as one line. */
  pattern: string;
  identities: number;
  evidence: string[];
}

const block = (resources: Resource[], stack: string, type: string, name: string) => {
  const found = resources.find((one) => one.stack === stack && one.type === type && one.name === name);
  if (!found) throw new Error(`${stack}: no ${type}.${name}`);
  return found;
};
/** The one line of a block that matches, trimmed, quoted with the block's name; stops if there is none or more than one. */
const line = (one: Resource, pattern: RegExp) => {
  const hits = one.body.filter((text) => pattern.test(text));
  if (hits.length !== 1) throw new Error(`${one.type}.${one.name}: ${hits.length} lines like ${pattern}`);
  return `${one.type}.${one.name}: ${hits[0]!.trim().replace(/\s+=\s+/, " = ")}`;
};
const nameOf = (one: Resource) => /^\s*name\s*=\s*"([^"]+)"\s*$/.exec(one.body.find((text) => /^\s*name\s*=/.test(text)) ?? "")?.[1] ?? "";
/** A name made from a template of the code, for one subject. */
const fill = (template: string, subject: Subject) => template.replaceAll("${each.value.repo}", subject.repo).replaceAll("${each.value.tier}", subject.tier);
const TEMPLATE = /^[a-z-]*\$\{each\.value\.repo\}-\$\{each\.value\.tier\}$/;

/** Each cloud's trust, read from the bootstrap. `cost`: the subject that has an identity of its own, outside the tiers. */
export function trustOf(resources: Resource[], subjects: Subject[], cost: Subject, files: Record<string, string>): Trust[] {
  const tiers = subjects.filter((one) => one !== cost);
  // AWS: one role for each subject, and the cost role.
  const awsRole = block(resources, "bootstrap/aws", "aws_iam_role", "ci");
  const awsCost = block(resources, "bootstrap/aws", "aws_iam_role", "cost");
  // Azure: one managed identity with one federated credential for each, and the cost identity.
  const azureId = block(resources, "bootstrap/azure", "azurerm_user_assigned_identity", "ci");
  const azureCost = block(resources, "bootstrap/azure", "azurerm_user_assigned_identity", "cost");
  const azureCred = block(resources, "bootstrap/azure", "azurerm_federated_identity_credential", "ci");
  const azureCostCred = block(resources, "bootstrap/azure", "azurerm_federated_identity_credential", "cost");
  // Google: one pool whose provider accepts exactly the subjects, and names their tier.
  const provider = block(resources, "bootstrap/gcp", "google_iam_workload_identity_pool_provider", "github");
  for (const [one, what] of [[awsRole, "the roles"], [azureId, "the identities"], [azureCred, "the credentials"]] as const) {
    if (one.many !== "for_each = local.identities") throw new Error(`${what} are not one for each subject`);
    if (what !== "the credentials" && !TEMPLATE.test(nameOf(one))) throw new Error(`${one.type}.${one.name}: a name that is not made from repo and tier`);
  }
  // Google's condition is a local of the file, not a block: the one line that names the branch.
  const gcpFile = "bootstrap/gcp/identities.tf";
  const fromMain = (files[gcpFile] ?? "").split("\n").filter((text) => /^\s*trust_condition\s*=.*assertion\.ref == \\"refs\/heads\/main\\"/.test(text));
  if (fromMain.length !== 1) throw new Error(`${gcpFile}: ${fromMain.length} lines that keep Google's tokens to main`);
  const accepts = /Accepts (\d+) exact subjects and nothing else\./.exec(provider.body.join("\n"));
  if (!accepts || Number(accepts[1]) !== subjects.length) throw new Error(`the Google pool's description does not say ${subjects.length} subjects`);
  const named = (template: string, own: string) => (subject: Subject) => (subject === cost ? own : fill(template, subject));
  return [
    {
      cloud: "aws",
      name: named(nameOf(awsRole), nameOf(awsCost)),
      pattern: fill(nameOf(awsRole), { repo: "<repo>", tier: "<tier>", environment: "" }),
      identities: tiers.length + 1,
      evidence: [line(awsRole, /:sub"\s*=\s*each\.value\.subject\s*$/), line(awsRole, /:ref"\s*=\s*"refs\/heads\/main"\s*$/), line(awsCost, /:sub"\s*=\s*local\.cost_subject\s*$/)],
    },
    {
      cloud: "azure",
      name: named(nameOf(azureId), nameOf(azureCost)),
      pattern: fill(nameOf(azureId), { repo: "<repo>", tier: "<tier>", environment: "" }),
      identities: tiers.length + 1,
      evidence: [line(azureCred, /^\s*subject\s*=\s*each\.value\.subject\s*$/), line(azureCostCred, /^\s*subject\s*=\s*local\.cost_subject\s*$/)],
    },
    {
      cloud: "gcp",
      // The pool gives each token the tier of its subject, and the cost subject none.
      name: (subject) => (subject === cost ? "none" : subject.tier),
      pattern: "attribute.tier",
      // One pool: what it counts is the subjects it accepts.
      identities: subjects.length,
      evidence: [line(provider, /^\s*description\s*=/), line(provider, /^\s*attribute_condition\s*=\s*local\.trust_condition\s*$/), `${gcpFile}: ${fromMain[0]!.trim().replace(/\s+=\s+/, " = ")}`, line(provider, /"attribute\.tier"\s*=\s*local\.tier_expression/)],
    },
  ];
}

/** The environments of the workflows that sign in to a cloud, each with a subject of this repo, or the build stops. */
export function checkEnvironments(repo: string, jobs: Job[], subjects: Subject[]): void {
  for (const job of jobs) {
    if (job.clouds.length === 0) continue;
    if (!job.environment) throw new Error(`${job.id} signs in to ${job.clouds.join(", ")} without an environment`);
    if (!subjects.some((one) => one.repo === repo && one.environment === job.environment)) throw new Error(`${job.id} signs in from the environment ${job.environment}, which has no subject`);
  }
}

export interface KeylessWords {
  github: string;
  repos: (n: number) => string;
  cloud: Record<Cloud, string>;
  product: Record<Cloud, string>;
  identities: (cloud: Cloud, n: number) => string;
}

const PAD = 4;
const GAP = 6;
const LINE = 16;
const MONO = 7.8;
const SANS = 7.0;
const LEFT = 3 * 4 + 10;
const RIGHT = 6;
const fit = (text: string, width: number, char: number) => text.length * char + 12 <= width;

/** The picture: the environments that GitHub signs in from, and under it each cloud's identities, one numbered link each. */
export function keyless(subjects: Subject[], trusts: Trust[], words: KeylessWords, official = OFFICIAL): Blueprint {
  const shapes: Shape[] = [];
  const left = PAD + LEFT;
  const inner = WIDTH - PAD - RIGHT - left;
  let y = PAD;
  const box = (id: string, x: number, w: number, kind: Shape["kind"], given: Shape["lines"], extra: Partial<Shape> = {}) => {
    const room = extra.glyph || extra.icon ? 24 : 0;
    const lines = given.flatMap((one) => breakLines(one.text, Math.floor((w - room - 12) / (one.style === "code" ? MONO : SANS)), one.style === "code").map((text) => ({ text, style: one.style })));
    for (const one of lines) if (!fit(one.text, w - room, one.style === "code" ? MONO : SANS)) throw new Error(`"${one.text}" does not fit its box`);
    const shape: Shape = { id, x, y, w, h: Math.max(lines.length * LINE + 12, room ? 32 : 0), kind, lines, ...extra };
    shapes.push(shape);
    return shape;
  };
  // GitHub, and in it each environment that signs in, with how many repos have a subject for it.
  const top = y;
  y += LINE + 10;
  const environments = [...new Set(subjects.map((one) => one.environment))];
  // Two in a row where every name fits whole, else one: a name is never broken.
  const width = (per: number) => (inner - 2 * GAP - (per - 1) * GAP) / per;
  const per = environments.every((environment) => fit(environment, width(2), MONO)) ? 2 : 1;
  const w = width(per);
  for (let i = 0; i < environments.length; i += per) {
    let tallest = 0;
    environments.slice(i, i + per).forEach((environment, j) => {
      const repos = subjects.filter((one) => one.environment === environment).map((one) => one.repo);
      const note = repos.length === 1 ? { text: repos[0]!, style: "code" as const } : { text: words.repos(repos.length), style: "note" as const };
      tallest = Math.max(tallest, box(`env-${environment}`, left + GAP + j * (w + GAP), w, "actor", [{ text: environment, style: "code" }, note]).h);
    });
    y += tallest + GAP;
  }
  shapes.push({ id: "github", x: left, y: top, w: inner, h: y - top, kind: "boundary", lines: [{ text: words.github, style: "title" }] });
  y += 3 * GAP + 4 * 2;
  // Each cloud, with its identities.
  for (const trust of trusts) {
    const at = y;
    y += LINE + 10;
    const icon = official && trust.cloud === "aws" ? iconPath("aws-iam") : undefined;
    box(`identity-${trust.cloud}`, left + GAP, inner - 2 * GAP, "node", [
      { text: words.product[trust.cloud], style: "title" },
      { text: words.identities(trust.cloud, trust.identities), style: "note" },
      { text: trust.pattern, style: "code" },
    ], { glyph: "key", ...(icon ? { icon } : {}) });
    y = shapes.at(-1)!.y + shapes.at(-1)!.h + GAP;
    shapes.push({ id: `cloud-${trust.cloud}`, x: left, y: at, w: inner, h: y - at, kind: "cloud", lines: [{ text: words.cloud[trust.cloud], style: "title" }] });
    y += 3 * GAP;
  }
  // The links: from GitHub's lower edge, down a channel at the left, into each cloud's identities from above.
  const github = shapes.find((one) => one.id === "github")!;
  const links: Drawn[] = trusts.map((trust, i) => {
    const target = shapes.find((one) => one.id === `identity-${trust.cloud}`)!;
    const area = shapes.find((one) => one.id === `cloud-${trust.cloud}`)!;
    const sx = github.x + 20 + i * 8;
    const below = github.y + github.h + 4 + i * 4;
    const x = PAD + 3 + i * 4;
    const above = target.y - 4;
    const tx = target.x + 20 + i * 8;
    return { n: i + 1, from: "github", to: target.id, kind: "control", points: [[sx, github.y + github.h], [sx, below], [x, below], [x, above], [tx, above], [tx, target.y]], marker: [Math.max(9, x), (below + above) / 2] };
  });
  const plan = { width: WIDTH, height: y, shapes, links };
  const crossed = crossings(plan);
  if (crossed.length > 0) throw new Error(crossed[0]);
  return plan;
}
