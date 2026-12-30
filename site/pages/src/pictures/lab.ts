// What the pictures are drawn from: the files of the repo, read when the site is built. Nothing here is typed by hand.
import { createHash } from "node:crypto";
import CHECKS from "../../../../bootstrap/scripts/github_checks.py?raw";
import COST from "../../../../bootstrap/cost.json";
import COST_FILE from "../../../../bootstrap/cost.json?raw";
import OWN from "../../../../bootstrap/site.json";
import OWN_FILE from "../../../../bootstrap/site.json?raw";
import SUBJECTS from "../../../../bootstrap/subjects.json";
import STACKS_FILE from "../../../../stacks.json?raw";
import CI from "../../../../.github/workflows/ci.yml?raw";
import COSTS from "../../../../.github/workflows/cost.yml?raw";
import NIGHT from "../../../../.github/workflows/nightly-destroy.yml?raw";
import SIGN_IN from "../../../../.github/workflows/sign-in.yml?raw";
import SITE from "../../../../.github/workflows/site.yml?raw";
import DEPLOY from "../../../deploy/deploy.py?raw";
import NIGHTS_FILE from "../../../packages/core/data/nights.json?raw";
import { cronTimes } from "../live/feed.ts";
import { CLOUDS } from "../text/clouds.ts";
import { loadResources, type Resource } from "./resources.ts";
import { readStacks, type Stack } from "./stacks.ts";
import { readJobs, type Job } from "./workflows.ts";

const IDS = CLOUDS.map(({ id }) => id);

export interface Workflow {
  file: string;
  jobs: Job[];
}

/** Every workflow of the repo, by its file's name: these five first, in this order, and any other after them in the order of
 * their names, so that one that the owner adds (a stack's own deploy) is read without a change here. */
const KNOWN: Record<string, string> = { "site.yml": SITE, "nightly-destroy.yml": NIGHT, "sign-in.yml": SIGN_IN, "cost.yml": COSTS, "ci.yml": CI };
const ALL_FLOWS = import.meta.glob("../../../../.github/workflows/*.yml", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
/** The workflows by their file's name: the known ones first, in their order, then every other one found, by its name. */
export function workflowFiles(found: Record<string, string>, known = KNOWN): Record<string, string> {
  const others = Object.entries(found).map(([path, text]) => [path.split("/").at(-1)!, text] as const).filter(([file]) => !(file in known)).toSorted(([a], [b]) => (a < b ? -1 : 1));
  return { ...known, ...Object.fromEntries(others) };
}
export const FILES: Record<string, string> = workflowFiles(ALL_FLOWS);
export const WORKFLOWS: Workflow[] = Object.entries(FILES).map(([file, text]) => ({ file, jobs: readJobs(text, file, IDS) }));
export const workflow = (file: string): Workflow => WORKFLOWS.find((one) => one.file === file)!;

/** Every Terraform stack in the repo, wherever it is, from its .tf files, its overrides and its backend.tf too: Terraform reads
 * them all. Not what installs or caches put there. */
// Vite wants the patterns written out here, so the same list stands twice.
const TF = import.meta.glob(["../../../../**/*.tf", "!**/node_modules/**", "!**/.terraform/**"], { query: "?raw", import: "default", eager: true }) as Record<string, string>;
// Terraform also reads the same in JSON, which this reader does not.
const JSON_TF = Object.keys(import.meta.glob(["../../../../**/*.tf.json", "!**/node_modules/**", "!**/.terraform/**"]));
if (JSON_TF.length > 0) throw new Error(`Terraform in JSON, which the pictures cannot read: ${JSON_TF.join(", ")}`);
/** A path as Vite gives it, from this file's folder, as a path from the repo's root. */
export function fromRoot(path: string, here = "site/pages/src/pictures"): string {
  const parts = here.split("/");
  for (const part of path.split("/")) {
    if (part === "..") {
      if (parts.length === 0) throw new Error(`${path} is outside the repo`);
      parts.pop();
    } else if (part !== ".") parts.push(part);
  }
  return parts.join("/");
}
/** Stacks that are written but make nothing yet, so the pages, which show what lives on each cloud, leave them out. None today. The
 * arena would make nothing if arena.json named no image; map.test.ts then demands that it stands here. */
export const NOT_YET: string[] = [];
const there = (path: string) => !NOT_YET.some((stack) => path.startsWith(`${stack}/`));
export const STACK_FILES: Record<string, string> = Object.fromEntries(Object.entries(TF).map(([path, text]) => [fromRoot(path), text] as const).filter(([path]) => there(path)));
export const TERRAFORM: Stack[] = readStacks(STACK_FILES, IDS);

/** The stacks that the night knows of, and on which clouds each one lives. */
export const DECLARED: { name: string; clouds: string[]; night: string; until?: string }[] = JSON.parse(STACKS_FILE).stacks;

/** The environments and whether a person has to approve each job in it, as the checks before every deploy hold GitHub to. */
export function environments(checks = CHECKS, cost: Record<string, Record<string, string>> = COST, own: Record<string, Record<string, string>> = OWN): Map<string, boolean> {
  const line = checks.split("\n").filter((one) => one.startsWith("ENVIRONMENTS = "));
  if (line.length !== 1) throw new Error("github_checks.py: no line ENVIRONMENTS, or two");
  const all = new Map<string, boolean>();
  const body = /^ENVIRONMENTS = \{(.*)\}$/.exec(line[0]!)?.[1] ?? "";
  for (const part of body.split(/\),\s*/)) {
    const hit = /^"[a-z]+": \("([a-z-]+)", (True|False)\)?$/.exec(part.trim());
    if (!hit) throw new Error(`github_checks.py: ENVIRONMENTS in a form that the pictures cannot read: ${part}`);
    all.set(hit[1]!, hit[2] === "True");
  }
  // The cost identity's and the site's own, each in a file of its own: nobody approves a job there.
  for (const name of [...Object.keys(cost["cloud-labs"] ?? {}), ...Object.keys(own["cloud-labs"] ?? {})]) all.set(name, false);
  return all;
}
export const ENVIRONMENTS = environments();

