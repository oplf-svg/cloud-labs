// The site is built and deployed when a file that it is drawn from changes, also one outside site/: the pictures on /how/, the
// night's line on /proof/ and the clock's times on /live/ read workflow files, stacks and checks. A page that reads a file
// which does not start the site would stay as it was until the next change under site/, and only the morning's look would
// notice. So every file that the pages import from outside site/ has to be on both lists of paths in site.yml.
import { readdirSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const ROOT = new URL("../../../", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, ROOT), "utf8");

/** The paths of one event of site.yml's `on:`, as GitHub reads them. Any other form stops the test. */
export function paths(workflow: string, event: "pull_request" | "push"): string[] {
  const lines = workflow.split("\n");
  const at = lines.indexOf(`  ${event}:`);
  if (at < 0) throw new Error(`no ${event}`);
  const end = lines.findIndex((line, i) => i > at && /^ {2}\S/.test(line) && !/^ {2}#/.test(line));
  const own = lines.slice(at + 1, end < 0 ? undefined : end).filter((line) => !line.trim().startsWith("#"));
  const start = own.indexOf("    paths:");
  if (start < 0 || own.some((line) => /^ {4}paths-ignore:/.test(line))) throw new Error(`${event}: no paths, or paths-ignore`);
  const list: string[] = [];
  for (const line of own.slice(start + 1)) {
    const item = /^ {6}- (?:"([^"]+)"|([^\s"#]+))\s*$/.exec(line);
    if (!item) break;
    list.push(item[1] ?? item[2]!);
  }
  if (list.some((one) => one.startsWith("!"))) throw new Error(`${event}: a path that is left out`);
  return list;
}

/** Whether a file, or a pattern of files, is covered by one of GitHub's patterns: ** any depth, * within one folder. */
export function covered(path: string, patterns: string[]): boolean {
  const regex = (pattern: string) => new RegExp(`^${pattern.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*\*\/?|\*/g, (star) => (star === "*" ? "[^/]*" : ".*"))}$`);
  // A pattern that the pages read is covered only by the same pattern, or by one that covers every path it could stand for.
  if (path.includes("*")) return patterns.some((one) => one === path || (one.endsWith("/**") && path.startsWith(one.slice(0, -2))) || one === "**");
  return patterns.some((one) => regex(one).test(path));
}

/** Every file or pattern that a source file of the pages imports from outside site/, as a path from the repo's root. */
export function inputs(): string[] {
  const found = new Set<string>();
  const walk = (folder: string) => {
    for (const entry of readdirSync(new URL(folder, ROOT), { withFileTypes: true })) {
      const path = `${folder}${entry.name}`;
      if (entry.isDirectory()) {
        if (!["node_modules", "dist", "dist-trial", ".astro"].includes(entry.name)) walk(`${path}/`);
      } else if (/\.(?:ts|tsx|mts|mjs|js|astro)$/.test(entry.name)) {
        const text = read(path);
        const here = path.split("/").slice(0, -1);
        const specifiers = [
          ...[...text.matchAll(/\b(?:from|import)\s*\(?\s*["']([^"']+)["']/g)].map((hit) => hit[1]!),
          // import.meta.glob takes one pattern or a list of them.
          ...[...text.matchAll(/import\.meta\.glob\(\s*(\[[^\]]*\]|["'][^"']+["'])/g)].flatMap((hit) => [...hit[1]!.matchAll(/["']([^"']+)["']/g)].map((one) => one[1]!)),
        ];
        for (const specifier of specifiers.filter((one) => one.startsWith("."))) {
          const parts = [...here];
          for (const part of specifier.replace(/\?.*$/, "").split("/")) {
            if (part === "..") parts.pop();
            else if (part !== ".") parts.push(part);
          }
          const resolved = parts.join("/");
          if (!resolved.startsWith("site/")) found.add(resolved);
        }
      }
    }
  };
  walk("site/pages/src/");
  walk("site/packages/");
  return [...found].toSorted();
}

describe("what starts the site", () => {
  const workflow = read(".github/workflows/site.yml");

  it("finds what the pages read outside site/, the pictures' files among them", () => {
    const all = inputs();
    for (const one of [".github/workflows/site.yml", ".github/workflows/nightly-destroy.yml", "stacks.json", "bootstrap/scripts/github_checks.py", "bootstrap/cost.json", "**/*.tf", "**/*.tf.json"]) expect(all, one).toContain(one);
    // A glob's patterns that leave something out are not inputs.
    expect(all.filter((one) => one.startsWith("!"))).toEqual([]);
  });

  it("starts the site, on a pull request and on main, when any of them changes", () => {
    const lists = { pull_request: paths(workflow, "pull_request"), push: paths(workflow, "push") };
    expect(lists.pull_request).toEqual(lists.push);
    expect(lists.push).toContain("site/**");
    const missing = inputs().filter((one) => !covered(one, lists.push));
    expect(missing, "add these to both lists of paths in .github/workflows/site.yml").toEqual([]);
  });

  it("reads GitHub's patterns as GitHub does", () => {
    expect(covered("stacks.json", ["site/**"])).toBe(false);
    expect(covered("stacks.json", ["stacks.json"])).toBe(true);
    expect(covered(".github/workflows/site.yml", [".github/workflows/**"])).toBe(true);
    expect(covered(".github/workflows/site.yml", [".github/workflows/*.yaml"])).toBe(false);
    expect(covered("bootstrap/aws/state.tf", ["**/*.tf"])).toBe(true);
    expect(covered("**/*.tf", ["bootstrap/**"])).toBe(false);
    expect(covered("**/*.tf", ["**/*.tf"])).toBe(true);
    expect(covered("bootstrap/x/*.tf", ["bootstrap/**"])).toBe(true);
    const sample = 'on:\n  pull_request:\n    paths:\n      - site/**\n      # a note\n      - "**/*.tf"\n  push:\n    paths-ignore:\n      - x\n';
    expect(paths(sample, "pull_request")).toEqual(["site/**", "**/*.tf"]);
    expect(() => paths(sample, "push")).toThrow(/paths-ignore/);
  });
});
