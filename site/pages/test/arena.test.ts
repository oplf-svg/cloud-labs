import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { LATE, events, frame, lengthOf } from "../src/arena/frame.ts";
import { ATTACKS, END, MESSAGES, REASONS, RESULTS, WORDS_OF_HEALER, roundOf, unplayed, type Round } from "../src/arena/record.ts";
import { choose, groups, mostDown, newest, tally, whyNot, type Recording } from "../src/arena/recordings.ts";
import { view } from "../src/arena/view.ts";
import { ARENA } from "../src/text/arena.ts";
import { LANGS } from "../src/text/types.ts";

const FOLDER = new URL("../fixtures/arena/", import.meta.url);
const python = (name: string) => readFileSync(new URL(`../../../arena/parts/${name}.py`, import.meta.url), "utf8");
const raw = (name: string) => JSON.parse(readFileSync(new URL(`${name}.json`, FOLDER), "utf8"));
const round = (name: string) => roundOf(raw(name))!;
const FILES = readdirSync(FOLDER).map((name) => name.replace(".json", "")).filter((name) => !name.startsWith("door-"));
const second = (one: Round, at: number) => one.seconds.find((look) => look.second === at)!.at;

describe("the record of a round", () => {
  it("knows the words and numbers of the parts that write it", () => {
    expect([...ATTACKS]).toEqual([.../^ATTACKS = \((.*)\)$/m.exec(python("common"))![1]!.matchAll(/"(\w+)"/g)].map(([, word]) => word));
    expect(python("common")).toContain(`ATTACK, DEADLINE, LAST_MESSAGE, END, APART = 20, 80, 100, ${END}, 300`);
    expect(python("rounds")).toContain(`SURVIVED, WON, UNJUDGED = ${RESULTS.map((word) => `"${word}"`).join(", ")}`);
    const judge = python("judge");
    const said = [...judge.matchAll(/(?:"why": \[|append\(|return )"([a-z_]+)"/g), ...python("reset").matchAll(/"why": \["([a-z_]+)"\]/g), .../wrong = \{(.*)\}/.exec(judge)![1]!.matchAll(/"([a-z]+)": 0/g)].map(([, word]) => word!);
    expect(said.length).toBeGreaterThan(15);
    expect([...REASONS].toSorted()).toEqual([...new Set(said)].toSorted());
    for (const word of new Set([...python("stand_in").matchAll(/note\("(\w+)"/g)].map(([, one]) => one))) expect(WORDS_OF_HEALER).toContain(word);
    expect(round("off").verdict!.sent).toBe(MESSAGES);
  });

  it("is the same from the file and from the door", () => {
    expect(round("door-off")).toEqual(round("off"));
  });

  it("lets nothing through that is not in its form", () => {
    const off = raw("off");
    const evil = "<img src=x onerror=alert(1)>";
    for (const [i, change] of [{ kind: "second", at: evil }, { kind: "second", at: off.steps[1].at, second: evil }, { kind: "second", at: off.steps[1].at, second: 0, taken: [evil], refused: 0, waiting: 0 }, { kind: evil, at: 1 }, null, 7].entries()) {
      const told = roundOf({ ...off, steps: [off.steps[0], change, ...off.steps.slice(2)] })!;
      expect(told.seconds.length, String(i)).toBe(round("off").seconds.length - 1);
    }
    const odd = roundOf({ ...off, attack: evil, image: evil, healer: [{ at: off.healer[0].at, word: evil, count: -1 }, { at: evil, word: "Refused", count: 1 }], verdict: { ...off.verdict, why: [evil] } })!;
    expect(JSON.stringify(odd)).not.toContain("img");
    expect([odd.attack, odd.image, odd.healer, odd.verdict!.why]).toEqual(["other", null, [{ at: round("off").healer[0]!.at, word: "other", count: 1 }], ["other"]]);
    expect(roundOf({ ...off, verdict: { ...off.verdict, result: evil } })!.verdict).toBeNull();
    for (const nothing of [null, 3, "x", [], {}, { steps: [] }, { round: null, on: false, state: "stuck" }]) expect(roundOf(nothing)).toBeNull();
  });
});

describe("what is seen of a round", () => {
  it("ends with the judge's own number of seconds, for every round", () => {
    expect(FILES.length).toBeGreaterThan(8);
    for (const name of FILES.filter((one) => one !== "part-died")) expect(frame(round(name), Infinity).down, name).toBe(round(name).verdict!.down);
  });

  it("shows the fall when a message is refused, and not when the attack is made", () => {
    for (const name of ["off", "broken"]) {
      const one = round(name);
      expect(frame(one, one.attacked!).server, name).toBe("takes");
      expect(frame(one, one.attacked!).events.at(-1)!.kind, name).toBe("attack");
      const fall = one.seconds.find(({ refused }) => refused)!;
      expect(fall.at).toBeGreaterThan(one.attacked!);
      expect([frame(one, fall.at - 1).server, frame(one, fall.at).server], name).toEqual(["takes", "refuses"]);
      expect(frame(one, Infinity).server, name).toBe("takes");
    }
  });

  it("knows nothing of what comes later", () => {
    const one = round("off");
    for (const now of [0, 5000, 21000, 26000, 40000]) {
      const cut: Round = { ...one, seconds: one.seconds.filter(({ at }) => at <= now), healer: one.healer.filter(({ at }) => at <= now), attacked: one.attacked! <= now ? one.attacked : null, struck: one.struck!.at <= now ? one.struck : null, ended: null, verdict: null };
      expect(frame(one, now), String(now)).toEqual(frame(cut, now));
    }
  });

  it("draws a round that still runs, and waits when nothing new is written down", () => {
    const one = round("door-running");
    const last = one.seconds.at(-1)!;
    expect([one.verdict, one.ended, frame(one, last.at).server, frame(one, last.at + LATE).server, frame(one, last.at + LATE + 1).server, frame(one, last.at + 60000).over]).toEqual([null, null, "refuses", "refuses", "missing", false]);
    // The clock of the outage stands still too: nobody knows how it went on.
    expect(frame(one, last.at + 60000).down).toBe(last.second - one.seconds.find(({ refused }) => refused)!.second);
  });

  it("shows a hole in the record as a hole", () => {
    const one = round("off");
    const holed = { ...one, seconds: one.seconds.filter(({ second }) => second < 50 || second > 59) };
    expect(events(holed).filter(({ kind }) => kind === "gap")).toEqual([{ at: second(one, 60), kind: "gap", from: 49, to: 60 }]);
    expect(frame(holed, second(one, 55)).server).toBe("missing");
    expect(frame(holed, second(one, 60)).server).toBe("takes");
  });

  it("shows a changed record until the healer has put it back, and for good if it has not", () => {
    const one = round("record");
    const back = one.healer.find(({ word }) => word === "Restored")!.at;
    expect([frame(one, one.struck!.at - 1).changed, frame(one, one.struck!.at).changed, frame(one, back).changed]).toEqual([null, one.struck!.number, null]);
    expect(frame(one, Infinity).down).toBe(0);
    expect(frame(round("lost-record"), Infinity).changed).toBe(0);
  });

  it("shows also what is missing at the start and at the end", () => {
    const one = round("off");
    const short = { ...one, seconds: one.seconds.filter(({ second }) => second >= 7 && second < 80) };
    expect(events(short).filter(({ kind }) => kind === "gap")).toEqual([{ at: second(one, 7), kind: "gap", from: 0, to: 7 }, { at: one.ended, kind: "gap", from: 79, to: END }]);
    expect(frame(short, Infinity).server).toBe("missing");
    // The last look was there, and the end is written a while after it.
    expect(frame({ ...one, ended: one.ended! + 9000 }, one.ended! + 8000).server).toBe("takes");
    expect(events({ ...one, ended: one.ended! + 9000 }).some(({ kind }) => kind === "gap")).toBe(false);
    const died = round("part-died");
    expect(frame({ ...died, seconds: died.seconds.slice(0, 50) }, Infinity).server).toBe("missing");
  });

  it("counts like the judge also if the end was never written down", () => {
    const one = round("lost-off");
    expect(frame({ ...one, ended: null }, Infinity).down).toBe(one.verdict!.down);
    expect(frame({ ...one, ended: null, verdict: null }, Infinity).down).toBe(one.verdict!.down - 1);
  });

  it("says what became of forged messages also if some got no answer", () => {
    const one = round("forged");
    const some = (accepted: number) => events({ ...one, struck: { ...one.struck!, landed: false, refused: 18, accepted } }).map(({ kind }) => kind);
    expect(some(1)).toContain("forged");
    expect(some(1)).not.toContain("failed");
    expect(some(0)).toEqual(expect.arrayContaining(["forged", "failed"]));
  });

  it("counts a message once, however often it is sent", () => {
    const one = frame(round("ten"), Infinity);
    expect([one.accepted.size, one.seconds.flatMap(({ taken }) => taken).length]).toEqual([MESSAGES, 10 * MESSAGES]);
  });

  it("never lets the healer's clock push it out of the round, and counts an old repair for nothing", () => {
    const off = raw("record");
    const shifted = roundOf({ ...off, healer: [{ at: new Date(off.steps[0].at - 800).toISOString(), word: "Restored", count: 1 }] })!;
    expect(shifted.healer).toEqual([{ at: 0, word: "Restored", count: 1 }]);
    expect(frame(shifted, Infinity).changed).toBe(0);
  });

  it("says what became of forged messages, and that a round is over", () => {
    expect(events(round("forged")).find(({ kind }) => kind === "forged")).toMatchObject({ refused: 20, accepted: 0 });
    for (const name of FILES) expect(frame(round(name), lengthOf(round(name))).over, name).toBe(true);
    expect(frame(round("off"), 90000).over).toBe(false);
  });
});

describe("what is published", () => {
  const made = Object.fromEntries(FILES.map((name) => [`/x/${name}.json`, raw(name)]));
  const real = { ...raw("off"), image: "a".repeat(40) };
  it("is nothing while there is no real round, and never a made-up one", () => {
    expect(choose({}, made, false)).toEqual([]);
    expect(() => choose({ "/x/20261230-101010-abc123.json": raw("off") }, made, false)).toThrow(/made-up/);
    expect(() => choose({ "/x/20261230-101010-abc123.json": {} }, made, false)).toThrow(/no round/);
    expect(() => choose({ "/x/other.json": { ...real, round: "20261230-101010-abc123" } }, made, false)).toThrow(/name/);
    expect(choose({}, made, true).map(({ id }) => id).toSorted()).toEqual([...FILES].toSorted());
  });
  it("counts a round that never began, and keeps it off the stage", () => {
    const verdict = { ...raw("off").verdict, attack: "off", image: real.image, result: "unjudged", why: ["not_ready"], down: 0, stored: 0 };
    const [unready, died] = ["20270102-101010-abc123", "20270101-101010-abc123"].map((name, i) => ({ round: name, steps: i ? [] : [{ at: 1, kind: "unready", what: ["empty"] }], healer: [], verdict }));
    const old = { ...real, round: "20261231-101010-abc123" };
    const all = choose(Object.fromEntries([old, unready, died].map((file) => [`/x/${file!.round}.json`, file])), {}, false);
    expect(all.map((one) => [one.id, one.unplayed ?? false])).toEqual([[unready!.round, true], [died!.round, true], [old.round, false]]);
    expect(newest(all).map(({ id }) => id)).toEqual([old.round]);
    expect(tally(all)[0]).toMatchObject({ played: 3, unjudged: 2 });
    // One that began is never taken for one that did not.
    expect(unplayed({ ...real, steps: [{ kind: "begin", at: "no" }] })).toBeNull();
  });
  it("puts the newest first, and shows no made-up one beside a real one", () => {
    const names = ["20261230-101010-abc123", "20261231-101010-abc123"];
    expect(choose(Object.fromEntries(names.map((name) => [`/x/${name}.json`, { ...real, round: name }])), made, false).map(({ id }) => id)).toEqual(names.toReversed());
  });
});

describe("what the stage offers, and what is counted", () => {
  const as = (id: string, attack: string, result: string | null, down = 0) =>
    ({ id, file: null, round: { ...round("off"), attack, verdict: result ? { result, why: [], down, sent: MESSAGES, stored: MESSAGES } : null } }) as Recording;
  // Newest first, as choose() gives them.
  const all = [as("5", "ten", "survived"), as("4", "off", "won", 60), as("3", "off", "survived", 3), as("2", "off", null), as("1", "off", "unjudged", 1)];
  it("is the newest of each attack, also if the attack won it", () => {
    expect(newest(all).map(({ id }) => id)).toEqual(["4", "5"]);
  });
  it("leaves no round out", () => {
    expect(tally(all)).toEqual([{ attack: "off", played: 4, survived: 1, won: 1, unjudged: 2, down: 60, unmeasured: 0 }, { attack: "ten", played: 1, survived: 1, won: 0, unjudged: 0, down: 0, unmeasured: 0 }]);
    expect(tally([])).toEqual([]);
  });
  it("is the same in the list of rounds: each in one group, and also a round of an attack that the page does not know", () => {
    const more = [...all, as("0", "other", "won", 2)];
    expect(groups(more).map(({ attack, rounds }) => [attack, rounds.map(({ id }) => id)])).toEqual([["off", ["4", "3", "2", "1"]], ["ten", ["5"]], ["other", ["0"]]]);
  });
});

describe("a round that broke off, or lost a part of its record", () => {
  const IMAGE = "a".repeat(40);
  const looks = (from: number) => Array.from({ length: END + 1 }, (_, second) => ({ kind: "second", at: 500_000 + second * 1000, second, taken: [], refused: second >= from ? 1 : 0, waiting: 0 }));
  const file = (name: string, steps: object[], over: object) => ({ round: name, healer: [], steps, verdict: { attack: "off", image: IMAGE, by: "owner", result: "unjudged", why: ["part_died"], down: 0, sent: 0, stored: 0, ...over } });
  const of = (...files: ReturnType<typeof file>[]) => choose(Object.fromEntries(files.map((one) => [`/x/${one.round}.json`, one])), {}, false);
  const broke = file("20270101-101010-abc123", [{ kind: "begin", at: 500_000 }, ...looks(20)], {});
  const unbegun = file("20270102-101010-abc123", [], {});

  it("counts in the table what its seconds show, though nobody judged it", () => {
    const [one] = of(broke);
    // Refused from second 20 to the last look, at second 110.
    expect([frame(one!.round, Infinity).down, tally([one!])[0]!.down]).toEqual([90, 90]);
    expect(tally(of(broke, unbegun))[0]!.down).toBe(90);
  });
  it("says that nothing was measured, and never 0 seconds, where no round began", () => {
    const [row] = tally(of(unbegun, file("20270103-101010-abc123", [{ kind: "unready", at: 1, what: ["empty"] }], { why: ["not_ready"], sent: 51 })));
    expect(row!.down).toBeNull();
    expect(LANGS.map((lang) => mostDown(row!, ARENA[lang]))).toEqual(["not measured", "sin medir", "non mesuré"]);
  });
  it("says on the stage what the table says, of a round that began and has no look written down", () => {
    const [one] = of(file("20270101-101010-abc123", [{ kind: "begin", at: 500_000 }], {}));
    for (const [lang, said] of [["en", "not measured"], ["es", "sin medir"], ["fr", "non mesuré"]] as const) {
      expect([view(one!.round, Infinity, ARENA[lang]).clock, view(one!.round, 0, ARENA[lang]).clock, mostDown(tally([one!])[0]!, ARENA[lang])], lang).toEqual([said, said, said]);
    }
  });
  it("says one thing on the stage and in the table of a round that nobody judged and that has no refusal written down", () => {
    const calm = (why: string) => of(file("20270101-101010-abc123", [{ kind: "begin", at: 500_000 }, ...looks(END + 1), { kind: "end", at: 611_000 }], { why: [why], sent: 51, stored: 51 }))[0]!;
    const said = (one: Recording) => LANGS.map((lang) => [view(one.round, Infinity, ARENA[lang]).clock, mostDown(tally([one])[0]!, ARENA[lang])]);
    // These looks stop or thin out, or the judge found the record broken: a refusal may be among what is missing.
    for (const why of ["steps_missing", "too_many", "part_died"]) {
      expect(said(calm(why)), why).toEqual([["not measured", "not measured"], ["sin medir", "sin medir"], ["non mesuré", "non mesuré"]]);
      for (const lang of LANGS) {
        const text = view(calm(why).round, Infinity, ARENA[lang]).verdict!.text.join(" ");
        expect(text, `${why} ${lang}`).not.toMatch(/(?<!\d)0[\s\u00A0](second|segundo|seconde)/);
        expect(text, `${why} ${lang}`).toContain("51");
      }
    }
    // These the judge says only after it found every look in its place: so 0 seconds is what was measured.
    for (const why of ["attack_failed", "healer_died"]) {
      expect(said(calm(why)), why).toEqual([["0 seconds", "0 seconds"], ["0 segundos", "0 segundos"], ["0 seconde", "0 seconde"]]);
      expect(view(calm(why).round, Infinity, ARENA.en).verdict!.text[0]).toContain("refused for 0 seconds");
    }
  });
  it("takes too slow for 0 seconds only if every look is in its place, by the judge's own measure", () => {
    // The judge says it of looks that lie too far apart, and also of a message that was still waiting at the end of looks that do not.
    const slow = (seconds: number[]) => of(file("20270101-101010-abc123", [{ kind: "begin", at: 500_000 }, ...looks(END + 1).filter(({ second }) => seconds.includes(second)), { kind: "end", at: 611_000 }], { why: ["too_slow"], sent: 51, stored: 50 }))[0]!;
    const all = Array.from({ length: END + 1 }, (_, second) => second);
    const said = (seconds: number[]) => view(slow(seconds).round, Infinity, ARENA.en).clock;
    // Six seconds apart is the most that the judge takes.
    expect([said(all), said(all.filter((s) => s <= 10 || s >= 16)), said(all.filter((s) => s <= END - 6))]).toEqual(["0 seconds", "0 seconds", "0 seconds"]);
    for (const holed of [all.filter((s) => s <= 10 || s >= 17), all.slice(1), all.filter((s) => s <= END - 7)]) expect(said(holed)).toBe("not measured");
  });
  it("is in its group as not judged, never as 0 seconds, as survived or as a count of lost messages", () => {
    const quiet = file("20270104-101010-abc123", [{ kind: "begin", at: 500_000 }, ...looks(END + 1).slice(0, 40)], { why: ["too_slow"], sent: 51 });
    const [alone] = groups(of(quiet, unbegun));
    expect(alone).toMatchObject({ played: 2, survived: 0, won: 0, unjudged: 2, down: null, unmeasured: 2, judged: 0, lost: null });
    const won = file("20270105-101010-abc123", [{ kind: "begin", at: 500_000 }, ...looks(20)], { result: "won", why: ["lost"], down: 91, sent: 51, stored: 48 });
    const survived = file("20270106-101010-abc123", [{ kind: "begin", at: 500_000 }, ...looks(END + 1)], { result: "survived", why: [], sent: 51, stored: 51 });
    const [row] = groups(of(broke, quiet, unbegun, won, survived));
    // The three messages of the won round, and none of the 51 that nobody counted in each of the others.
    expect(row).toMatchObject({ played: 5, survived: 1, won: 1, unjudged: 3, down: 91, unmeasured: 2, judged: 2, lost: 3 });
    // The table says it too, not only the closed group.
    expect(mostDown(tally(of(broke, quiet, unbegun, won, survived))[0]!, ARENA.en)).toBe("91 seconds (not measured in 2 rounds)");
    expect(groups(of(survived))[0]).toMatchObject({ down: 0, unmeasured: 0, lost: 0 });
  });
  it("is still a played one if only its beginning is not written down", () => {
    const [one] = of(file("20270101-101010-abc123", looks(20), { result: "won", why: ["forged_accepted"], down: 91, sent: 51, stored: 20 }));
    expect([one!.unplayed, one!.round.seconds.length, one!.round.seconds[0]!.at, frame(one!.round, Infinity).down]).toEqual([undefined, END + 1, 0, 91]);
    const [struck] = of(file("20270101-101010-abc123", [{ kind: "struck", at: 520_000, landed: true, refused: 19, accepted: 1 }], { result: "won", why: ["forged_accepted"], sent: 51 }));
    expect(struck!.unplayed).toBeUndefined();
  });
  it("does not say that a part died in the middle of a round that never began, nor that nothing was written down", () => {
    expect(ARENA.en.diedEarly).not.toContain("written down");
    for (const lang of LANGS) {
      expect(whyNot(of(unbegun)[0]!, ARENA[lang])).toBe(ARENA[lang].diedEarly);
      expect(whyNot(of(broke)[0]!, ARENA[lang])).toBe(ARENA[lang].why.part_died);
      expect(ARENA[lang].diedEarly).not.toBe(ARENA[lang].why.part_died);
      // The arena may have written that it was not ready, and then died: something of the round is written down.
      expect(whyNot(of(file("20270103-101010-abc123", [{ kind: "unready", at: 1, what: ["empty"] }], {}))[0]!, ARENA[lang])).toBe(ARENA[lang].diedEarly);
    }
  });
});

describe("the real rounds", () => {
  const folder = new URL("../../evidence/arena/", import.meta.url);
  const real = readdirSync(folder).filter((name) => name.endsWith(".json")).map((name) => ({ name, file: JSON.parse(readFileSync(new URL(name, folder), "utf8")) }));
  it("are drawn as the judge counted them, and hold nothing that is not public", () => {
    expect(real.length).toBeGreaterThanOrEqual(25);
    for (const { name, file } of real) {
      const round = (roundOf(file) ?? unplayed(file))!;
      // A round whose part died was never counted, so there is nothing to hold its picture against.
      if (file.verdict.sent > 0) expect(frame(round, Infinity).down, name).toBe(file.verdict.down);
      expect(round.attack, name).not.toBe("other");
      expect(Object.keys(file).toSorted(), name).toEqual(["healer", "round", "steps", "verdict"]);
      // No account, no address and no name of a person.
      expect(JSON.stringify(file), name).not.toMatch(/(?<!\d)\d{12}(?!\d)|https?:|arn:|@/);
    }
  });
});

describe("the words of the stage", () => {
  it("has a sentence for everything that can be written down, in every language", () => {
    for (const lang of LANGS) {
      const words = ARENA[lang];
      for (const attack of [...ATTACKS, "other"] as const) for (const key of ["name", "does", "done", "follows"] as const) expect(words.attacks[attack][key], `${lang} ${attack} ${key}`).toBeTruthy();
      for (const word of [...WORDS_OF_HEALER, "other"] as const) expect(words.healer[word](2), `${lang} ${word}`).toBeTruthy();
      for (const why of [...REASONS, "other"] as const) expect(words.why[why], `${lang} ${why}`).toBeTruthy();
    }
  });
  it("is the same in number in every language, and not copied", () => {
    const flat = (value: unknown, path = ""): [string, string][] => (typeof value === "string" ? [[path, value]] : typeof value === "function" ? [] : Object.entries(value as object).flatMap(([key, one]) => flat(one, `${path}.${key}`)));
    const [en, es, fr] = LANGS.map((lang) => new Map(flat(ARENA[lang])));
    expect([...es!.keys()]).toEqual([...en!.keys()]);
    expect([...fr!.keys()]).toEqual([...en!.keys()]);
    for (const [path, text] of en!) if (text.length > 12) expect(new Set([text, es!.get(path), fr!.get(path)]).size, path).toBe(3);
  });
});
