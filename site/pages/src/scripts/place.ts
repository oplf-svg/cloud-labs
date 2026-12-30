// A link to a place in a page jumps there before the site's own letters have arrived. When they do, the lines above break anew, and
// a browser that does not hold on to the place by itself lets it move. So go there once more, unless the reader has moved meanwhile.
// (Chrome on a Mac holds on to it. On Linux, with other letters to begin with, it stood 695 pixels too far down.)
const place = document.getElementById(location.hash.slice(1));
// Not on the way back and not on a reload: then the browser puts the reader where they were.
if (place && (performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined)?.type === "navigate") {
  const root = document.documentElement;
  const space = (element: Element, property: string) => parseFloat(getComputedStyle(element).getPropertyValue(property)) || 0;
  /** How far the place stands below the top, where such a jump puts it. */
  const below = () => place.getBoundingClientRect().top - space(root, "scroll-padding-top") - space(place, "scroll-margin-top");
  // Where the jump goes, as the lines stand now. The news of it can come after they have broken anew.
  const aim = Math.min(scrollY + below(), root.scrollHeight - innerHeight);
  /** Whether the window stands where the jump put it: the place at the top, or as far up as the end of the page lets it. */
  const stands = () => Math.abs(scrollY - aim) <= 4 || Math.abs(below()) <= 4 || (below() > 0 && scrollY + innerHeight >= root.scrollHeight - 1);
  // A scrollbar that is dragged, a screen reader and a search in the page send no key, wheel or touch: only the window moves.
  let moved = scrollY > 0 && !stands();
  addEventListener("scroll", () => (moved ||= !stands()), { passive: true });
  for (const kind of ["wheel", "touchstart", "pointerdown", "keydown"]) addEventListener(kind, () => (moved = true), { once: true, passive: true });
  // Measuring above has laid the page out, and that is what asks for the letters: only then can they be waited for.
  // The news that the window moved comes with a later picture, which can be after the letters: so wait two pictures for it.
  void document.fonts.ready.then(() => requestAnimationFrame(() => requestAnimationFrame(() => moved || place.scrollIntoView())));
}
