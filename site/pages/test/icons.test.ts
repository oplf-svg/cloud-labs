import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { NODE_RULES } from "../src/pictures/blueprint.ts";
import { ICONS, PACKAGES, iconPath, iconTerms, type IconName } from "../src/pictures/icons.ts";
import { blueprints } from "../src/pictures/pictures.ts";
import { LANGS } from "../src/text/types.ts";

const PUBLIC = new URL("../public/", import.meta.url);
const sha = (path: string) => createHash("sha256").update(readFileSync(new URL(path.slice(1), PUBLIC))).digest("hex");
const NAMES = Object.keys(ICONS) as IconName[];
/** Every file under public/icons, as the site serves it. */
const SERVED = readdirSync(new URL("icons/", PUBLIC), { recursive: true, withFileTypes: true })
  .filter((entry) => entry.isFile())
  .map((entry) => `/icons/${relative(fileURLToPath(new URL("icons/", PUBLIC)), `${entry.parentPath}${sep}${entry.name}`).split(sep).join("/")}`)
  .toSorted();
/** What the blueprints draw, in every language: with the icons, or with the glyphs only. */
const drawn = (official: boolean) => LANGS.flatMap((lang) => blueprints(lang, undefined, official).flatMap(({ cloud, plan }) => plan.shapes.map((shape) => ({ cloud, shape }))));

describe("the official icons of the blueprints", () => {
  it("are each the file of its package, unchanged, by its SHA-256", () => {
    for (const name of NAMES) expect(sha(iconPath(name)), name).toBe(ICONS[name].sha256);
  });

  it("are all there is in the icons folder: no file that no icon names", () => {
    expect(SERVED).toEqual(NAMES.map(iconPath).toSorted());
  });

  it("are each used by a rule of the blueprint, and drawn", () => {
    const ruled = NODE_RULES.flatMap((rule) => (rule.icon ? [rule.icon] : []));
    for (const name of NAMES) expect(ruled, name).toContain(name);
    const shown = new Set(drawn(true).flatMap(({ shape }) => (shape.icon ? [shape.icon] : [])));
    expect([...shown].toSorted()).toEqual(NAMES.map(iconPath).toSorted());
  });

  it("stand only for their own cloud's services", () => {
    const cloudOf = { aws: /^(?:site\/infra|bootstrap)\/aws$/, azure: /^(?:site\/infra|bootstrap)\/azure$/, gcp: /^bootstrap\/gcp$/ };
    for (const rule of NODE_RULES.filter((one) => one.icon)) {
      const { package: pkg } = ICONS[rule.icon!];
      expect(["site/infra/aws", "bootstrap/aws", "site/infra/azure", "bootstrap/azure", "bootstrap/gcp"].filter((stack) => rule.stack.test(stack)).every((stack) => cloudOf[pkg].test(stack)), rule.icon).toBe(true);
    }
    for (const { cloud, shape } of drawn(true)) if (shape.icon) expect(shape.icon.startsWith(`/icons/${cloud}/`), shape.icon).toBe(true);
  });

  it("each have their service's full name beside them, as Microsoft asks", () => {
    for (const rule of NODE_RULES) if (rule.icon) expect(rule.product, rule.icon).toBe(ICONS[rule.icon].service);
    // In the picture too, where the name may break over two lines, as every box's words do.
    for (const { shape } of drawn(true)) {
      if (!shape.icon) continue;
      const name = NAMES.find((one) => iconPath(one) === shape.icon)!;
      expect(shape.lines.map((line) => line.text).join(" "), shape.id).toContain(ICONS[name].service);
    }
  });

  it("hold no script and lead nowhere else", () => {
    for (const name of NAMES) {
      const text = readFileSync(new URL(iconPath(name).slice(1), PUBLIC), "utf8");
      expect(text, name).not.toMatch(/<script|<foreignObject|\bon[a-z]+\s*=|href\s*=\s*["'](?!#)|url\((?!#)|@import/i);
    }
  });

  it("can all be switched off, and then every node has its own glyph again", () => {
    const off = drawn(false);
    expect(off.filter(({ shape }) => shape.icon)).toEqual([]);
    for (const { shape } of off.filter(({ shape }) => shape.kind === "node")) expect(shape.glyph, shape.id).toBeTruthy();
    // The same picture otherwise: only the icons differ.
    expect(off.map(({ shape }) => ({ ...shape, icon: undefined }))).toEqual(drawn(true).map(({ shape }) => ({ ...shape, icon: undefined })));
  });

  it("are listed in third-party.txt with their package, its terms, and each file's SHA-256", () => {
    const text = iconTerms();
    expect(text.startsWith("Service icons of others that the blueprints show. They are not under this site's licence but under their owners' terms.\n")).toBe(true);
    for (const pkg of Object.values(PACKAGES)) {
      for (const part of [pkg.file, pkg.url, pkg.page, pkg.sha256, `${pkg.size} bytes`, pkg.note, ...pkg.terms.map((said) => `"${said}"`)]) expect(text, part).toContain(part);
    }
    for (const name of NAMES) expect(text, name).toContain(`  ${iconPath(name).slice(1)}\n    from ${ICONS[name].from}\n    SHA-256 ${ICONS[name].sha256}`);
  });

  it("go into the third-party.txt that the build writes", () => {
    const script = readFileSync(new URL("../../scripts/collect-builds.mjs", import.meta.url), "utf8");
    expect(script).toContain("${iconTerms()}");
  });
});
