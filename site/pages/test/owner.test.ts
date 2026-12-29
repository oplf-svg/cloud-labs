import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { OWNER } from "../src/text/owner.ts";
import { WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

const SITE = fileURLToPath(new URL("../../", import.meta.url));
const read = (path: string) => readFileSync(SITE + path, "utf8");

/** Every file that people write, without what is built or installed. */
function* files(folder = ""): Generator<string> {
  for (const entry of readdirSync(SITE + folder, { withFileTypes: true })) {
    const path = folder + entry.name;
    // A folder is never read as a file, also one that is left out (such as .astro, which astro check leaves).
    if (entry.isDirectory()) {
      if (!["node_modules", "dist", "dist-trial", "out", "build", "builds", "test-results", ".angular", ".astro", ".terraform", "__pycache__"].includes(entry.name)) yield* files(`${path}/`);
    } else if (/\.(ts|tsx|mjs|js|astro|css|json|md|html|py|tf|hcl|txt|svg)$/.test(entry.name) && entry.name !== "package-lock.json") yield path;
  }
}

describe("whose portfolio it is", () => {
  it("is filled in, and not a placeholder", () => {
    expect(OWNER.name).toMatch(/^\p{Lu}[\p{L}\p{M}'’.-]*(?: [\p{L}\p{M}'’.-]+)+$/u);
    expect(OWNER.name).not.toMatch(/owner|name|todo/i);
  });

  it("is typed in one place only", () => {
    const found = [...files()].filter((path) => read(path).includes(OWNER.name));
    expect(found).toEqual(["pages/src/text/owner.ts"]);
  });

  it("stands in the one layout that every page uses", () => {
    const layout = read("pages/src/layouts/Page.astro");
    expect(layout).toContain('<meta name="author" content={OWNER.name} />');
    expect(layout).toContain("<title>{`${title ?? words.title} · ${OWNER.name}`}</title>");
    const header = /<header [^>]*>([\s\S]*?)<\/header>/.exec(layout)?.[1] ?? "";
    // Right after the way home and with nothing around it, so on every page and not only at times.
    expect(header).toMatch(/<\/a>\s*<p>\{words\.by\} <a rel="author" href=\{to\(lang, "\/who\/"\)\}[^>]*>\{OWNER\.name\}<\/a><\/p>\s*<\/div>\s*<nav /);
    const footer = /<footer [^>]*>([\s\S]*?)<\/footer>/.exec(layout)?.[1] ?? "";
    expect(footer).toMatch(/^\s*<a href=\{to\(lang, "\/who\/"\)\}>\{words\.footer\.part\(OWNER\.name\)\}<\/a>\s*<span>/);
    const pages = [...files("pages/src/pages/")];
    expect(pages.length).toBeGreaterThan(5);
    // The one address that is no page is the file for machines.
    expect(pages.filter((path) => !path.endsWith(".astro"))).toEqual(["pages/src/pages/status.json.ts"]);
    for (const page of pages.filter((path) => path.endsWith(".astro"))) expect(read(page), page).toMatch(/import Page from "(?:\.\.\/)+layouts\/Page\.astro";[\s\S]*\n<Page lang=/);
  });

  it("says in every language who, what is the owner's, what is Claude's and how to reach the owner", () => {
    const page = read("pages/src/pages/[...lang]/who.astro");
    for (const part of ["<h1>{who.title}</h1>", '<p class="lead">{who.first(OWNER.name)}</p>', '<p class="after">{who.portfolio}</p>', '<p class="after">{who.line}</p>', "who.mine.title", "who.mine.list", "who.claude.title", "who.claude.list", "<a href={OWNER.repositories}>{who.code.repositories}</a>", "<a href={OWNER.licence}>{who.code.licence}</a>", "who.reach", "OWNER.reach"]) expect(page, part).toContain(part);
    for (const lang of LANGS) {
      const { who, by, how, footer } = WORDS[lang];
      for (const say of [who.first, who.lead, footer.part]) expect(say("Somebody Else"), lang).toContain("Somebody Else");
      expect(WORDS[lang].hero.who("Somebody Else", "X"), lang).toContain("Somebody Else");
      // The line on who does what speaks as the owner, so it names nobody: the page around it does.
      expect(who.line, lang).not.toContain(OWNER.name);
      expect([who.mine.list.length, who.claude.list.length, by.trim().length > 0], lang).toEqual([WORDS.en.who.mine.list.length, WORDS.en.who.claude.list.length, true]);
      expect(who.claude.list.join(" "), lang).toMatch(/Claude.*Anthropic.*oplf-svg-agent/);
      // It stays on the site that Claude writes the code.
      expect(how.ai.text[0], lang).toMatch(/^(?:[^.]* )?Claude (?:writes the code so far|escribe el código|a écrit le code)\. /);
      expect(how.rules.list.join(" "), lang).not.toMatch(/private names|nombres privados|noms privés/);
    }
    for (const [a, b] of [["en", "es"], ["en", "fr"], ["es", "fr"]] as const) {
      for (const [one, other] of [[WORDS[a].who.title, WORDS[b].who.title], [WORDS[a].who.reach, WORDS[b].who.reach], [WORDS[a].who.lead("X"), WORDS[b].who.lead("X")], [WORDS[a].who.portfolio, WORDS[b].who.portfolio]]) expect(one).not.toBe(other);
    }
  });

  it("says nothing about what the agent cannot do", () => {
    // It may merge what a person has approved, and what it may not is a claim of its own, which is not proven yet. Here only
    // what everybody can see is said.
    const refused = { en: /\b(?:cannot|can't|can not|may not|never|unable to)\b[^.]*\b(?:approv|merg)/i, es: /\b(?:no puede|no pueden|nunca)\b[^.]*(?:aprob|aprueb|fusion)/i, fr: /\bne (?:peut|peuvent|pas|jamais)\b[^.]*(?:approuv|fusionn)/i };
    for (const lang of LANGS) {
      const { who, how, by, footer } = WORDS[lang];
      const said = [by, footer.part("X"), who.first("X"), who.portfolio, who.lead("X"), who.line, WORDS[lang].hero.who("X", "Y"), ...who.mine.list, ...who.claude.list, ...how.ai.text];
      for (const text of said) expect(text, lang).not.toMatch(refused[lang]);
    }
    // These have to be refused, otherwise the line above finds nothing.
    expect("It can propose a change, but it cannot approve or merge one.").toMatch(refused.en);
    expect("Puede proponer un cambio, pero no puede aprobar su propio trabajo ni fusionarlo.").toMatch(refused.es);
    expect("Il peut proposer, mais ne peut ni l'approuver ni la fusionner.").toMatch(refused.fr);
  });

  it("stands in NOTICE and README in the same form", () => {
    const notice = read("../NOTICE").split("\n");
    expect(notice[0]).toBe("cloud-labs");
    expect(notice.filter((line) => /copyright/i.test(line))).toEqual([expect.stringMatching(new RegExp(`^Copyright 20\\d\\d ${OWNER.name}$`))]);
    const readme = read("../README.md").split("\n");
    expect(readme[2]).toBe(`Part of the public portfolio of ${OWNER.name}.`);
    expect(WORDS.en.footer.part(OWNER.name)).toBe(readme[2]);
    // A paragraph of Markdown may be wrapped over several lines.
    expect(readme.join("\n").split(/\n{2,}/).map((paragraph) => paragraph.replace(/\n/g, " "))).toContain(WORDS.en.who.line);
  });

  it("says in the README that the service icons are not under the repo's licence, where they are", () => {
    const paragraphs = read("../README.md").split(/\n{2,}/).map((paragraph) => paragraph.replace(/\n/g, " ").trim());
    expect(paragraphs).toContain("The service icons in the blueprints are Amazon Web Services', Microsoft's and Google's, unchanged in `site/pages/public/icons/`, and stay under their owners' terms, also listed in `/builds/third-party.txt`.");
    expect(readdirSync(SITE + "pages/public/icons").toSorted()).toEqual(["aws", "azure", "gcp"]);
  });

  it("names a licence only if the repo has it", () => {
    for (const lang of LANGS) expect(WORDS[lang].who.code.licence, lang).toMatch(/Apache(?: License)? 2\.0\.$/);
    const licence = read(`../${OWNER.licence.split("/blob/main/")[1]}`);
    expect(licence).toMatch(/^\s*Apache License\s+Version 2\.0, January 2004\s/);
    expect(licence).toContain("END OF TERMS AND CONDITIONS");
  });

  it("gives only public links", () => {
    expect(OWNER.reach.length).toBeGreaterThan(0);
    for (const href of [OWNER.repositories, OWNER.licence]) expect(href).toMatch(/^https:\/\/github\.com\/oplf-svg[?/]/);
    for (const { href, text } of OWNER.reach) {
      expect(href).toMatch(/^https:\/\/[a-z0-9.-]+\//);
      expect(text).not.toMatch(/@|[A-Z]+_[A-Z]+/);
      expect(text.replace(/\D/g, "").length, "a number that could be called").toBeLessThan(6);
      expect(text.trim()).not.toBe("");
    }
  });
});
