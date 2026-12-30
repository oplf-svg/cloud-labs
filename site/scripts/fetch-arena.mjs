// Fetches the rounds of the arena that are not in evidence/arena yet, and saves each one as the arena gave it, byte for byte: also
// one that the attack won, one that nobody could judge and one that never began.
//
//   node scripts/fetch-arena.mjs <the arena's address> [<name of a round> ...]
//
// The address is given and not written down here, because the arena's deploys print no address. Only GET is sent: once for the list,
// and once for each new round. Nothing is saved if anything is not in its form, or if the files would not add up to the arena's own
// counts. The list holds the newest 30 rounds; an older one that is missing can be asked for by its name.
// It is not named import-*, since the weekly import does not run it.
import { readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { ATTACKS, END, MESSAGES, REASONS, RESULTS, roundOf, unplayed } from "../pages/src/arena/record.ts";

export const ADDRESS = /^https:\/\/[a-z0-9]{10,64}\.lambda-url\.eu-west-2\.on\.aws\/?$/;
const NAME = /^\d{8}-\d{6}-[a-z0-9]{6}$/;
const WRITTEN = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/;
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
  need(Array.isArray(file.healer) && file.healer.length <= 200 && file.healer.every((one) => object(one) && typeof one.word === "string" && WRITTEN.test(one.at) && !Number.isNaN(Date.parse(one.at))), what);
  judged(file.verdict, what);
  if (file.verdict.by !== "owner") throw new Error(`${what} is not only the owner's: the page says that only the owner's rounds are shown (limits, in pages/src/text/arena.ts). Change those words first. Nothing was saved`);
  const round = roundOf(file) ?? unplayed(file);
  // What the page could not read of a round would be left out without a word.
  need(round && round.seconds.length === file.steps.filter(({ kind }) => kind === "second").length, what);
  // A round that never began has no start to place the healer's times after.
  need(file.steps.every(({ kind }) => kind === "unready") || round.healer.length === file.healer.length, what);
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
export async function fetchRounds(get, folder, named = [], write = writeFileSync) {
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
  if (wrong.length > 0) {
    throw new Error(`Nothing was saved. ${wrong.join(". ")}. If a round has just ended, run it again. The arena lists only its newest 30 rounds, and its newest 30 lost ones. An older name of the owner's rounds stands in the log of the run of the workflow arena that played it, in lines like "Round 1 of 5: off, <name>": give such names after the address.`);
  }
  // "wx": a round on file is never written over.
  const written = [];
  try {
    for (const { name, body } of fresh) {
      const path = join(folder, `${name}.json`);
      written.push(path);
      write(path, body, { flag: "wx" });
    }
  } catch (problem) {
    // The one that was there already is not this run's to remove.
    for (const path of problem.code === "EEXIST" ? written.slice(0, -1) : written) rmSync(path, { force: true });
    throw problem;
  }
  return { saved: names, total: have.size + fresh.length };
}

/** Asks the arena at `address`. No other address is followed. `ask` is fetch, or a stand-in for it. */
export function door(address, ask = fetch) {
  need(ADDRESS.test(address ?? ""), "the arena's address");
  return async (path) => {
    const answer = await ask(address.replace(/\/$/, "") + path, { method: "GET", redirect: "error", signal: AbortSignal.timeout(20_000) });
    if (answer.status !== 200) throw new Error(`the arena answered ${path} with HTTP ${answer.status}, so nothing was saved`);
    const pieces = [];
    let size = 0;
    // Leaving the loop by the error stops the reading.
    for await (const piece of answer.body ?? []) {
      size += piece.length;
      need(size <= 1_000_000, `the answer to ${path}`);
      pieces.push(piece);
    }
    return Buffer.concat(pieces);
  };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const [address, ...named] = process.argv.slice(2);
  const { saved, total } = await fetchRounds(door(address), FOLDER, named);
  console.log(`${saved.length} new rounds saved, ${total} on file, and they add up to the arena's counts`);
}
