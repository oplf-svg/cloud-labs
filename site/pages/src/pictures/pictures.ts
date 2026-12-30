// Both pictures of /how/, for one language: the plan of the drawing, and the rows of the table that says the same.
import { CLOUDS } from "../text/clouds.ts";
import { WORDS } from "../text/recordings.ts";
import type { Lang } from "../text/types.ts";
import { alone } from "./alone.ts";
import { alonePlan, runPlan, type AlonePlan, type Plan } from "./draw.ts";
import { BRANCH, DECLARED, ENVIRONMENTS, GATED, HOURS, MADE_BY_DEPLOY, NIGHT_TIMES, PRINTS, RESOURCES, STACK_FILES, TERRAFORM, TIERS, WORKFLOWS, workflow } from "./lab.ts";
import { OFFICIAL } from "./icons.ts";
import { checkEnvironments, hub, keyless, trustOf } from "./keyless.ts";
import { wideBlueprint } from "./wide.ts";
import { BOOTSTRAP_JSON, BOOTSTRAP_TEXT, NIGHTS, print } from "./lab.ts";
import { axisHours, matched, nightsPlan, type Nights, type Start } from "./nights.ts";
import { RESULTS } from "../live/feed.ts";
import { day } from "../text/paths.ts";
import { blueprint, linksOf, nodesOf, PLATFORM, stagesOf, type Blueprint, type Platform, type Project, type Region } from "./blueprint.ts";
import { mapSheet, type Sheet } from "./map.ts";
import { kindOf, type Resource } from "./resources.ts";
import { depths, type Job } from "./workflows.ts";

const IDS = CLOUDS.map(({ id }) => id);
const name = (id: string) => CLOUDS.find((cloud) => cloud.id === id)!.name;

/** Whether a person approves each job of an environment. An environment that the checks do not know stops the build. */
export function approves(job: Job, environments = ENVIRONMENTS): boolean {
  if (job.environment === null) return false;
  const wanted = environments.get(job.environment);
  if (wanted === undefined) throw new Error(`the environment ${job.environment} of ${job.id} is not one that the checks know`);
  return wanted;
}

const NIGHT = workflow("nightly-destroy.yml");
const SITE = workflow("site.yml");

export interface Picture<P> {
  plan: P;
  /** The files it is drawn from, each with the start of its SHA-256. `words`: a description in words, not a file's name. */
  files: { file: string; print: string; words?: boolean }[];
}

export function run(lang: Lang, gate = GATED): Picture<Plan> & { rows: string[][] } {
  // A deploy that does not ask about the night would make the dashed lines a lie.
  if (!gate) throw new Error("deploy.py does not ask about the night before it changes a cloud");
  const { run: words } = WORDS[lang].how;
  const times = new Intl.ListFormat(lang, { type: "conjunction" }).format(NIGHT_TIMES);
  const plan = runPlan(NIGHT.jobs, depths(NIGHT.jobs), SITE.jobs, depths(SITE.jobs), IDS, (job) => approves(job), {
    night: words.night(times),
    site: words.site,
    approval: words.approval,
    gate: words.gate(HOURS),
  });
  const rows = [NIGHT, SITE].flatMap(({ file, jobs }) =>
    jobs.map((job) => [job.id, file, job.needs.join(", ") || "—", job.environment ?? "—", approves(job) ? words.yes : words.no, job.clouds.map(name).join(", ") || "—", job.deploys ? words.yes : words.no]),
  );
  return { plan, files: PRINTS.run, rows };
}

export const ALONE = alone(WORKFLOWS, TERRAFORM, DECLARED, IDS);

export function stands(lang: Lang): Picture<AlonePlan> & { rows: string[][]; orders: string[]; waiting: string | null } {
  const { alone: words } = WORDS[lang].how;
  const title = (id: string) => (id === "" ? words.none : name(id));
  const plan = alonePlan(ALONE.bands.map((band) => ({ ...band, title: title(band.id) })), { none: words.none, state: words.state });
  const rows = ALONE.bands.map((band) => [title(band.id), band.state.join(", ") || "—", band.stacks.join(", ") || "—", band.jobs.join(", ")]);
  const orders = ALONE.orders.map(({ later, earlier }) => words.order(later, earlier));
  const files = PRINTS.alone.map((one) => (one.tf === undefined ? { file: one.file, print: one.print } : { file: WORDS[lang].how.run.joined(one.tf), print: one.print, words: true }));
  const waiting = ALONE.waiting.length > 0 ? words.waiting(new Intl.ListFormat(lang === "en" ? "en-GB" : lang, { type: "conjunction" }).format(ALONE.waiting)) : null;
  return { plan, files, rows, orders, waiting };
}

