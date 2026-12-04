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
  // The condition names its subjects by locals: each of them is followed, so that one more cannot go uncounted. First the
  // tiers', then single subjects (the cost identity's, the live feed's), each from a file of its own and with no tier.
  const locals = [...fromMain[0]!.matchAll(/local\.([a-z_]+)/g)].map((hit) => hit[1]!);
  const singles = locals.slice(1);
  if (locals[0] !== "identities" || !singles.includes("cost_subject") || singles.some((one) => !/^[a-z]+(?:_[a-z]+)*_subject$/.test(one)) || new Set(singles).size !== singles.length) throw new Error(`${gcpFile}: Google's condition names other subjects than the tiers' and single ones`);
  const gcpTiers = add(localSubjects("bootstrap/gcp", "subjects", files, json, read));
  const gcpSingles = singles.flatMap((local) => add(localSubjects("bootstrap/gcp", local, files, json, read)));
  const [gcpCost] = localSubjects("bootstrap/gcp", "cost_subject", files, json, read);
  const gcpTrusted = [...gcpTiers, ...gcpSingles];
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
        // The pool gives each token the tier of its subject, and a single subject none.
        name: (subject) => (!gcpTrusted.some((one) => key(one) === key(subject)) ? null : gcpSingles.some((one) => key(one) === key(subject)) ? "none" : subject.tier),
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

/** A box at a place, its lines broken to its width; a line that still does not fit stops the build. */
function boxIn(shapes: Shape[], id: string, x: number, y: number, w: number, kind: Shape["kind"], given: Shape["lines"], extra: Partial<Shape> = {}): Shape {
  const room = extra.glyph || extra.icon ? 24 : 0;
  const lines = given.flatMap((one) => breakLines(one.text, Math.floor((w - room - 12) / (one.style === "code" ? MONO : SANS)), one.style === "code").map((text) => ({ text, style: one.style })));
  for (const one of lines) if (!fit(one.text, w - room, one.style === "code" ? MONO : SANS)) throw new Error(`"${one.text}" does not fit its box`);
  const shape: Shape = { id, x, y, w, h: Math.max(lines.length * LINE + 12, room ? 32 : 0), kind, lines, ...extra };
  shapes.push(shape);
  return shape;
}

/** A cloud's box of identities, with its icon where the owner's package has one. */
const identityLines = (trust: Trust, words: KeylessWords): Shape["lines"] => [
  { text: words.product[trust.cloud], style: "title" },
  { text: words.identities(trust.cloud, trust.identities), style: "note" },
  { text: trust.pattern, style: "code" },
];
const identityExtra = (trust: Trust, official: boolean): Partial<Shape> => {
  const icon = official && trust.cloud === "aws" ? iconPath("aws-iam") : undefined;
  return { glyph: "key", ...(icon ? { icon } : {}) };
};

