// A1: how GitHub reaches each cloud without a key. Drawn from the bootstrap's Terraform (which identity of each cloud trusts
// which subject, and its name) and the files of bootstrap/ that it reads the subjects from (subjects.json, cost.json, and the
// receivers' own). Nothing is typed by hand: a subject that no box shows, a box with no subject, or a cloud whose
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
  /** The name of the identity of a subject, as the code makes it; for Google, the tier the pool gives the token. Null: this
   * cloud does not trust that subject. */
  name: (subject: Subject) => string | null;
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
const key = (subject: Subject) => `${subject.repo}/${subject.tier}`;

/** The subjects that a local of a stack holds, as its .tf files read them from a file of bootstrap/: one, or all of a file. */
function localSubjects(stack: string, local: string, files: Record<string, string>, json: Record<string, unknown>, read: Set<string>): Subject[] {
  const lines = Object.entries(files).filter(([path]) => path.startsWith(`${stack}/`) && path.split("/").length === stack.split("/").length + 1).flatMap(([, text]) => text.split("\n"));
  const hits = lines.map((text) => new RegExp(`^\\s*${local}\\s*=\\s*jsondecode\\(file\\("\\$\\{path\\.module\\}/\\.\\./([a-z-]+\\.json)"\\)\\)(?:\\["([a-z0-9-]+)"\\]\\["([a-z0-9-]+)"\\])?\\s*$`).exec(text)).filter((hit) => hit !== null);
  if (hits.length !== 1) throw new Error(`${stack}: ${hits.length} definitions of local.${local} from a file of bootstrap/`);
  const [, file, repo, tier] = hits[0]!;
  const data = json[file!] as Record<string, Record<string, string>> | undefined;
  if (!data) throw new Error(`${stack}: local.${local} reads ${file}, which the pictures do not have`);
  read.add(file!);
  const all = subjectsOf([data]);
  if (!repo) return all;
  const one = all.filter((subject) => subject.repo === repo && subject.tier === tier);
  if (one.length !== 1) throw new Error(`${stack}: local.${local} names ${repo}/${tier}, which ${file} does not have`);
  return one;
}

/** Each cloud's trust, and every subject that any cloud trusts, read from the bootstrap alone: each AWS role and each Azure
 * federated credential that trusts a subject of GitHub, followed to the file of bootstrap/ that the subject comes from. A
 * new one cannot be left out: every such block is read, and one whose subject cannot be followed stops the build. */
