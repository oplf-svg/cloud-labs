// Fetches the rounds of the arena that are not in evidence/arena yet, and saves each one as the arena gave it, byte for byte: also
// one that the attack won, one that nobody could judge and one that never began.
//
//   node scripts/fetch-arena.mjs <the arena's address> [<name of a round> ...]
//
// The address is given and not written down here, because the arena's deploys print no address. Only GET is sent: once for the list,
// and once for each new round. Nothing is saved if anything is not in its form, or if the files would not add up to the arena's own
// counts. The list holds the newest 30 rounds; an older one that is missing can be asked for by its name.
// It is not named import-*, since the weekly import does not run it.
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { ATTACKS, END, MESSAGES, REASONS, RESULTS, roundOf, unplayed } from "../pages/src/arena/record.ts";

export const ADDRESS = /^https:\/\/[a-z0-9]{10,64}\.lambda-url\.eu-west-2\.on\.aws\/?$/;
const NAME = /^\d{8}-\d{6}-[a-z0-9]{6}$/;
const IMAGE = /^(?!0{40})[0-9a-f]{40}$/;
/** No account, no address and no name of a person (pages/test/arena.test.ts). */
const PRIVATE = /(?<!\d)\d{12}(?!\d)|https?:|arn:|@/;
const FOLDER = fileURLToPath(new URL("../evidence/arena/", import.meta.url));

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const whole = (value, most) => Number.isInteger(value) && value >= 0 && value <= most;
const need = (right, what) => {
  if (!right) throw new Error(`${what} is not in the expected form, so nothing was saved`);
};

function read(text, what) {
  try {
    return JSON.parse(text);
  } catch {
    need(false, what);
  }
}

function judged(verdict, what) {
  need(object(verdict) && ATTACKS.includes(verdict.attack) && RESULTS.includes(verdict.result) && Array.isArray(verdict.why) && verdict.why.every((why) => REASONS.includes(why)), what);
  need(whole(verdict.down, END + 1) && whole(verdict.sent, MESSAGES) && whole(verdict.stored, MESSAGES) && typeof verdict.image === "string" && IMAGE.test(verdict.image), what);
}

/** The door's list: how often each attack ended in each way, and the names of the newest rounds. */
export function listOf(text) {
  const list = read(text, "the list");
  need(object(list) && object(list.counts) && Array.isArray(list.rounds) && Array.isArray(list.lost), "the list");
  for (const [attack, ends] of Object.entries(list.counts)) {
    need(ATTACKS.includes(attack) && object(ends) && Object.entries(ends).every(([result, n]) => RESULTS.includes(result) && whole(n, 1e6)), "the list's counts");
  }
  for (const entry of [...list.rounds, ...list.lost]) need(object(entry) && typeof entry.round === "string" && NAME.test(entry.round), "a name in the list");
  return list;
}

/** One round as the door gave it. `listed` is its line in the list, if it has one: the two have to say the same. */
export function check(name, text, listed) {
  const what = `round ${name}`;
  const file = read(text, what);
  need(object(file) && Object.keys(file).toSorted().join() === "healer,round,steps,verdict" && file.round === name && !PRIVATE.test(text), what);
  need(Array.isArray(file.steps) && file.steps.length <= 500 && file.steps.every((step) => object(step) && whole(step.at, 4e12) && /^[a-z]+$/.test(step.kind)), what);
  need(Array.isArray(file.healer) && file.healer.length <= 200 && file.healer.every((one) => object(one) && typeof one.word === "string" && typeof one.at === "string"), what);
  judged(file.verdict, what);
  const round = roundOf(file) ?? unplayed(file);
  // What the page could not read of a round would be left out without a word.
  need(round && (round.seconds.length === 0 || round.seconds.length === file.steps.filter(({ kind }) => kind === "second").length), what);
  if (listed) need(["attack", "result", "down", "sent", "stored", "image"].every((key) => listed[key] === file.verdict[key]), `${what}, held against the list,`);
  return file;
}

/** Where the files and the door's counts differ, in words. */
export function apart(counts, verdicts) {
  return ATTACKS.flatMap((attack) =>
    RESULTS.flatMap((result) => {
      const [door, here] = [counts[attack]?.[result] ?? 0, verdicts.filter((one) => one.attack === attack && one.result === result).length];
      return door === here ? [] : [`${attack} ${result}: the arena counts ${door}, the files would be ${here}`];
    }),
  );
}

/** Saves what is missing in `folder`, and gives the names. `get` asks the arena for a path, or is a stand-in for that. */
export async function fetchRounds(get, folder, named = []) {
  const have = new Map(readdirSync(folder).filter((one) => one.endsWith(".json")).map((one) => [one.slice(0, -5), read(readFileSync(join(folder, one), "utf8"), one).verdict]));
  const list = listOf((await get("/rounds")).toString("utf8"));
  const listed = new Map([...list.lost, ...list.rounds].map((entry) => [entry.round, entry]));
  for (const name of named) need(NAME.test(name), `the name ${name}`);
  const names = [...new Set([...listed.keys(), ...named])].filter((name) => !have.has(name)).toSorted();
  const fresh = [];
  // One after the other: the arena is small, and nothing is in a hurry.
  for (const name of names) {
    const body = await get(`/rounds/${name}`);
    fresh.push({ name, body, verdict: check(name, body.toString("utf8"), listed.get(name)).verdict });
  }
  const wrong = apart(list.counts, [...have.values(), ...fresh.map(({ verdict }) => verdict)]);
  if (wrong.length > 0) throw new Error(`Nothing was saved. ${wrong.join(". ")}. If a round has just ended, run it again. If more than 30 are new, give the older names after the address.`);
  // "wx": a round on file is never written over.
  for (const { name, body } of fresh) writeFileSync(join(folder, `${name}.json`), body, { flag: "wx" });
  return { saved: names, total: have.size + fresh.length };
}

/** Asks the arena at `address`. No other address is followed. `ask` is fetch, or a stand-in for it. */
export function door(address, ask = fetch) {
  need(ADDRESS.test(address ?? ""), "the arena's address");
  return async (path) => {
    const answer = await ask(address.replace(/\/$/, "") + path, { method: "GET", redirect: "error", signal: AbortSignal.timeout(20_000) });
    if (answer.status !== 200) throw new Error(`the arena answered ${path} with HTTP ${answer.status}, so nothing was saved`);
    const body = Buffer.from(await answer.arrayBuffer());
    need(body.length <= 1_000_000, `the answer to ${path}`);
    return body;
  };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const [address, ...named] = process.argv.slice(2);
  const { saved, total } = await fetchRounds(door(address), FOLDER, named);
  console.log(`${saved.length} new rounds saved, ${total} on file, and they add up to the arena's counts`);
}
