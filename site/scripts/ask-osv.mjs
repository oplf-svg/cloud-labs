//   node scripts/ask-osv.mjs package-lock.json scripts/looked-at.json
//
// Asks OSV (osv.dev) about every package version of the site. Anything that OSV names stops the build, unless a person has
// looked at it: then it stands in looked-at.json with a reason and a last day. Older attacks have no id of their own kind
// there, so no id is let through for how it looks. deploy/build.sh asks it before anything is built, so nobody has to think of
// it. Sends only public names and versions, and prints nothing that is not in a known form.
import { readFileSync, realpathSync } from "node:fs";
import { pathToFileURL } from "node:url";

const NAME = /^(?:@[a-z0-9~._-]+\/)?[a-z0-9~._-]+$/i;
const VERSION = /^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?$/;
const ID = /^[A-Z]{2,10}-[0-9A-Za-z-]{4,40}$/;
const DAY = /^20\d\d-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])$/;

// An attack that OSV knows. If it does not know this one, its silence about the others means nothing.
export const KNOWN = { name: "debug", version: "4.4.2" };

/** Every version in the lock, once. Stops if there is anything that is not a plain package of npm. */
export function versions(lock) {
  const found = new Map();
  for (const [path, info] of Object.entries(lock.packages ?? {})) {
    if (!path.includes("node_modules/") || info.link) continue;
    const name = info.name ?? path.split("node_modules/").at(-1);
    if (!NAME.test(name) || !VERSION.test(info.version ?? "")) throw new Error("the list holds something that is not a package with a version");
    found.set(`${name}@${info.version}`, { name, version: info.version });
  }
  if (found.size < 100) throw new Error("the list is too short to be the site's");
  return [...found.values()];
}

/** What OSV names, and whether a person has looked at it. One answer for each question, or it is no answer. */
export function judge(asked, results, lookedAt, today) {
  if (results.length !== asked.length) throw new Error("OSV did not answer every question");
  const lines = [];
  for (const [i, { name, version }] of asked.entries()) {
    if (results[i]?.next_page_token) throw new Error("OSV has more to say than was read");
    for (const { id } of results[i]?.vulns ?? []) {
      if (!ID.test(id)) throw new Error("OSV named something in an unknown form");
      const seen = lookedAt.some((one) => one.id === id && one.package === name && one.version === version && one.why && DAY.test(one.until) && one.until >= today);
      lines.push({ name, version, id, seen });
    }
  }
  return lines;
}

async function ask(some) {
  const body = JSON.stringify({ queries: some.map(({ name, version }) => ({ package: { ecosystem: "npm", name }, version })) });
  const response = await fetch("https://api.osv.dev/v1/querybatch", { method: "POST", headers: { "content-type": "application/json" }, body, signal: AbortSignal.timeout(60_000) });
  if (response.status !== 200) throw new Error(`OSV answered HTTP ${response.status}`);
  return (await response.json()).results;
}

export async function main([lock, list], today, send = ask, say = console.log) {
  try {
    const packages = versions(JSON.parse(readFileSync(lock, "utf8")));
    const isKnown = ({ name, version }) => name === KNOWN.name && version === KNOWN.version;
    const lookedAt = JSON.parse(readFileSync(list, "utf8"));
    const ours = [];
    // Each question has the known attack in it, so that none of them can be answered with nothing.
    for (let i = 0; i < packages.length; i += 500) {
      const asked = [KNOWN, ...packages.slice(i, i + 500)];
      const lines = judge(asked, (await send(asked)) ?? [], lookedAt, today);
      if (!lines.some((line) => isKnown(line) && line.id.startsWith("MAL-"))) throw new Error("OSV does not know an attack that it has to know");
      ours.push(...(packages.slice(i, i + 500).some(isKnown) ? lines : lines.filter((line) => !isKnown(line))));
    }
    for (const { name, version, id, seen } of ours) say(`${seen ? "looked at" : "NEW      "} ${name} ${version}: ${id}`);
    const fresh = ours.filter(({ seen }) => !seen).length;
    say(`${packages.length} package versions: ${fresh} new, ${ours.length - fresh} looked at`);
    return fresh ? 1 : 0;
  } catch (problem) {
    // An answer that cannot be read quotes itself.
    say(`Not answered, so nothing is built: ${problem instanceof SyntaxError ? "something was not JSON" : problem.message}`);
    return 1;
  }
}

if (import.meta.url === pathToFileURL(realpathSync(process.argv[1] ?? ".")).href) process.exitCode = await main(process.argv.slice(2), new Date().toISOString().slice(0, 10));