export function trustOf(resources: Resource[], files: Record<string, string>, json: Record<string, unknown>): { subjects: Subject[]; trusts: Trust[]; read: string[] } {
  const subjects: Subject[] = [];
  const read = new Set<string>();
  const add = (some: Subject[]) => {
    for (const one of some) if (!subjects.some((other) => key(other) === key(one))) subjects.push(one);
    return some;
  };
  // Who each local or each.value names, and the identity's name for each.
  type Named = Map<string, string>;
  const follow = (stack: string, expression: string, holder: Resource, identity: Resource, named: Named) => {
    if (expression === "each.value.subject") {
      if (holder.many !== "for_each = local.identities" || identity.many !== "for_each = local.identities") throw new Error(`${holder.type}.${holder.name}: not one for each subject`);
      if (!TEMPLATE.test(nameOf(identity))) throw new Error(`${identity.type}.${identity.name}: a name that is not made from repo and tier`);
      for (const one of add(localSubjects(stack, "subjects", files, json, read))) named.set(key(one), fill(nameOf(identity), one));
      return fill(nameOf(identity), { repo: "<repo>", tier: "<tier>", environment: "" });
    }
    const local = /^local\.([a-z_]+_subject)$/.exec(expression)?.[1];
    if (!local || holder.many) throw new Error(`${holder.type}.${holder.name}: a subject that the pictures cannot follow`);
    if (!/^[a-z-]+$/.test(nameOf(identity))) throw new Error(`${identity.type}.${identity.name}: a name that is not written out`);
    for (const one of add(localSubjects(stack, local, files, json, read))) named.set(key(one), nameOf(identity));
    return null;
  };

  // AWS: each role that trusts a subject, and only from main.
  const awsNamed: Named = new Map();
  const awsEvidence: string[] = [];
  let awsPattern = "";
  const roles = resources.filter((one) => one.stack === "bootstrap/aws" && one.type === "aws_iam_role" && one.body.some((text) => /:sub"\s*=/.test(text)));
  for (const role of roles) {
    const expression = /:sub"\s*=\s*(\S+)\s*$/.exec(role.body.find((text) => /:sub"\s*=/.test(text))!)![1]!;
    awsPattern = follow("bootstrap/aws", expression, role, role, awsNamed) ?? awsPattern;
    awsEvidence.push(line(role, /:sub"\s*=/), line(role, /:ref"\s*=\s*"refs\/heads\/main"\s*$/));
  }
  // Azure: each federated credential, and the identity that it belongs to.
  const azureNamed: Named = new Map();
  const azureEvidence: string[] = [];
  let azurePattern = "";
  const credentials = resources.filter((one) => one.stack === "bootstrap/azure" && one.type === "azurerm_federated_identity_credential");
  for (const credential of credentials) {
    const expression = /^\s*subject\s*=\s*(\S+)\s*$/.exec(credential.body.find((text) => /^\s*subject\s*=/.test(text)) ?? "")?.[1] ?? "";
    const owner = /^\s*user_assigned_identity_id\s*=\s*azurerm_user_assigned_identity\.([a-z_]+)(?:\[each\.key\])?\.id\s*$/.exec(credential.body.find((text) => /^\s*user_assigned_identity_id\s*=/.test(text)) ?? "")?.[1];
    if (!owner) throw new Error(`${credential.type}.${credential.name}: no identity that it belongs to`);
    azurePattern = follow("bootstrap/azure", expression, credential, block(resources, "bootstrap/azure", "azurerm_user_assigned_identity", owner), azureNamed) ?? azurePattern;
    azureEvidence.push(line(credential, /^\s*subject\s*=/));
  }
  // Google: one pool whose provider accepts exactly the subjects that its condition names, and names their tier.
  const provider = block(resources, "bootstrap/gcp", "google_iam_workload_identity_pool_provider", "github");
  const gcpFile = "bootstrap/gcp/identities.tf";
  const fromMain = (files[gcpFile] ?? "").split("\n").filter((text) => /^\s*trust_condition\s*=.*assertion\.ref == \\"refs\/heads\/main\\"/.test(text));
  if (fromMain.length !== 1) throw new Error(`${gcpFile}: ${fromMain.length} lines that keep Google's tokens to main`);
  // The condition names its subjects by locals: each of them is followed, so that one more cannot go uncounted.
  const locals = [...fromMain[0]!.matchAll(/local\.([a-z_]+)/g)].map((hit) => hit[1]!);
  if (locals.join() !== "identities,cost_subject") throw new Error(`${gcpFile}: Google's condition names other subjects than the tiers' and the cost one`);
  const gcpTiers = add(localSubjects("bootstrap/gcp", "subjects", files, json, read));
  const [gcpCost] = add(localSubjects("bootstrap/gcp", "cost_subject", files, json, read));
  const gcpTrusted = [...gcpTiers, gcpCost!];
  const accepts = /Accepts (\d+) exact subjects and nothing else\./.exec(provider.body.join("\n"));
  if (!accepts || Number(accepts[1]) !== gcpTrusted.length) throw new Error(`the Google pool's description does not say ${gcpTrusted.length} subjects`);
  if (!awsPattern || !azurePattern) throw new Error("no identities made one for each subject");

  // In the order of the files: the tiers of subjects.json, then cost.json, then each receiver's own, each in its order.
  const rank = (one: Subject) => (gcpTiers.some((other) => key(other) === key(one)) ? 0 : key(one) === key(gcpCost!) ? 1 : 2);
  subjects.sort((a, b) => rank(a) - rank(b));
  return {
    subjects,
    read: [...read].toSorted((a, b) => (a === "subjects.json" ? -1 : b === "subjects.json" ? 1 : a === "cost.json" ? -1 : b === "cost.json" ? 1 : a.localeCompare(b))),
    trusts: [
      { cloud: "aws", name: (subject) => awsNamed.get(key(subject)) ?? null, pattern: awsPattern, identities: awsNamed.size, evidence: awsEvidence },
      { cloud: "azure", name: (subject) => azureNamed.get(key(subject)) ?? null, pattern: azurePattern, identities: azureNamed.size, evidence: azureEvidence },
      {
        cloud: "gcp",
        // The pool gives each token the tier of its subject, and the cost subject none.
        name: (subject) => (!gcpTrusted.some((one) => key(one) === key(subject)) ? null : key(subject) === key(gcpCost!) ? "none" : subject.tier),
        pattern: "attribute.tier",
        // One pool: what it counts is the subjects it accepts.
        identities: gcpTrusted.length,
        evidence: [line(provider, /^\s*description\s*=/), line(provider, /^\s*attribute_condition\s*=\s*local\.trust_condition\s*$/), `${gcpFile}: ${fromMain[0]!.trim().replace(/\s+=\s+/, " = ")}`, line(provider, /"attribute\.tier"\s*=\s*local\.tier_expression/)],
      },
    ],
  };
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
