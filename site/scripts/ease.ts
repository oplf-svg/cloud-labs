import { expect, type Page } from "@playwright/test";

/**
 * What can be measured of the laws of ease of use (site/README.md, "Easy to use"), on the page that is open, at a phone's width and
 * at a desk's. Every browser test that opens each page calls it. What only a reader can judge is not in here.
 */
export async function isEasyToUse(page: Page): Promise<void> {
  const wrong: string[] = [];
  for (const width of [375, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    const found = await page.evaluate(() => {
      const wrong: string[] = [];
      const box = (element: Element) => element.getBoundingClientRect();
      const shown = (element: Element) => element.checkVisibility({ visibilityProperty: true }) && box(element).width > 0 && box(element).right > 0;
      const all = (selector: string, root: ParentNode = document) => [...root.querySelectorAll<HTMLElement>(selector)].filter(shown);
      const name = (element: Element) => `${element.tagName.toLowerCase()} "${(element.getAttribute("aria-label") ?? element.textContent!).trim().slice(0, 30)}" ${Math.round(box(element).width)}x${Math.round(box(element).height)}`;
      const size = (element: Element) => parseFloat(getComputedStyle(element).fontSize);

      // Fitts: what a finger has to hit is 44 pixels wide and high. A tick is hit by its label.
      const steer = [...all("header a, main button, main summary, main select, main .button, main .contents a, main input:not([type=range])")].map((one) => (one.matches("input") ? one.closest("label") ?? one : one));
      for (const one of steer) if (Math.min(box(one).width, box(one).height) < 43.5) wrong.push(`Fitts, under 44: ${name(one)}`);
      // Any other link that does not stand in a sentence: 24 (WCAG 2.5.8). One that is all the text around it has is not in a sentence.
      const alone = (one: Element) => getComputedStyle(one).display !== "inline" || one.parentElement!.textContent!.trim() === one.textContent!.trim();
      for (const one of all("main a, footer a")) if (alone(one) && box(one).height < 24) wrong.push(`Fitts, under 24: ${name(one)}`);

      // Von Restorff and Hick: of the buttons that lead on, one is filled, not two.
      if (all(".button.first").length > 1) wrong.push("Von Restorff: more than one button stands out");
      // Jakob: the way home is top left, the menu says where the reader is.
      const home = all("header a")[0]!;
      const title = document.querySelector("h1")!;
      if (box(home).top + scrollY > 60 || box(home).bottom > box(title).top) wrong.push(`Jakob: home starts ${Math.round(box(home).top + scrollY)} from the top`);
      if (Math.abs(box(home).left - box(title).left) > 1) wrong.push(`Jakob: home starts at ${Math.round(box(home).left)}, the page at ${Math.round(box(title).left)}`);

      // Visual hierarchy: each level of heading is larger than the next, and none smaller than the text.
      const text = size(document.body);
      const largest = (tag: string) => Math.max(...all(`main ${tag}`).map(size), text);
      const smallest = (tag: string) => Math.min(...all(`main ${tag}`).map(size), Infinity);
      if (size(title) <= largest("h2")) wrong.push("Hierarchy: an h2 is as large as the h1");
      if (smallest("h2") <= largest("h3")) wrong.push("Hierarchy: an h2 is no larger than an h3 or the text");
      if (smallest("h3") < text) wrong.push("Hierarchy: an h3 is smaller than the text");
      // Proximity: a part's heading is nearer to its own text than to the part before.
      for (const part of all("main .part")) {
        const heading = part.querySelector("h2")!;
        const before = part.previousElementSibling?.lastElementChild;
        const after = heading.nextElementSibling;
        if (before && after && box(heading).top - box(before).bottom <= box(after).top - box(heading).bottom) wrong.push(`Proximity: ${name(heading)}`);
      }

      // Miller and progressive disclosure: a page of more than seven parts opens with a list of them, and no part has more than four screens to read.
      const parts = all("main .part");
      const listed = all("main .contents a").map((one) => one.getAttribute("href"));
      if (parts.length > 7 && listed.join() !== parts.map((one) => `#${one.getAttribute("aria-labelledby")}`).join()) wrong.push(`Miller: ${parts.length} parts, ${listed.length} listed`);
      if (parts.length > 7 && box(all("main .contents")[0] ?? parts[0]!).top >= box(parts[0]!).top) wrong.push("Miller: the list does not come before the parts");
      // Pictures do not count: they are looked at, not read, and that of the nights grows with every night.
      for (const part of parts) {
        const screens = (box(part).height - all("svg", part).reduce((sum, one) => sum + box(one).height, 0)) / innerHeight;
        if (screens > 4) wrong.push(`Progressive disclosure: "${part.querySelector("h2")!.textContent}" is ${screens.toFixed(1)} screens to read`);
      }
      return wrong;
    });
    wrong.push(...found.map((one) => `${width}: ${one}`));
  }
  expect(wrong).toEqual([]);
}
