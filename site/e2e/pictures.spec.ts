import { readdirSync } from "node:fs";
import { expect, test } from "@playwright/test";

// Every workflow of the repo is read, so A5 lists each of them, then stacks.json and the .tf files.
const WORKFLOW_FILES = readdirSync(new URL("../../.github/workflows/", import.meta.url)).filter((name) => name.endsWith(".yml")).length;

const PREFIXES = { en: "", es: "/es", fr: "/fr" };

for (const [lang, prefix] of Object.entries(PREFIXES)) {
  for (const scheme of ["light", "dark"] as const) {
    test(`${prefix}/how/: the pictures fit 320 pixels, every word inside its box, in ${scheme}`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.setViewportSize({ width: 320, height: 800 });
      await page.goto(`${prefix}/how/`);
      await page.evaluate(() => document.fonts.ready);
      // Nothing wider than the screen.
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
      for (const id of ["run-picture", "alone-picture"]) {
        const svg = page.locator(`svg#${id}`);
        await expect(svg).toHaveAttribute("role", "img");
        // Named and described by its heading and lead, which a person sees too: nothing in it is hidden.
        for (const attribute of ["aria-labelledby", "aria-describedby"]) await expect(page.locator(`#${await svg.getAttribute(attribute)}`)).toBeVisible();
        expect(await svg.locator("title, desc").count()).toBe(0);
        // No text smaller than the page allows anywhere, as drawn on this narrowest screen.
        const smallest = await svg.evaluate((root) => Math.min(...[...root.querySelectorAll("text")].map((text) => (text as SVGTextElement).getBoundingClientRect().height)));
        expect(smallest, id).toBeGreaterThanOrEqual(12);
        expect(await svg.locator("script, foreignObject, a, image").count()).toBe(0);
        // Each text stands inside the shape that it belongs to, as the font of the page draws it.
        const outside = await svg.evaluate((root) => {
          const wrong: string[] = [];
          for (const text of root.querySelectorAll("text")) {
            const shape = text.parentElement!.querySelector(":scope > rect");
            if (!shape) continue;
            const a = (text as SVGTextElement).getBBox();
            const b = (shape as SVGRectElement).getBBox();
            if (a.x < b.x + 2 || a.x + a.width > b.x + b.width - 2 || a.y < b.y || a.y + a.height > b.y + b.height) wrong.push(`${text.textContent} (${Math.round(a.x + a.width)} > ${Math.round(b.x + b.width)})`);
          }
          return wrong;
        });
        expect(outside, id).toEqual([]);
        // The colours are the page's own, for light and for dark.
        const ink = await page.evaluate(() => getComputedStyle(document.body).color);
        expect(await svg.locator("text.title").first().evaluate((text) => getComputedStyle(text).fill)).toBe(ink);
      }
    });
  }

  test(`${prefix}/how/: the picture of the run and its table name the same jobs, and the bands those of the table`, async ({ page }) => {
    await page.goto(`${prefix}/how/`);
    const run = page.locator("section:has(> .body > h2#run)");
    const boxes = await run.locator("svg g.job").evaluateAll((all) => all.map((one) => one.getAttribute("data-job")).toSorted());
    const rows = await run.locator("table tbody th code").allTextContents();
    expect(boxes).toEqual(rows.toSorted());
    // The night's five jobs and site.yml's thirteen, supersede among them: it needs no job, so it has no line.
    expect(boxes).toHaveLength(18);
    const top = async (id: string) => (await run.locator(`svg g.job[data-job="${id}"] rect`).first().boundingBox())!;
    const [supersede, build] = [await top("supersede"), await top("build")];
    expect(supersede.y).toBe(build.y);
    expect(supersede.x + supersede.width).toBeLessThan(build.x);
    // Two more lines than the jobs that wait for one other: release-gcp for deploy-gcp, seen for release-gcp, and each gate newer-* for the deploy before it.
    await expect(run.locator("svg path.line:not(.dashed)")).toHaveCount(18);
    await expect(run.locator("svg path.line.dashed")).toHaveCount(4);
    await expect(run.locator("svg g.job.strong")).toHaveCount(0);
    // A name too long for its box at 288 is broken after its last hyphen, and every line of it is inside the box.
    const azure = run.locator('svg g.job[data-job="look-azure"]');
    await expect(azure.locator("text.name")).toHaveText(["look-", "azure"]);
    for (const one of await run.locator("svg g.job").all()) {
      const rect = (await one.locator("rect").boundingBox())!;
      for (const text of await one.locator("text").all()) {
        const word = (await text.boundingBox())!;
        expect(word.x >= rect.x && word.x + word.width <= rect.x + rect.width && word.y >= rect.y && word.y + word.height <= rect.y + rect.height).toBe(true);
      }
    }
    const alone = page.locator("section:has(> .body > h2#alone)");
    const bands = await alone.locator("svg g.band > text.title").allTextContents();
    expect(bands).toEqual(await alone.locator("table tbody th").allTextContents());
    // Nothing joins two bands: the picture has no line at all.
    await expect(alone.locator("svg path, svg line, svg polyline")).toHaveCount(0);
    await expect(alone.locator("ul.files li")).toHaveCount(WORKFLOW_FILES + 2);
    await expect(run.locator("ul.files li")).toHaveCount(5);
  });
}