/** The picture: the environments that GitHub signs in from, and under it each cloud's identities, one numbered link each. */
export function keyless(subjects: Subject[], trusts: Trust[], words: KeylessWords, official = OFFICIAL): Blueprint {
  const shapes: Shape[] = [];
  const left = PAD + LEFT;
  const inner = WIDTH - PAD - RIGHT - left;
  let y = PAD;
  const box = (id: string, x: number, w: number, kind: Shape["kind"], given: Shape["lines"], extra: Partial<Shape> = {}) => boxIn(shapes, id, x, y, w, kind, given, extra);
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
    box(`identity-${trust.cloud}`, left + GAP, inner - 2 * GAP, "node", identityLines(trust, words), identityExtra(trust, official));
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

/**
 * The same, drawn outwards for a screen that has room: GitHub in the middle with its environments, the first cloud at its left,
 * the second at its right and the third below it, each reached by its numbered link straight from GitHub's edge. Exactly
 * HUB_WIDTH wide, so that the page shows it only where it is drawn at its full size and no text is under 12 pixels; the page's
 * style shows the picture above in its place on a narrower screen (site.css names the same width).
 */
export const HUB_WIDTH = 800;
/** The width of a cloud at either side, and the room that a link crosses between GitHub and a cloud. */
const SIDE = 212;
const SPOKE = 40;

export function hub(subjects: Subject[], trusts: Trust[], words: KeylessWords, official = OFFICIAL): Blueprint {
  if (trusts.length !== 3) throw new Error(`the picture outwards has a place at each side of GitHub and one below it, and no room for a cloud more or less (${trusts.length} now)`);
  const shapes: Shape[] = [];
  const middle = HUB_WIDTH - 2 * PAD - 2 * SIDE - 2 * SPOKE;
  const left = PAD + SIDE + SPOKE;
  // GitHub, and in it each environment that signs in, two in a row where every name fits whole, else one.
  const environments = [...new Set(subjects.map((one) => one.environment))];
  const width = (per: number) => (middle - 2 * GAP - (per - 1) * GAP) / per;
  const per = environments.every((one) => fit(one, width(2), MONO)) ? 2 : 1;
  const w = width(per);
  let y = PAD + LINE + 10;
  for (let i = 0; i < environments.length; i += per) {
    let tallest = 0;
    environments.slice(i, i + per).forEach((environment, j) => {
      const repos = subjects.filter((one) => one.environment === environment).map((one) => one.repo);
      const note = repos.length === 1 ? { text: repos[0]!, style: "code" as const } : { text: words.repos(repos.length), style: "note" as const };
      tallest = Math.max(tallest, boxIn(shapes, `env-${environment}`, left + GAP + j * (w + GAP), y, w, "actor", [{ text: environment, style: "code" }, note]).h);
    });
    y += tallest + GAP;
  }
  const github: Shape = { id: "github", x: left, y: PAD, w: middle, h: y - PAD, kind: "boundary", lines: [{ text: words.github, style: "title" }] };
  shapes.push(github);
  // Each cloud: its area, with its identities in it, laid out where it stands; `at` is the area's top.
  const cloud = (trust: Trust, x: number, at: number, w: number) => {
    const identity = boxIn(shapes, `identity-${trust.cloud}`, x + GAP, at + LINE + 10, w - 2 * GAP, "node", identityLines(trust, words), identityExtra(trust, official));
    const area: Shape = { id: `cloud-${trust.cloud}`, x, y: at, w, h: identity.y + identity.h + GAP - at, kind: "cloud", lines: [{ text: words.cloud[trust.cloud], style: "title" }] };
    shapes.push(area);
    return { identity, area };
  };
  // The two at the sides, each centred on GitHub's height; the third under them all.
  const [first, second, third] = trusts as [Trust, Trust, Trust];
  const sides = [cloud(first, PAD, PAD, SIDE), cloud(second, HUB_WIDTH - PAD - SIDE, PAD, SIDE)];
  const centre = PAD + Math.max(github.h, ...sides.map(({ area }) => area.h)) / 2;
  const move = (shape: Shape, by: number) => Object.assign(shape, { y: shape.y + by });
  move(github, centre - github.h / 2 - PAD);
  for (const shape of shapes.filter((one) => one.id.startsWith("env-"))) move(shape, centre - github.h / 2 - PAD);
  for (const { identity, area } of sides) {
    const by = centre - area.h / 2 - PAD;
    move(identity, by);
    move(area, by);
  }
  const top = Math.max(github.y + github.h, ...sides.map(({ area }) => area.y + area.h)) + SPOKE;
  const below = cloud(third, left, top, middle);
  // The links: straight out of GitHub's edge into each cloud's identities, at the height of the identities' middle at the sides.
  const links: Drawn[] = [];
  sides.forEach(({ identity }, i) => {
    const at = identity.y + identity.h / 2;
    if (at < github.y + LINE + 10 || at > github.y + github.h) throw new Error(`the link to ${identity.id} leaves GitHub outside its side`);
    const [from, to] = i === 0 ? [github.x, identity.x + identity.w] : [github.x + github.w, identity.x];
    links.push({ n: i + 1, from: "github", to: identity.id, kind: "control", points: [[from, at], [to, at]], marker: [(from + to) / 2, at] });
  });
  const x = github.x + github.w / 2;
  links.push({ n: 3, from: "github", to: below.identity.id, kind: "control", points: [[x, github.y + github.h], [x, below.identity.y]], marker: [x, github.y + github.h + SPOKE / 2] });
  // No link passes over the title of an area that it does not start in.
  for (const link of links) {
    for (const area of shapes.filter((one) => one.kind === "cloud" || one.kind === "boundary")) {
      if (area.id === link.from) continue;
      const band = { x: area.x, y: area.y, w: 8 + area.lines[0]!.text.length * SANS + 12, h: LINE + 10 };
      const [[x1, y1], [x2, y2]] = link.points as [[number, number], [number, number]];
      if (Math.max(x1, x2) > band.x && Math.min(x1, x2) < band.x + band.w && Math.max(y1, y2) > band.y && Math.min(y1, y2) < band.y + band.h) throw new Error(`link ${link.n} passes over the title of ${area.id}`);
    }
  }
  const plan = { width: HUB_WIDTH, height: below.area.y + below.area.h + PAD, shapes, links };
  const crossed = crossings(plan);
  if (crossed.length > 0) throw new Error(crossed[0]);
  return plan;
}
