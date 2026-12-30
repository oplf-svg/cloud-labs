// Looks with a browser at the three live copies (look-at.mjs), at the addresses that the pages name (places.json), and compares
// the list of files that each serves with the one of this run's build in out/, so that an old copy does not pass for a good
// one. Run by look-live.sh after the deploys. Red if any copy has a problem. It holds nothing back and needs no cloud.
import { readFileSync } from "node:fs";
import { chromium } from "@playwright/test";
import { lookAt, mustBeThisBuild } from "./look-at.mjs";

const places = JSON.parse(readFileSync(new URL("../packages/core/data/places.json", import.meta.url), "utf8"));
const built = readFileSync(new URL("../out/files.txt", import.meta.url), "utf8");
const OLD = "/files.txt: not the files of this run's build";
// A copy that has just been deployed may need a moment: it is looked at again for about a minute before it is red.
const PATIENCE = 60_000, PAUSE = 15_000;

/** One look at one copy: its pages, and whether it lists what was built. */
async function problemsOf(browser, address) {
  const page = await browser.newPage();
  try {
    const problems = await lookAt(page, address);
    const listed = await fetch(`${address}/files.txt`, { cache: "no-store", signal: AbortSignal.timeout(15_000) }).then((answer) => (answer.ok ? answer.text() : ""), () => "");
    return listed === built ? problems : [...problems, OLD];
  } finally {
    await page.close();
  }
}

// CHROME says where it is, if it is not where it is usually installed.
const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : { channel: "chrome" });
let bad = 0;
try {
  for (const [cloud, host] of Object.entries(places)) {
    const until = Date.now() + PATIENCE;
    let problems = await problemsOf(browser, `https://${host}`);
    while (problems.length && Date.now() < until) {
      await new Promise((resolve) => setTimeout(resolve, PAUSE));
      problems = await problemsOf(browser, `https://${host}`);
    }
    if (problems.includes(OLD) && !(await mustBeThisBuild(cloud, process.env))) {
      console.log(`${cloud}: this run's files are not expected there.`);
      problems = problems.filter((problem) => problem !== OLD);
    }
    console.log(`${cloud}: ${problems.length ? "" : "fine"}`);
    for (const problem of problems) console.log(`  ${problem}`);
    bad += problems.length;
  }
} finally {
  await browser.close();
}
process.exitCode = bad ? 1 : 0;