for (const [lang, prefix] of Object.entries(PREFIXES)) {
  for (const scheme of ["light", "dark"] as const) {
    test(`${prefix}/how/: each cloud's map fits 320 pixels, every word inside its box, in ${scheme}`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.setViewportSize({ width: 320, height: 800 });
      await page.goto(`${prefix}/how/`);
      await page.evaluate(() => document.fonts.ready);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
      // The detailed maps stand in closed details: open them, as a person would.
      for (const summary of await page.locator("details:has(svg.map) > summary").all()) await summary.click();
      const maps = page.locator("svg.map");
      await expect(maps).toHaveCount(3);
      for (const svg of await maps.all()) {
        for (const attribute of ["aria-labelledby", "aria-describedby"]) await expect(page.locator(`#${await svg.getAttribute(attribute)}`)).toBeVisible();
        const wrong = await svg.evaluate((root) => {
          const rects = [...root.querySelectorAll("rect")].map((one) => (one as SVGRectElement).getBBox());
          const out: string[] = [];
          for (const text of root.querySelectorAll("text")) {
            const a = (text as SVGTextElement).getBBox();
            const inside = rects.filter((b) => a.x > b.x && a.x < b.x + b.width && a.y + a.height / 2 > b.y && a.y + a.height / 2 < b.y + b.height).sort((p, q) => p.width * p.height - q.width * q.height)[0];
            if (!inside || a.x + a.width > inside.x + inside.width - 2) out.push(`${text.textContent} (${Math.round(a.x + a.width)} > ${inside ? Math.round(inside.x + inside.width) : "none"})`);
          }
          const smallest = Math.min(...[...root.querySelectorAll("text")].map((text) => text.getBoundingClientRect().height));
          if (smallest < 12) out.push(`a text of ${smallest} pixels`);
          return out;
        });
        expect(wrong, await svg.getAttribute("id")).toEqual([]);
        expect(await svg.locator("script, foreignObject, a, image").count()).toBe(0);
      }
    });
  }

  test(`${prefix}/how/: each map and its table name the same resources`, async ({ page }) => {
    await page.goto(`${prefix}/how/`);
    for (const cloud of ["aws", "azure", "gcp"]) {
      const svg = page.locator(`#map-${cloud}-picture`);
      const drawn = await svg.locator("rect[data-resource]").evaluateAll((all) => all.flatMap((one) => [one.getAttribute("data-resource")!, ...(one.getAttribute("data-parts") ?? "").split(" ").filter(Boolean)]).toSorted());
      const table = page.locator(`details:has(#map-${cloud})`);
      const rows = await table.locator("tbody tr").evaluateAll((all) => all.map((row) => `${row.children[1]!.textContent}/${row.children[0]!.textContent}`).toSorted());
      expect(drawn, cloud).toEqual(rows);
      expect(drawn.length, cloud).toBeGreaterThan(0);
    }
  });
}