/** What the night does with a stack, by stacks.json: a stack's folder is <name>/infra/<cloud>, or <name>/infra for one cloud. */
export function nightOf(folder: string, declared = DECLARED): "stays" | "destroyed" | "unlisted" | "byHand" {
  // The bootstrap is applied by hand, and keeps its state outside what the night judges.
  if (/^bootstrap\/[a-z0-9-]+$/.test(folder)) return "byHand";
  const hit = /^([a-z0-9-]+)\/infra(?:\/([a-z0-9-]+))?$/.exec(folder);
  const stack = hit ? declared.find((one) => one.name === hit[1] && (hit[2] ? one.clouds.includes(hit[2]) : one.clouds.length === 1)) : undefined;
  if (!stack) return "unlisted";
  if (stack.night !== "stays" && stack.night !== "destroyed") throw new Error(`stacks.json: ${stack.name} is "${stack.night}" at night, which the map cannot say`);
  return stack.night;
}

/** Every resource has exactly one place on its cloud's map, and nothing else has one: else the build stops, as the page says. */
export function placedOnce(sheet: Sheet, own: Resource[], cloud: string): void {
  const placed = sheet.rects.flatMap((rect) => [rect.key, ...(rect.parts ?? [])]).filter(Boolean).toSorted();
  const wanted = own.map((one) => `${one.stack}/${one.type}.${one.name}`).toSorted();
  if (placed.join() !== wanted.join()) throw new Error(`the map of ${cloud} has not exactly one box for each resource`);
}

export interface CloudMap {
  cloud: string;
  name: string;
  sheet: Sheet;
  rows: string[][];
}

/** The files that the maps are drawn from, as for the bands. */
export const mapFiles = (lang: Lang): Picture<null>["files"] => PRINTS.map.map((one) => (one.tf === undefined ? { file: one.file, print: one.print } : { file: WORDS[lang].how.run.joined(one.tf), print: one.print, words: true }));

/** A3: one map for each cloud that has stacks, with a table that says the same. */
export function maps(lang: Lang, resources = RESOURCES, declared = DECLARED): CloudMap[] {
  const { map: words } = WORDS[lang].how;
  return CLOUDS.filter(({ id }) => TERRAFORM.some((stack) => stack.clouds[0] === id)).map(({ id, name: cloudName }) => {
    // The bootstrap first, then what stands on it.
    const stacks = TERRAFORM.filter((stack) => stack.clouds[0] === id).map((stack) => stack.folder).toSorted((a, b) => Number(!a.startsWith("bootstrap/")) - Number(!b.startsWith("bootstrap/")) || (a < b ? -1 : 1));
    const own = resources.filter((one) => stacks.includes(one.stack));
    const sheet = mapSheet(own, stacks, TIERS, {
      kind: words.kind,
      night: (folder) => words[nightOf(folder, declared)],
      trust: words.trust(BRANCH),
      tier: words.tier,
    });
    placedOnce(sheet, own, cloudName);
    const rows = own.map((one) => [`${one.type}.${one.name}`, one.stack, words.kind[kindOf(one.type, one.service)!], [one.many, ...one.settings].filter(Boolean).join("; ") || "—", one.parent ?? "—"]);
    return { cloud: id, name: cloudName, sheet, rows };
  });
}

/**
 * Where a cloud's site is, where its stack writes it as a plain value: the provider's region, which is where its data lives
 * (a CDN in front of it is everywhere), or else the one location of its resources, which is where their settings are kept.
 */
export function regionOf(cloud: string, files = STACK_FILES, resources = RESOURCES): Region | null {
  const folder = `site/infra/${cloud}`;
  const regionIn = (stack: string) => Object.entries(files).filter(([path]) => path.slice(0, path.lastIndexOf("/")) === stack).map(([, text]) => /^ {2}region\s*=\s*"([a-z0-9-]{2,30})"$/m.exec(/^provider "[a-z0-9_]+" \{\n([\s\S]*?)\n\}/m.exec(text)?.[1] ?? "")?.[1]).filter((one) => one !== undefined);
  const regions = regionIn(folder);
  if (regions.length === 1) {
    // The data lane holds the data of every stack of this cloud but the bootstrap's: its region stands only if all of them say it.
    const others = TERRAFORM.filter((stack) => stack.clouds[0] === cloud && stack.folder !== folder && !stack.folder.startsWith("bootstrap/") && resources.some((one) => one.stack === stack.folder && !ELSEWHERE.test(one.type)));
    if (others.some((stack) => regionIn(stack.folder).join() !== regions[0])) return null;
    return { where: regions[0]!, kind: "region", layer: "data" };
  }
  const located = resources.filter((one) => one.stack === folder).flatMap((one) => one.settings.map((setting) => /^location = "([a-z0-9-]{2,30})"$/.exec(setting)?.[1])).filter((one) => one !== undefined);
  return located.length === 1 ? { where: located[0]!, kind: "settings", layer: "delivery" } : null;
}

