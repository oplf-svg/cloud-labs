import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { EVIDENCE_AS_OF } from "../src/text/asof.ts";
import { STALE_DAYS, isStale } from "../src/text/stale.ts";
import { WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

const read = (path: string) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const newest = (file: string) => (JSON.parse(read(`packages/core/data/${file}`)).runs as { date: string }[]).map(({ date }) => date).toSorted().at(-1) ?? null;

it("/proof/ 4: dates each kind of evidence by the run on file that began after all the others of its file", () => {
  expect(EVIDENCE_AS_OF).toEqual([
    { kind: "signIn", date: newest("runs.json") },
    { kind: "deploy", date: newest("deploys.json") },
    { kind: "receiver", date: newest("receiver-runs.json") },
  ]);
  // Two files have runs, so two dates are compared; the receivers' has none until their deploys ask.
  expect(EVIDENCE_AS_OF.filter(({ date }) => date !== null).length).toBeGreaterThanOrEqual(2);
});

it("calls a date old only after seven whole days, and one it cannot read old at once", () => {
  const at = Date.parse("2026-12-05T10:00:00Z");
  const day = 24 * 60 * 60 * 1000;
  expect(STALE_DAYS).toBe(7);
  expect(isStale("2026-12-05T10:00:00Z", at)).toBe(false);
  expect(isStale("2026-11-28T10:00:00Z", at)).toBe(false);
  expect(isStale("2026-11-28T09:59:59Z", at)).toBe(true);
  expect(isStale("2026-12-05T10:00:00Z", at + 8 * day)).toBe(true);
  expect(isStale("2026-12-05T10:00:00Z", at + 2 * day, 1)).toBe(true);
  expect(isStale("not a date", at)).toBe(true);
});

it("says on the page each date and the limit, and hands the words of the warning only to the script", () => {
  const page = read("pages/src/pages/[...lang]/proof.astro");
  for (const part of ["{date ? <time datetime={date} data-as-of>{day(lang, date)}</time> : proof.asOf.none}", '<script type="application/json" id="stale-words" set:html={staleWords} is:inline />', "JSON.stringify({ old: proof.asOf.old(STALE_DAYS), stale: proof.asOf.stale })", "{proof.asOf.limit}", 'import "../../scripts/stale.ts";']) expect(page, part).toContain(part);
  // The script imports the rule and no data, so the browser gets no copy of the runs.
  const script = read("pages/src/scripts/stale.ts");
  expect(script.match(/^import .*$/gm)).toEqual(['import { isStale } from "../text/stale.ts";']);
  expect(read("pages/src/text/stale.ts")).not.toMatch(/^import /m);
  for (const lang of LANGS) {
    const { asOf } = WORDS[lang].proof;
    expect(asOf.old(STALE_DAYS), lang).toContain("7");
    // The owner's words: what may be out of date, and that nothing re-checks it before the next import.
    expect(asOf.stale, lang).toMatch({ en: /may be out of date; nothing re-checks them until the next import/, es: /pueden estar desactualizadas; nada las vuelve a comprobar hasta la próxima importación/, fr: /peut-être dépassées.*rien ne les contrôle à nouveau avant la prochaine importation/ }[lang]);
    // Asked of GitHub's clock once a week, which may not start it; each import a pull request the owner approves; a skipped week shows the warning.
    expect(asOf.limit, lang).toMatch({ en: /re-import the evidence once a week, but may start it late or not at all\. Each import is a pull request that the owner approves.*skipped.*shows the warning/, es: /reimporte las pruebas una vez por semana, pero puede empezar tarde o no empezar\. Cada importación es una pull request que aprueba el dueño.*se salta.*muestra el aviso/, fr: /réimporter les preuves une fois par semaine, mais peut démarrer en retard ou pas du tout\. Chaque importation est une pull request que le propriétaire approuve.*sautée.*apparaître l.avertissement/ }[lang]);
    expect(asOf.limit, lang).not.toMatch(/later change|cambio posterior|changement ultérieur/);
  }
});