for (const [lang, prefix] of Object.entries(PREFIXES)) {
  for (const scheme of ["light", "dark"] as const) {
    test(`${prefix}/how/: A1 and each cloud's blueprint fit 320 pixels, every word inside its box, in ${scheme}`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.setViewportSize({ width: 320, height: 800 });
      await page.goto(`${prefix}/how/`);
      await page.evaluate(() => document.fonts.ready);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
      // A1, how GitHub reaches each cloud without a key, and the blueprint of each of the three clouds.
      // On this screen A1 is the stack: the picture outwards is not shown, nor read out.
      const plans = page.locator("svg.blueprint:visible");
      await expect(plans).toHaveCount(4);
      await expect(page.locator("#keys-outwards")).toBeHidden();
      await expect(page.locator("#keys svg.blueprint:visible, #keys ~ * svg.blueprint:visible").first()).toHaveAttribute("id", "keys-picture");
      for (const svg of await plans.all()) {
        for (const attribute of ["aria-labelledby", "aria-describedby"]) await expect(page.locator(`#${await svg.getAttribute(attribute)}`)).toBeVisible();
        const wrong = await svg.evaluate((root) => {
          const out: string[] = [];
          for (const text of root.querySelectorAll("g.box text, g.area text")) {
            const shape = text.parentElement!.querySelector(":scope > rect") as SVGRectElement;
            const a = (text as SVGTextElement).getBBox();
            const b = shape.getBBox();
            if (a.x < b.x || a.x + a.width > b.x + b.width - 2 || a.y < b.y || a.y + a.height > b.y + b.height) out.push(`${text.textContent} (${Math.round(a.x + a.width)} > ${Math.round(b.x + b.width)})`);
          }
          const smallest = Math.min(...[...root.querySelectorAll("text")].map((text) => text.getBoundingClientRect().height));
          if (smallest < 12) out.push(`a text of ${smallest} pixels`);
          return out;
        });
        expect(wrong, await svg.getAttribute("id")).toEqual([]);
        expect(await svg.locator("script, foreignObject, a").count()).toBe(0);
        // The only images are the owners' service icons, from this site's own /icons/, each there as an SVG.
        for (const image of await svg.locator("image").all()) {
          const href = (await image.getAttribute("href"))!;
          expect(href).toMatch(/^\/icons\/(?:aws|azure|gcp)\/[A-Za-z0-9_.-]+\.svg$/);
          const answer = await page.request.get(href);
          expect(answer.status(), href).toBe(200);
          expect(answer.headers()["content-type"], href).toContain("image/svg+xml");
        }
        // One marker for each link, and one step below for each.
        const links = await svg.locator("path.line").count();
        await expect(svg.locator("g.step")).toHaveCount(links);
        await expect(page.locator(`:is(section.blueprint, div.keyless):has(#${await svg.getAttribute("id")}) ol.steps > li`)).toHaveCount(links);
      }
    });
  }

  // A1 outwards where the page has room for it at its full size, else the stack: one of the two, never a text under 12 pixels.
  for (const [width, shown] of [[375, "keys-picture"], [860, "keys-picture"], [900, "keys-outwards"], [1280, "keys-outwards"]] as const) {
    for (const scheme of ["light", "dark"] as const) {
      test(`${prefix}/how/: A1 at ${width} pixels is ${shown}, every word inside its box, in ${scheme}`, async ({ page }) => {
        await page.emulateMedia({ colorScheme: scheme });
        await page.setViewportSize({ width, height: 900 });
        await page.goto(`${prefix}/how/`);
        await page.evaluate(() => document.fonts.ready);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
        const other = shown === "keys-picture" ? "keys-outwards" : "keys-picture";
        await expect(page.locator(`#${shown}`)).toBeVisible();
        await expect(page.locator(`#${other}`)).toBeHidden();
        const svg = page.locator(`#${shown}`);
        const wrong = await svg.evaluate((root) => {
          const out: string[] = [];
          for (const text of root.querySelectorAll("g.box text, g.area text")) {
            const shape = text.parentElement!.querySelector(":scope > rect") as SVGRectElement;
            const a = (text as SVGTextElement).getBBox();
            const b = shape.getBBox();
            if (a.x < b.x || a.x + a.width > b.x + b.width - 2 || a.y < b.y || a.y + a.height > b.y + b.height) out.push(`${text.textContent} (${Math.round(a.x + a.width)} > ${Math.round(b.x + b.width)})`);
          }
          const smallest = Math.min(...[...root.querySelectorAll("text")].map((text) => text.getBoundingClientRect().height));
          if (smallest < 12) out.push(`a text of ${smallest} pixels`);
          return out;
        });
        expect(wrong).toEqual([]);
        const ink = await page.evaluate(() => getComputedStyle(document.body).color);
        // Colours A: a cloud's title, line and number in its own colour, every other title in the page's ink.
        const accent = await page.evaluate(() => Object.fromEntries(["aws", "azure", "gcp"].map((cloud) => {
          const probe = document.createElement("span");
          probe.style.color = `var(--${cloud})`;
          document.body.append(probe);
          const value = getComputedStyle(probe).color;
          probe.remove();
          return [cloud, value];
        })));
        const titles = await svg.locator("text.title").evaluateAll((all) => all.map((one) => [one.closest("[data-cloud]")?.getAttribute("data-cloud") ?? "", getComputedStyle(one).fill]));
        for (const [cloud, fill] of titles) expect(fill, cloud).toBe(cloud ? accent[cloud] : ink);
        expect(titles.filter(([cloud]) => cloud).map(([cloud]) => cloud).toSorted()).toEqual(["aws", "azure", "gcp"]);
        expect(await svg.locator("path.line").evaluateAll((all) => all.map((one) => getComputedStyle(one).stroke))).toEqual([accent["aws"], accent["azure"], accent["gcp"]]);
        expect(await svg.locator("g.step circle").evaluateAll((all) => all.map((one) => getComputedStyle(one).fill))).toEqual([accent["aws"], accent["azure"], accent["gcp"]]);
        // Three numbered links, each from GitHub, and the three steps under the picture.
        await expect(svg.locator("path.line.dashed")).toHaveCount(3);
        expect(await svg.locator("path.line").evaluateAll((all) => all.map((one) => one.getAttribute("data-from")))).toEqual(["github", "github", "github"]);
        await expect(page.locator("div.keyless ol.steps > li")).toHaveCount(3);
        if (shown === "keys-outwards") {
          // As a person sees it: GitHub between AWS and Azure, Google Cloud below.
          const box = async (id: string) => (await svg.locator(`g.box[data-node="${id}"] rect`).boundingBox())!;
          const [aws, azure, gcp, env] = [await box("identity-aws"), await box("identity-azure"), await box("identity-gcp"), await box("env-plan")];
          expect(aws.x + aws.width).toBeLessThan(env.x);
          expect(env.x).toBeLessThan(azure.x);
          expect(gcp.y).toBeGreaterThan(env.y + env.height);
        }
      });
    }
  }

  test(`${prefix}/how/: each cloud's map on a row of its own, drawn wide beyond the text on a wide screen, with no line between them`, async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto(`${prefix}/how/`);
    await page.evaluate(() => document.fonts.ready);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1280);
    const text = (await page.locator("#map-lead").boundingBox())!;
    let above = 0;
    for (const cloud of ["aws", "azure", "gcp"]) {
      const svg = page.locator(`#blueprint-${cloud}-wide`);
      await expect(svg).toBeVisible();
      await expect(page.locator(`#blueprint-${cloud}-picture`)).toBeHidden();
      const box = (await svg.boundingBox())!;
      // Wider than the column of text, one under the other.
      expect(box.width, cloud).toBeGreaterThan(text.width + 100);
      expect(box.width, cloud).toBeGreaterThanOrEqual(1100);
      expect(box.y, cloud).toBeGreaterThan(above);
      above = box.y + box.height;
      const smallest = await svg.evaluate((root) => Math.min(...[...root.querySelectorAll("text")].map((one) => one.getBoundingClientRect().height)));
      expect(smallest, cloud).toBeGreaterThanOrEqual(12);
      // Each picture's links start and end in that picture: no link has an end in another cloud's.
      const ends = await svg.locator("path.line").evaluateAll((all) => all.flatMap((one) => [one.getAttribute("data-from"), one.getAttribute("data-to")]));
      const known = await svg.locator("g.box").evaluateAll((all) => all.map((one) => one.getAttribute("data-node")));
      for (const end of ends) expect(known, `${cloud} ${end}`).toContain(end);
      // Every word inside its box, as the page's font draws it.
      const wrong = await svg.evaluate((root) => {
        const out: string[] = [];
        for (const one of root.querySelectorAll("g.box text, g.area text")) {
          const a = (one as SVGTextElement).getBBox();
          const b = (one.parentElement!.querySelector(":scope > rect") as SVGRectElement).getBBox();
          if (a.x < b.x || a.x + a.width > b.x + b.width - 2 || a.y < b.y || a.y + a.height > b.y + b.height) out.push(`${one.textContent}`);
        }
        return out;
      });
      expect(wrong, cloud).toEqual([]);
      // The steps under it in two columns, every one of them.
      const steps = page.locator(`section.blueprint:has(#blueprint-${cloud}) ol.steps`);
      await expect(steps.locator("> li")).toHaveCount(await svg.locator("path.line").count());
      expect(await steps.evaluate((one) => getComputedStyle(one).columnCount)).toBe("2");
    }
  });

  for (const width of [375, 768]) {
    test(`${prefix}/how/: on a screen of ${width} pixels each map is the stack, and nothing is wider than the screen`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${prefix}/how/`);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      for (const cloud of ["aws", "azure", "gcp"]) {
        await expect(page.locator(`#blueprint-${cloud}-picture`)).toBeVisible();
        await expect(page.locator(`#blueprint-${cloud}-wide`)).toBeHidden();
        const steps = page.locator(`section.blueprint:has(#blueprint-${cloud}) ol.steps`);
        expect(await steps.evaluate((one) => getComputedStyle(one).columnCount)).toBe("auto");
      }
    });
  }
}

