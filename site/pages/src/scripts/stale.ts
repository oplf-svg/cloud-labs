// /proof/ 4: says that a date of the evidence is old, against the visitor's clock. Without this script, the dates stand alone,
// and no word of the warning is on the page.
import { isStale } from "../text/stale.ts";

const words = JSON.parse(document.querySelector("#stale-words")!.textContent!) as { old: string; stale: string };
const now = Date.now();
const old = [...document.querySelectorAll<HTMLTimeElement>("time[data-as-of]")].filter((time) => isStale(time.dateTime, now));
for (const time of old) {
  const mark = document.createElement("span");
  mark.className = "stale-mark";
  mark.textContent = ` (${words.old})`;
  time.after(mark);
}
if (old.length > 0) {
  const warning = document.createElement("p");
  warning.className = "stale";
  warning.id = "stale";
  warning.textContent = words.stale;
  document.querySelector("section.as-of ul")!.after(warning);
}
