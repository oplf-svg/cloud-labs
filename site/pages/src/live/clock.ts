// The clock's times, read from the workflow files when the site is built, so that the page cannot name other times.
import NIGHT from "../../../../.github/workflows/nightly-destroy.yml?raw";
import SITE from "../../../../.github/workflows/site.yml?raw";
import { cronTimes, type Expected } from "./feed.ts";

export const EXPECTED: Expected[] = [
  { workflow: "nightly-destroy", times: cronTimes(NIGHT) },
  { workflow: "site", times: cronTimes(SITE) },
];