for (const [lang, prefix] of Object.entries(PREFIXES)) {
  for (const scheme of ["light", "dark"] as const) {
    test(`${prefix}/how/: the nights by the clock fit 320 pixels, with a bar for each row of the table, in ${scheme}`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.setViewportSize({ width: 320, height: 800 });
      await page.goto(`${prefix}/how/`);
      await page.evaluate(() => document.fonts.ready);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
      // The newest seven days are in sight; the older ones stand before them behind a door that works without a script.
      const svgs = page.locator("section.part:has(#nights) svg.nights");
      await expect(svgs).toHaveCount(2);
      await expect(page.locator("svg.nights:visible")).toHaveCount(1);
      await expect(page.locator("svg.nights:visible text.day")).toHaveCount(7);
      const older = page.locator("section.part:has(#nights) details.older");
      const days = await older.locator("svg.nights text.day").count();
      await expect(older.locator("> summary")).toContainText(String(days));
      await older.locator("> summary").click();
      await expect(page.locator("svg.nights:visible")).toHaveCount(2);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
      const rows = await page.locator("section.part:has(#nights) table tbody tr").count();
      expect(rows).toBeGreaterThan(0);
      await expect(svgs.locator("g.bar")).toHaveCount(rows);
      for (const svg of await svgs.all()) {
        const wrong = await svg.evaluate((root) => {
          const out: string[] = [];
          const view = (root as SVGSVGElement).viewBox.baseVal;
          for (const text of root.querySelectorAll("text")) {
            const box = (text as SVGTextElement).getBBox();
            if (box.x < 0 || box.x + box.width > view.width || box.y < 0 || box.y + box.height > view.height) out.push(`${text.textContent} outside`);
            if (text.getBoundingClientRect().height < 12) out.push(`${text.textContent} under 12 pixels`);
          }
          // No two texts on top of each other.
          const all = [...root.querySelectorAll("text")].map((text) => ({ said: text.textContent, box: (text as SVGTextElement).getBBox() }));
          for (const [i, a] of all.entries()) for (const b of all.slice(i + 1)) if (a.box.x < b.box.x + b.box.width && b.box.x < a.box.x + a.box.width && a.box.y < b.box.y + b.box.height - 2 && b.box.y < a.box.y + a.box.height - 2) out.push(`${a.said} on ${b.said}`);
          return out;
        });
        expect(wrong).toEqual([]);
        expect(await svg.locator("script, foreignObject, a, image").count()).toBe(0);
      }
    });
  }
}

