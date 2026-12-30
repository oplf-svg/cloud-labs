// What a visitor's browser makes of a copy of the site: the start page, /live/ and a page in Spanish and in French. Each has
// to show its heading and something in it, with no script error and nothing that a policy refused. e2e/seen.spec.ts tries the
// built files with each cloud's header before any deploy; look-live.mjs asks the copies that are live after one.
export const PAGES = ["/", "/live/", "/es/", "/fr/"];

/** The problems of these pages at this address, or none. `page` is a Playwright page. */
export async function lookAt(page, base) {
  const problems = [];
  let path = "";
  page.on("pageerror", (error) => problems.push(`${path}: script error: ${error.message}`));
  // A refused script, style or call does not fail by itself in a way that is seen: the browser says so in this event.
  await page.exposeFunction("sayRefused", (what) => problems.push(`${path}: refused by the policy: ${what}`));
  await page.addInitScript(() => document.addEventListener("securitypolicyviolation", (event) => window.sayRefused(`${event.effectiveDirective} ${event.blockedURI}`)));
  for (path of PAGES) {
    try {
      const answer = await page.goto(base + path, { waitUntil: "load", timeout: 15_000 });
      if (!answer?.ok()) problems.push(`${path}: HTTP ${answer?.status()}`);
      const heading = page.locator("main h1").first();
      if (!(await heading.isVisible()) || !(await heading.innerText()).trim()) problems.push(`${path}: no heading`);
      // What the scripts do once the page is there.
      await page.waitForTimeout(1_000);
    } catch (problem) {
      problems.push(`${path}: not reached: ${problem.message.split("\n")[0]}`);
      // The others would not be reached either, and each would take as long.
      break;
    }
  }
  return problems;
}

/**
 * Whether this run's files have to be on that cloud by now. Not if GitHub says that this run did not deploy there (skipped, or
 * red already), or that a newer push has started a run, which may have deployed since. If GitHub does not say, they have to.
 */
export async function mustBeThisBuild(cloud, env, send = fetch) {
  const job = { aws: "deploy-aws", azure: "deploy-azure", gcp: "release-gcp" }[cloud];
  const headers = env.GITHUB_TOKEN ? { Authorization: `Bearer ${env.GITHUB_TOKEN}` } : {};
  const ask = async (path) => {
    const answer = await send(`https://api.github.com/repos/${env.GITHUB_REPOSITORY}/actions/${path}`, { headers, signal: AbortSignal.timeout(20_000) });
    if (!answer.ok) throw new Error(`GitHub answered ${answer.status}`);
    return answer.json();
  };
  try {
    const { jobs } = await ask(`runs/${env.GITHUB_RUN_ID}/jobs?filter=latest&per_page=100`);
    const mine = jobs.find((one) => one.name === job);
    if (mine && mine.conclusion !== "success") return false;
    const [newest] = (await ask("workflows/site.yml/runs?branch=main&event=push&per_page=1")).workflow_runs;
    return !(newest && newest.run_number > Number(env.GITHUB_RUN_NUMBER));
  } catch {
    return true;
  }
}
