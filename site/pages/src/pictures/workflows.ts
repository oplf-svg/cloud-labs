// Reads the jobs of a workflow file, for the pictures: their names, what each needs, its environment, and which clouds it
// reaches. Only the forms that these files use are read. Anything else stops the build, so that a picture never leaves out
// what it did not understand.

export interface Job {
  id: string;
  needs: string[];
  environment: string | null;
  /** The secrets and variables that the job names, in the order of the alphabet. */
  secrets: string[];
  /** The clouds that it reaches: by its secrets and variables, or by a cloud's own sign-in action. In the order of the given clouds. */
  clouds: string[];
  /** It deploys the site: it runs the deploy script's step that changes a cloud. */
  deploys: boolean;
  /** Which stack's deploy script it runs, by the stack's folder at the root (site for site/deploy/deploy.py), if it deploys. */
  deployed?: string;
  /** The jobs that it takes something from: a result or output (needs.<job>.…), or an artifact. In the order of the alphabet. */
  reads: string[];
  /** Its condition, as written, or null: then it runs only if every job it waits for succeeded. */
  condition: string | null;
}

/** Secrets and variables that belong to no cloud. A new one has to be named here before any picture can be drawn. */
export const NEUTRAL = ["FIX_APP_CLIENT_ID", "FIX_APP_PRIVATE_KEY", "HANDS_OFF", "IMPORT_APP_CLIENT_ID", "IMPORT_APP_PRIVATE_KEY", "JUDGE_APP_CLIENT_ID", "JUDGE_APP_PRIVATE_KEY", "PACKAGES_APP_CLIENT_ID", "PACKAGES_APP_PRIVATE_KEY", "PRIVATE_TERMS", "REPAIR", "REPAIR_APP_CLIENT_ID", "REPAIR_APP_PRIVATE_KEY", "RESEND", "RESEND_APP_CLIENT_ID", "RESEND_APP_PRIVATE_KEY", "RESTART", "UNDO"];
/**
 * The names of the domain's zone on Cloudflare (dns.yml). Cloudflare is a provider of no cloud, like its resources in stacks.ts,
 * so these reach none of the clouds. Each is said here by itself, not by its prefix, so that a new one still stops the build until
 * someone looks at it. Unlike NEUTRAL, a token here is no key to any cloud: the blueprint does not count it against "no secret
 * named as a key" (blueprint.ts).
 */
export const CLOUDFLARE = ["CLOUDFLARE_LOOK_TOKEN", "CLOUDFLARE_API_TOKEN", "DNS_COPIES", "DNS_FRONT", "DNS_HOMES", "DNS_PROOFS", "DNS_DOMAIN"];
/** The clouds' own sign-in actions: a job that uses one reaches that cloud, with or without a secret. */
export const SIGN_IN: Record<string, string> = { "aws-actions/configure-aws-credentials": "aws", "azure/login": "azure", "google-github-actions/auth": "gcp" };
/** Commands and literal names in a workflow that reach a cloud without a secret. Not every way there is: see the page's limits. */
export const COMMANDS: [RegExp, string][] = [[/\barn:aws[a-z-]*:/i, "aws"], [/\baws\s+(?:sts|configure|sso)\b/, "aws"], [/\baz\s+login\b/, "azure"], [/\bgcloud\s+auth\b/, "gcp"]];
/** The keys that a job may have. Any other, or one quoted or merged, stops the build. */
const KEYS = ["runs-on", "timeout-minutes", "permissions", "env", "steps", "needs", "environment", "if", "outputs", "name", "strategy", "concurrency", "continue-on-error", "defaults", "uses", "with", "secrets"];

const NAME = /^[a-z0-9][a-z0-9_-]*$/;
// GitHub reads the names of its contexts in any case.
const VALUE = /\$\{\{\s*(secrets|vars)\.([A-Za-z0-9_]+)\s*\}\}/gi;

function fail(file: string, what: string): never {
  throw new Error(`${file}: ${what}, which the pictures cannot read`);
}