// Under Azure's blueprint, and no other, the page says who the live feed's database lets in (test/database.test.ts).
const ALL_OF_AZURE = { "": "not only from our app", "/es": "no solo desde nuestra app", "/fr": "pas seulement depuis notre app" };
for (const [prefix, said] of Object.entries(ALL_OF_AZURE)) {
  test(`${prefix}/how/: says under Azure's blueprint that all of Azure may reach the live feed's database`, async ({ page }) => {
    await page.goto(`${prefix}/how/`);
    const own = page.locator("section.blueprint:has(> h3#blueprint-azure) > p", { hasText: said });
    await expect(own).toHaveCount(1);
    await expect(page.locator("section.blueprint:not(:has(> h3#blueprint-azure))", { hasText: said })).toHaveCount(0);
  });
}

for (const scheme of ["light", "dark"] as const) {
  test(`Colours A: each cloud's map, and its name on /proof/, in its own colour, in ${scheme}`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/how/");
    const accent = await page.evaluate(() => Object.fromEntries(["aws", "azure", "gcp", "gcp-blue", "gcp-red", "gcp-yellow", "gcp-green", "aws-mark"].map((name) => {
      const probe = document.createElement("span");
      probe.style.color = `var(--${name})`;
      document.body.append(probe);
      const value = getComputedStyle(probe).color;
      probe.remove();
      return [name, value];
    })));
    for (const cloud of ["aws", "azure", "gcp"]) {
      for (const id of [`blueprint-${cloud}-wide`, `blueprint-${cloud}-picture`]) {
        const svg = page.locator(`svg#${id}`);
        await expect(svg).toHaveAttribute("data-cloud", cloud);
        const frame = svg.locator(".area.cloud");
        expect(await frame.locator("> rect").evaluate((one) => getComputedStyle(one).stroke), id).toBe(accent[cloud]);
        expect(await frame.locator("> text.title").evaluate((one) => getComputedStyle(one).fill), id).toBe(accent[cloud]);
        const marks = { aws: ["aws", "aws-mark"], azure: ["azure"], gcp: ["gcp-blue", "gcp-red", "gcp-yellow", "gcp-green"] }[cloud]!;
        expect(await frame.locator(".brand rect").evaluateAll((all) => all.map((one) => getComputedStyle(one).fill)), id).toEqual(marks.map((one) => accent[one]));
        // The links keep the colours of what they are, request or control; only the keyless picture colours its lines by cloud.
        expect(await svg.locator("path.line[data-cloud], g.step[data-cloud]").count(), id).toBe(0);
        // Google's projects of the showcase in its colour; nothing else in any map.
        const projects = await svg.locator(".area.boundary[data-cloud] > rect").evaluateAll((all) => all.map((one) => getComputedStyle(one).stroke));
        expect(projects, id).toEqual(cloud === "gcp" ? [accent["gcp"], accent["gcp"]] : []);
      }
    }
    await page.goto("/proof/");
    const names = await page.locator(".where .cloud-name").evaluateAll((all) => all.map((one) => [one.getAttribute("data-cloud"), one.textContent, getComputedStyle(one).color]));
    expect(names.length).toBeGreaterThan(0);
    for (const [cloud, text, color] of names) {
      expect(color, `${cloud} ${text}`).toBe(accent[cloud!]);
      expect(text).toBe({ aws: "AWS", azure: "Azure", gcp: "Google Cloud" }[cloud!]);
    }
  });
}