/** The tiers of the bootstrap, each with the GitHub environment that its identities trust, and whether a person approves there. */
export function tiers(checks = CHECKS, cost: Record<string, Record<string, string>> = COST): { tier: string; environment: string; approved: boolean }[] {
  const line = checks.split("\n").find((one) => one.startsWith("ENVIRONMENTS = "))!;
  const out = [...line.matchAll(/"([a-z]+)": \("([a-z-]+)", (True|False)\)/g)].map((hit) => ({ tier: hit[1]!, environment: hit[2]!, approved: hit[3] === "True" }));
  for (const name of Object.keys(cost["cloud-labs"] ?? {})) out.push({ tier: name, environment: name, approved: false });
  // Plain short names only: nothing else, such as an id or an address, can reach the page from here.
  for (const one of out) if (![one.tier, one.environment].every((name) => /^[a-z][a-z0-9-]{0,30}$/.test(name))) throw new Error(`a tier or environment that the map cannot show: ${one.tier}`);
  return out;
}
export const TIERS = tiers();
/** The branch that every identity's subject has to name, as the checks hold GitHub to it. */
export function branch(checks = CHECKS): string {
  const hits = [...checks.matchAll(/^BRANCH = "ref:refs\/heads\/([a-z0-9._/-]+)"$/gm)];
  if (hits.length !== 1) throw new Error("github_checks.py: no line BRANCH, or two");
  return hits[0]![1]!;
}
export const BRANCH = branch();

/** Every resource that the stacks declare. */
export const RESOURCES: Resource[] = loadResources(STACK_FILES);

/**
 * What deploy.py makes itself, through a cloud's own API, for a copy that no Terraform stack holds (alone.ts, WITHOUT_STACK),
 * by cloud: Google's copy is a site of Firebase Hosting, by the first of the names that deploy.py lists in GCP_SITES. As a
 * resource of the folder that makes it, so that the blueprint gives it a place by the same rules as any other.
 */
export function madeByDeploy(deploy: string): Record<string, Resource[]> {
  const names = /^GCP_SITES = \(("[a-z0-9-]+"(?:, "[a-z0-9-]+")*)\)$/m.exec(deploy);
  if (!names) throw new Error("deploy.py: GCP_SITES is not a list of names, which the pictures cannot read");
  return { gcp: [{ stack: "site/deploy", type: "google_firebase_hosting_site", name: "site", settings: [`site_id = ${names[1]!.split(", ")[0]}`], many: null, parent: null, body: [] }] };
}
export const MADE_BY_DEPLOY = madeByDeploy(DEPLOY);