export interface CloudBlueprint {
  cloud: string;
  name: string;
  plan: Blueprint;
  /** The same, drawn wide. */
  wide: Blueprint;
  steps: { n: number; from: string; to: string; label: string | null; evidence: string[] }[];
  /** Said under the blueprint: who reaches what it draws, where the picture cannot show it. */
  notes: string[];
}

/** The day by which the Google showcase is deleted, as stacks.json says it of its stacks on Google: one day, or the build stops. */
export function showcaseUntil(declared = DECLARED): string {
  const days = [...new Set(declared.filter((one) => one.clouds.includes("gcp") && one.until !== undefined).map((one) => one.until!))];
  if (days.length !== 1 || !/^\d{4}-\d{2}-\d{2}$/.test(days[0]!)) throw new Error(`stacks.json gives the showcase on Google ${days.length} end days, not one`);
  return days[0]!;
}

/** What lives on none of the clouds: the domain's zone on Cloudflare (dns/infra). Its stack keeps its state on AWS, but its records
 * are not AWS's, so no cloud's blueprint draws them. */
export const ELSEWHERE = /^cloudflare_/;
/** The resources of one cloud's stacks, by where each stack keeps its state, without what lives elsewhere. */
export const ofCloud = (cloud: string, resources = RESOURCES, stacks = TERRAFORM) =>
  resources.filter((one) => stacks.find((stack) => stack.folder === one.stack)?.clouds[0] === cloud && !ELSEWHERE.test(one.type));

/** A3, the blueprint of each cloud that has stacks. Every resource of the cloud is in exactly one node, or the build stops. */
export function blueprints(lang: Lang, resources = RESOURCES, official = OFFICIAL): CloudBlueprint[] {
  const { map: words } = WORDS[lang].how;
  const jobs = WORKFLOWS.flatMap(({ jobs: own }) => own);
  return CLOUDS.filter(({ id }) => TERRAFORM.some((stack) => stack.clouds[0] === id)).map(({ id, name: cloudName }) => {
    const own = [...ofCloud(id, resources), ...(MADE_BY_DEPLOY[id] ?? [])];
    const nodes = nodesOf(own);
    const placed = nodes.flatMap((node) => node.resources).toSorted();
    if (placed.join() !== own.map((one) => `${one.stack}/${one.type}.${one.name}`).toSorted().join()) throw new Error(`the blueprint of ${cloudName} has not exactly one place for each resource`);
    const links = linksOf(id, own, jobs, (job) => approves(job));
    const stages = stagesOf(id, SITE.jobs);
    const said = {
      actor: words.actor,
      cloud: cloudName,
      account: words.account[id as "aws" | "azure" | "gcp"],
      region: words.region,
      settingsIn: words.settingsIn,
      layer: words.layer,
      platform: words.platform,
      platformTitle: words.platformTitle,
      showcase: (project: Project) => words.showcase(project, day(lang, showcaseUntil())),
      approval: words.approval,
      count: words.resources,
      byDeploy: words.byDeploy,
    };
    const plan = blueprint(id, nodes, links, stages, regionOf(id), said, official, (job) => approves(job));
    // The same, drawn wide for a screen that has room: the page shows one of the two.
    const wide = wideBlueprint(nodes, links, stages, regionOf(id), said, official, (job) => approves(job));
    const nameOf = (shape: string) => {
      if (shape in words.actor) return words.actor[shape as "visitor" | "github" | "owner"];
      if (shape === "deploy") return stages.at(-1)!.id;
      const node = nodes.find((one) => one.id === shape)!;
      return (PLATFORM as string[]).includes(node.place) ? `${words.platform[node.place as Platform]}${node.product ? ` (${node.product})` : ""}` : node.product;
    };
    const labelOf = (link: (typeof links)[number]) => (link.label === null ? null : link.label === "state" ? words.label.state(link.value!) : words.label[link.label]);
    const steps = links.map((link, i) => ({ n: i + 1, from: nameOf(link.from), to: nameOf(link.to), label: labelOf(link), evidence: link.evidence }));
    // The firewall of the live feed's database is set by live/deploy/deploy.py, not by Terraform, so the picture cannot draw it;
    // it lets in all of Azure (test/database.test.ts holds the code to that), and the page says so under the picture that draws it.
    const notes = nodes.some((node) => node.icon === "azure-postgresql") ? [words.database] : [];
    return { cloud: id, name: cloudName, plan, wide, steps, notes };
  });
}

