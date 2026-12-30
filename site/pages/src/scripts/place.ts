// A link to a place in a page jumps there before the site's own letters have arrived. When they do, the lines above break anew,
// and the place moves, at the worst up and out of the window. So go there once more, unless the reader has moved meanwhile.
const place = document.getElementById(location.hash.slice(1));
// Not on the way back and not on a reload: then the browser puts the reader where they were.
if (place && (performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined)?.type === "navigate") {
  let moved = false;
  for (const kind of ["wheel", "touchstart", "pointerdown", "keydown"]) addEventListener(kind, () => (moved = true), { once: true, passive: true });
  // Measuring lays the page out, and that is what asks for the letters: only then can they be waited for.
  place.getBoundingClientRect();
  void document.fonts.ready.then(() => moved || place.scrollIntoView());
}