/** Who may sign in to the clouds: one subject for each repo and kind of work, and the cost identity's. */
export { SUBJECTS, COST };
/** Every JSON file of bootstrap/ as text, by its name, for the fingerprints of those that a picture is drawn from. */
export const BOOTSTRAP_TEXT: Record<string, string> = Object.fromEntries(
  Object.entries(import.meta.glob("../../../../bootstrap/*.json", { query: "?raw", import: "default", eager: true }) as Record<string, string>).map(([path, text]) => [path.split("/").at(-1)!, text]),
);
/** Every JSON file of bootstrap/, by its name: where the bootstrap's Terraform reads the subjects that it trusts. */
export const BOOTSTRAP_JSON: Record<string, unknown> = Object.fromEntries(
  Object.entries(import.meta.glob("../../../../bootstrap/*.json", { import: "default", eager: true })).map(([path, data]) => [path.split("/").at(-1)!, data]),
);

/** The nights that GitHub's clock started, as the importer wrote them. */
export const NIGHTS = JSON.parse(NIGHTS_FILE);

/** How old the night may be at most, in hours, before a deploy stops. */
export function gateHours(checks = CHECKS): number {
  const hits = [...checks.matchAll(/^MAX_HOURS_SINCE_DESTROY = (\d+)$/gm)];
  if (hits.length !== 1) throw new Error("github_checks.py: no line MAX_HOURS_SINCE_DESTROY, or two");
  return Number(hits[0]![1]);
}
export const HOURS = gateHours();

/** Whether the deploy script asks about the night before it changes a cloud: in its step apply, before it signs in, and stops
 * at what it hears. */
export function gated(deploy = DEPLOY): boolean {
  const apply = deploy.indexOf('if args.step == "apply":');
  const asks = deploy.indexOf("problems = check_schedules(", apply);
  const signs = deploy.indexOf("sign_in_with_github(", apply);
  // The two lines right after the question: if there are problems, it stops.
  const [, first, second] = deploy.slice(asks).split("\n");
  return apply >= 0 && asks > apply && signs > asks && first?.trim() === "if problems:" && (second?.trim().startsWith("raise Stop(") ?? false);
}
export const GATED = gated();

/** When GitHub's clock starts the night, in UTC. */
export const NIGHT_TIMES = cronTimes(NIGHT);

/** A fingerprint of each file that a picture is drawn from: anyone can check it against the file with sha256sum. */
export const print = (text: string): string => createHash("sha256").update(text, "utf8").digest("hex").slice(0, 12);
export const PRINTS = {
  run: [["site.yml", SITE], ["nightly-destroy.yml", NIGHT], ["github_checks.py", CHECKS], ["deploy.py", DEPLOY], ["site.json", OWN_FILE]].map(([file, text]) => ({ file: file!, print: print(text!) })),
  alone: [
    ...[...Object.entries(FILES), ["stacks.json", STACKS_FILE]].map(([file, text]) => ({ file: file!, tf: undefined as number | undefined, print: print(text!) })),
    // The .tf files of every stack, one after the other in the order of their paths.
    { file: ".tf", tf: Object.keys(STACK_FILES).length, print: print(Object.keys(STACK_FILES).toSorted().map((path) => STACK_FILES[path]).join("")) },
  ],
  nights: [["nights.json", NIGHTS_FILE], ["nightly-destroy.yml", NIGHT]].map(([file, text]) => ({ file: file!, print: print(text!) })),
  // A1 names the files of bootstrap/ that it read; these are the .tf files after them.
  keys: [{ file: ".tf", tf: Object.keys(STACK_FILES).length, print: print(Object.keys(STACK_FILES).toSorted().map((path) => STACK_FILES[path]).join("")) }],
  map: [
    ...[["stacks.json", STACKS_FILE], ["github_checks.py", CHECKS], ["cost.json", COST_FILE]].map(([file, text]) => ({ file: file!, tf: undefined as number | undefined, print: print(text!) })),
    { file: ".tf", tf: Object.keys(STACK_FILES).length, print: print(Object.keys(STACK_FILES).toSorted().map((path) => STACK_FILES[path]).join("")) },
  ],
};