/** A1, how GitHub reaches each cloud without a key: the plan, the numbered steps with the code that proves each, and the table. */
export function keys(lang: Lang, resources = RESOURCES, official = OFFICIAL) {
  const { keys: { picture: words } } = WORDS[lang].how;
  const { subjects, trusts, read } = trustOf(resources, STACK_FILES, BOOTSTRAP_JSON);
  // Every job of this repo's workflows that reaches a cloud does so from an environment that has a subject.
  checkEnvironments("cloud-labs", WORKFLOWS.flatMap(({ jobs }) => jobs), subjects);
  const plan = keyless(subjects, trusts, words, official);
  // The same, outwards, for a wide screen: the page shows one of the two.
  const outwards = hub(subjects, trusts, words, official);
  const steps = trusts.map((trust, i) => ({ n: i + 1, from: words.github, to: `${words.cloud[trust.cloud]} (${words.product[trust.cloud]})`, label: words.label[trust.cloud], evidence: trust.evidence }));
  const rows = subjects.map((subject) => [subject.repo, subject.environment, ...trusts.map((trust) => trust.name(subject) ?? "—")]);
  const files = [
    ...read.map((file) => ({ file, print: print(BOOTSTRAP_TEXT[file]!), words: false })),
    ...PRINTS.keys.map((one) => ({ file: WORDS[lang].how.run.joined(one.tf), print: one.print, words: true })),
  ];
  return { plan, outwards, steps, rows, files };
}

/** How many days of nights stand in sight: one week, as long as "what changed" on /proof/ looks back. */
export const NIGHTS_IN_SIGHT = 7;

/** B1 and B2, the nights by GitHub's clock: the chart of the newest days, that of the older ones, if any, the table that says
 * the same of all, and up to which day. */
export function nights(lang: Lang, file: Nights = NIGHTS) {
  const { nights: words } = WORDS[lang].how;
  if (file.workflow !== "nightly-destroy.yml") throw new Error("nights.json is not of the night's workflow");
  const starts = matched(NIGHT_TIMES, file);
  // GitHub's words for how a run ended, as /live/ says them; a run not yet ended by what it is doing.
  const said = (conclusion: string) => WORDS[lang].live.results[(RESULTS as readonly string[]).includes(conclusion) ? (conclusion as (typeof RESULTS)[number]) : conclusion === "in_progress" ? "running" : ["queued", "waiting", "pending", "requested"].includes(conclusion) ? "waiting" : "unknown"];
  const drawn = { day: (iso: string) => day(lang, iso), late: words.late, ok: words.ok, red: words.red, none: words.none, notYet: words.notYet, other: said, unknown: words.unknown, axis: words.axis };
  // Matched over the whole file first, then cut by whole days.
  const days = [...new Set(starts.map((one) => one.due.slice(0, 10)))];
  const first = days.slice(-NIGHTS_IN_SIGHT)[0]!;
  const plot = (some: Start[]) => nightsPlan(some, drawn, undefined, axisHours(starts));
  const plan = plot(starts.filter((one) => one.due >= first));
  const older = days.length > NIGHTS_IN_SIGHT ? { days: days.length - NIGHTS_IN_SIGHT, plan: plot(starts.filter((one) => one.due < first)) } : null;
  const rows = starts.map((one) => [day(lang, one.due), one.due.slice(11, 16), one.run ? one.run.created.slice(11, 16) : "—", one.late === null ? "—" : words.late(one.late), one.run ? words.result(said(one.run.conclusion), one.run.red.join(", ")) : !one.final ? words.notYet : one.known ? words.none : `${words.none} (${words.unknown})`]);
  const last = new Date(Date.parse(file.until) - 1).toISOString();
  return { plan, older, rows, asOf: words.asOf(day(lang, last)), files: PRINTS.nights };
}
