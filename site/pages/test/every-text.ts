import { CLAIMS } from "../src/text/claims.ts";
import { WAYS } from "../src/text/front.ts";
import { BUILDING, LIVE, SKILLS } from "../src/text/glance.ts";
import { NOTES } from "../src/text/notes.ts";
import { WORDS, recorderData } from "../src/text/recordings.ts";
import { LANGS, type Lang, type Text } from "../src/text/types.ts";

/** What the functions among the words are asked here. A new one needs a line. */
const ASKED: Record<string, unknown[][]> = {
  description: [["X"]],
  night: [["02:17 and 04:17"]],
  gate: [[36]],
  state: [["s3"]],
  order: [["X", "Y"]],
  joined: [[31]],
  tier: [["plan", "plan", false], ["apply", "production", true]],
  summary: [["X"]],
  links: [["X"]],
  trust: [["main"]],
  region: [["eu-west-2"]],
  settingsIn: [["centralus"]],
  resources: [[1], [2]],
  firstAbout: [["X"]],
  latestAbout: [["X", "Y", "Z"]],
  runs: [[1, 5]],
  runName: [[5, "X"]],
  title: [["X"]],
  newer: [[5]],
  verdict: [[5, 0], [5, 1], [5, 2]],
  built: [["X", true], ["X", false]],
  copy: [["X"]],
  firstSeen: [["X"]],
  ignores: [["X"]],
  // One name for two functions: the copy that is off (one argument), and the workflow in a state on /live/ (two).
  off: [["X", "Y"]],
  served: [["X"]],
  count: [[{ proven: 1, shown: 1, rehearsed: 1, planned: 0 }], [{ proven: 2, shown: 2, rehearsed: 3, planned: 4 }]],
  on: [["X"]],
  failed: [["X"]],
  notYet: [["X"]],
  // /proof/ 1: the lines that a claim stands on, one and more; the run they are from; a stage that moved; the folded runs.
  lines: [[1], [3]],
  at: [["X", "Y"]],
  limit: [["on Mondays at 06:00 UTC"]],
  moved: [["X", "Y"]],
  counted: [["Google Cloud", "December 5, 2026", "AWS and Azure"]],
  older: [[1], [4]],
  old: [[7]],
  run: [[5]],
  lead: [["X"]],
  line: [["X"]],
  first: [["X"]],
  who: [["X", "Y"]],
  part: [["X"]],
  asked: [["X"]],
  stand: [[{ proven: 1, shown: 1, rehearsed: 1, planned: 0 }, 3], [{ proven: 2, shown: 2, rehearsed: 3, planned: 4 }, 11]],
  refused: [["X", "Y"]],
  attempt: [[2]],
  took: [[0], [5]],
  late: [[0], [5], [75]],
  started: [["X"]],
  change: [["X", "Y"]],
  waiting: [["X"]],
  showcase: [["showcase-live", "X"]],
  repos: [[5]],
  heard: [["X"]],
  since: [["X"], [null]],
  receiver: [["X"]],
  fallback: [["X"]],
  asOf: [["X"]],
  red: [[1], [2]],
  result: [["X", ""], ["X", "Y, Z"]],
  identities: [["aws", 16], ["azure", 16], ["gcp", 16]],
  step: [[1], [3]],
  names: [["X"]],
  // /hands-off/.
  caption: [["X"]],
  about: [["X"]],
  runsOn: [["X"]],
  after: [[19]],
  numbered: [[1, "X"]],
  google: [["X"]],
  has: [["X"]],
  byHand: [[2, 2]],
};

const inEvery = <T>(from: (lang: Lang) => T) => Object.fromEntries(LANGS.map((lang) => [lang, from(lang)])) as Record<Lang, T>;

/** The same place in every language. */
function* together(values: Record<Lang, unknown>, path: string): Generator<[string, Text]> {
  const { en } = values;
  if (typeof en === "string") yield [path, values as Text];
  else if (typeof en === "function") {
    const name = path.slice(path.lastIndexOf(".") + 1);
    if (!ASKED[name]) throw new Error(`${path} is a function, and nothing is asked of it`);
    for (const given of ASKED[name]) yield* together(inEvery((lang) => (values[lang] as (...given: unknown[]) => unknown)(...given)), `${path}(${JSON.stringify(given)})`);
  } else if (en && typeof en === "object") {
    for (const key of Object.keys(en)) yield* together(inEvery((lang) => (values[lang] as Record<string, unknown>)[key]), `${path}.${key}`);
  }
}

/** The texts that stand next to each other in one place. */
function* apart(value: unknown, path: string): Generator<[string, Text]> {
  if (!value || typeof value !== "object") return;
  if ("en" in value && "fr" in value) yield [path, value as Text];
  else for (const [key, item] of Object.entries(value)) yield* apart(item, `${path}.${key}`);
}

/** Every text of the site in every language, with where it is. Names and the test's own words are the same in all of them, and left out. */
export const everyText = (): [string, Text][] =>
  [
    ...together(WORDS, "words"),
    ...together(inEvery((lang) => recorderData(lang).recordings), "recordings"),
    ...apart(CLAIMS, "claims"),
    ...apart(NOTES, "notes"),
    ...apart(LIVE, "glance.live"),
    ...apart(SKILLS, "glance.skills"),
    ...apart(BUILDING, "glance.building"),
    ...apart(WAYS, "front.ways"),
  ].filter(([, text]) => new Set(Object.values(text)).size > 1);