/** Lines without the ones that are only a comment. */
const code = (lines: string[]) => lines.filter((line) => !line.trim().startsWith("#"));

/** The artifacts that a job uploads or downloads, by their names. A download without a name takes them all, which stops the build. */
function artifacts(file: string, id: string, lines: string[], action: "upload" | "download"): string[] {
  const names: string[] = [];
  const indent = (line: string) => line.search(/\S/);
  lines.forEach((line, i) => {
    const uses = new RegExp(`^(\\s*(?:-\\s+)?)uses:\\s*["']?actions/${action}-artifact@`).exec(line);
    if (!uses) return;
    // The step's keys start where `uses` starts. Its first line is the one with the step's dash: this one, or one above it, as
    // when the step's `if:` or `name:` comes first.
    const column = uses[1]!.length;
    const dash = (one: string) => /^(\s*)-\s+/.exec(one)?.[0].length === column;
    let first = i;
    while (first > 0 && !dash(lines[first]!) && indent(lines[first - 1]!) >= column - 2) first--;
    if (!dash(lines[first]!)) fail(file, `an ${action} of ${id} without exactly one name`);
    const after = lines.slice(first + 1).findIndex((next) => indent(next) < column);
    const step = lines.slice(first, after < 0 ? undefined : first + 1 + after);
    // Its inputs: the lines under its one `with:`.
    const key = (one: string) => (dash(one) ? one.slice(column) : indent(one) === column ? one.trim() : null);
    const withs = step.flatMap((one, j) => (/^with:\s*(?:#.*)?$/.test(key(one) ?? "") ? [j] : []));
    const end = withs.length === 1 ? step.slice(withs[0]! + 1).findIndex((next) => indent(next) <= column) : -1;
    const inputs = withs.length === 1 ? step.slice(withs[0]! + 1, end < 0 ? undefined : withs[0]! + 1 + end) : [];
    const named = inputs.map((one) => /^\s*name:\s*([a-z0-9_.-]+)\s*$/.exec(one)?.[1]).filter((one) => one !== undefined);
    if (named.length !== 1 || inputs.some((one) => /^\s*pattern:/.test(one))) fail(file, `an ${action} of ${id} without exactly one name`);
    names.push(named[0]!);
  });
  return names;
}

/** The jobs of one workflow, in the order of the file. `clouds` are the ids of the clouds, as in clouds.json. */
export function readJobs(text: string, file: string, clouds: string[]): Job[] {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  // YAML's anchors, aliases and merge keys would copy lines from elsewhere where this reader does not look.
  if (code(lines).some((line) => /:\s+[&*][A-Za-z]|^\s*-\s+\*[A-Za-z]|<<\s*:/.test(line))) fail(file, "an anchor, alias or merge key");
  const start = lines.indexOf("jobs:");
  if (start < 0 || lines.indexOf("jobs:", start + 1) >= 0) fail(file, "no line `jobs:`, or two");
  const end = lines.findIndex((line, i) => i > start && /^\S/.test(line) && !line.startsWith("#"));
  const body = lines.slice(start + 1, end < 0 ? undefined : end);
  const jobs: { id: string; lines: string[] }[] = [];
  for (const line of body) {
    const top = /^ {2}([^\s#:][^:]*):\s*(?:#.*)?$/.exec(line);
    if (top) {
      if (!NAME.test(top[1]!)) fail(file, `the job name ${top[1]}`);
      jobs.push({ id: top[1]!, lines: [] });
    } else if (/^ {2}\S/.test(line) && !/^ {2}#/.test(line)) fail(file, `the line "${line.trim()}" among the jobs`);
    else if (line.trim() && !line.trim().startsWith("#")) {
      if (jobs.length === 0) fail(file, "something before the first job");
      jobs.at(-1)!.lines.push(line);
    }
  }
  if (jobs.length === 0) fail(file, "no jobs");
  if (new Set(jobs.map(({ id }) => id)).size !== jobs.length) fail(file, "a job twice");
  // Secrets or variables outside the jobs, such as an env of the whole workflow, would reach every job unseen.
  const outside = code([...lines.slice(0, start), ...(end < 0 ? [] : lines.slice(end))]).join("\n");
  if (/\b(?:secrets|vars)\b/i.test(outside)) fail(file, "secrets or variables outside the jobs");
  const read = jobs.map(({ id, lines: own }) => {
    for (const line of own.filter((one) => /^ {4}\S/.test(one))) {
      const key = /^ {4}([a-z-]+):/.exec(line)?.[1];
      if (!key || !KEYS.includes(key)) fail(file, `the key of "${line.trim()}" in ${id}`);
    }
    const key = (name: string) => own.filter((line) => line.startsWith(`    ${name}:`));
    if (key("uses").length > 0 || key("secrets").length > 0 || key("with").length > 0) fail(file, `${id} calls another workflow`);
    // needs: one name, or a list on the same line.
    const needLines = key("needs");
    if (needLines.length > 1) fail(file, `${id} names needs twice`);
    let needs: string[] = [];
    if (needLines[0]) {
      const said = /^ {4}needs:\s*(?:\[([^\]]*)\]|([a-z0-9_-]+))\s*(?:#.*)?$/.exec(needLines[0]);
      if (!said) fail(file, `the needs of ${id}`);
      needs = said[1] !== undefined ? said[1].split(",").map((one) => one.trim()) : [said[2]!];
      if (needs.some((one) => !NAME.test(one)) || new Set(needs).size !== needs.length) fail(file, `the needs of ${id}`);
    }
    // environment: a name, or a block whose name is on the next line.
    const envLines = key("environment");
    if (envLines.length > 1) fail(file, `${id} names an environment twice`);
    let environment: string | null = null;
    if (envLines[0]) {
      // One expression is known, the site's deploy that a person can start as production: what a push gets is the site.
      const inline = /^ {4}environment:\s*([a-z0-9_-]+)\s*(?:#.*)?$/.exec(envLines[0]) ?? /^ {4}environment: \$\{\{ inputs\.as-production && 'production' \|\| '(site)' \}\}$/.exec(envLines[0]);
      const next = own[own.indexOf(envLines[0]) + 1] ?? "";
      const block = /^ {4}environment:\s*$/.test(envLines[0]) ? /^ {6}name:\s*([a-z0-9_-]+)\s*$/.exec(next) : null;
      environment = inline?.[1] ?? block?.[1] ?? fail(file, `the environment of ${id}`);
    }
    const ifLines = key("if");
    if (ifLines.length > 1) fail(file, `${id} names a condition twice`);
    const condition = ifLines[0] ? ifLines[0].replace(/^ {4}if:\s*/, "").trim() : null;
    if (condition === "" || condition === "|" || condition === ">") fail(file, `the condition of ${id}`);
    // Every mention of secrets or variables has to be one of the plain form, or the job could name one that the picture does not see.
    const all = own.join("\n");
    // In a condition a variable may also be compared with a word, as a switch is: vars.UNDO == 'on'.
    const switches = [...(condition ?? "").matchAll(/\bvars\.([A-Za-z0-9_]+) == '/g)].map((hit) => hit[1]!);
    const named = [...[...all.matchAll(VALUE)].map((hit) => hit[2]!), ...switches];
    if ((all.match(/\b(?:secrets|vars)\b/gi) ?? []).length !== named.length) fail(file, `secrets or variables in another form in ${id}`);
    const unique = [...new Set(named)].toSorted();
    const ofCloud = (name: string) => clouds.filter((cloud) => name.toUpperCase().startsWith(`${cloud.toUpperCase()}_`));
    for (const name of unique) if (ofCloud(name).length === 0 && !NEUTRAL.includes(name.toUpperCase()) && !CLOUDFLARE.includes(name.toUpperCase())) fail(file, `the secret or variable ${name} of ${id}, of no known cloud`);
    const signs = own.flatMap((line) => Object.entries(SIGN_IN).filter(([action]) => new RegExp(`uses:\\s*["']?${action.replace("/", "\\/")}@`, "i").test(line)).map(([, cloud]) => cloud));
    const commands = COMMANDS.filter(([pattern]) => pattern.test(code(own).join("\n"))).map(([, cloud]) => cloud);
    const used = clouds.filter((cloud) => unique.some((name) => ofCloud(name).includes(cloud)) || signs.includes(cloud) || commands.includes(cloud));
    if (own.some((line) => /uses:\s*["']?actions\/cache[@/]/.test(line))) fail(file, `a cache in ${id}`);
    // An action of the repo itself, or artifacts fetched by the command line, would go round what is read here.
    if (own.some((line) => /uses:\s*["']?\.\//.test(line))) fail(file, `an action of the repo in ${id}`);
    if (own.some((line) => /\bgh\s+(?:run\s+download|api\b[^\n]*artifacts)/.test(line))) fail(file, `artifacts fetched by a command in ${id}`);
    const deploys = own.some((line) => /\bdeploy\.py\s+apply\b/.test(line));
    const deployed = own.map((line) => /(?:^|[\s/])([a-z0-9-]+)\/deploy\/deploy\.py\s+apply\b/.exec(line)?.[1]).find(Boolean);
    // What it takes from the jobs that it waits for. needs[…], toJSON(needs) and the like take everything.
    const plain = [...all.matchAll(/\bneeds\s*\.\s*([a-z0-9_-]+)/gi)].map((hit) => hit[1]!.toLowerCase());
    const mentions = (code(own).filter((line) => !line.startsWith("    needs:")).join("\n").match(/\bneeds\b/gi) ?? []).length;
    const reads = mentions > plain.length ? [...needs] : [...new Set(plain)];
    return { id, needs, environment, secrets: unique, clouds: used, deploys, ...(deployed ? { deployed } : {}), reads, condition, uploads: artifacts(file, id, own, "upload"), downloads: artifacts(file, id, own, "download") };
  });
  return read.map(({ uploads: _, downloads, ...job }) => {
    for (const need of job.needs) if (!read.some(({ id }) => id === need)) fail(file, `${job.id} needs ${need}, which is not there`);
    // An artifact comes from the job that uploads it: taking it is taking something from that job.
    const from = downloads.flatMap((name) => {
      const makers = read.filter((other) => other.uploads.includes(name)).map((other) => other.id);
      if (makers.length !== 1) fail(file, `the artifact ${name} of ${job.id}, which not exactly one job uploads`);
      return makers;
    });
    const reads = [...new Set([...job.reads, ...from])].toSorted();
    // It has to wait for what it takes: directly, or through the jobs it waits for.
    const before = new Set<string>();
    const walk = (id: string) => {
      for (const need of read.find((one) => one.id === id)?.needs ?? []) if (!before.has(need)) (before.add(need), walk(need));
    };
    walk(job.id);
    for (const one of reads) if (!before.has(one)) fail(file, `${job.id} takes something from ${one} without waiting for it`);
    return { ...job, reads };
  });
}

/** How far down each job stands: 0 for one that needs nothing, else one more than the furthest of those it needs. */
export function depths(jobs: Job[]): Map<string, number> {
  const depth = new Map<string, number>();
  const visit = (id: string, path: string[]): number => {
    if (path.includes(id)) throw new Error(`a circle of needs: ${[...path, id].join(" → ")}`);
    const known = depth.get(id);
    if (known !== undefined) return known;
    const job = jobs.find((one) => one.id === id)!;
    const here = job.needs.length === 0 ? 0 : 1 + Math.max(...job.needs.map((need) => visit(need, [...path, id])));
    depth.set(id, here);
    return here;
  };
  for (const { id } of jobs) visit(id, []);
  return depth;
}
