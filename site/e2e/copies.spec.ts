import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

// Each copy of the site sends its own header with the page, and a browser keeps to it as well as to the page's own policy.
// Served with the Azure copy's header, /live/ can reach only the Azure receiver; with the AWS copy's, only the AWS receiver;
// with the Google copy's, only Google's. Every receiver is answered here by the test, so nothing leaves this machine; a call
// that the policy refuses never comes.
const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const RECEIVERS = JSON.parse(read("../packages/core/data/receivers.json")) as { aws: string; azure: string; gcp: string };
const HEADER = {
  azure: JSON.parse(read("../deploy/staticwebapp.config.json")).globalHeaders["content-security-policy"] as string,
  // The function as CloudFront runs it: Terraform fills in the receiver (infra/aws/main.tf).
  aws: (new Function(`${read("../infra/aws/headers.js").replace('/* receiver *//* door */"', `${RECEIVERS.aws}"`)}; return handler;`)() as (event: object) => { headers: Record<string, { value: string }> })({ response: { headers: {} } }).headers["content-security-policy"]!.value,
  // Firebase Hosting sends the pages' rule on /live/ (deploy/hosting.json).
  gcp: JSON.parse(read("../deploy/hosting.json")).headers[0].headers["content-security-policy"] as string,
};

for (const own of ["azure", "aws", "gcp"] as const) {
  const others = (["azure", "aws", "gcp"] as const).filter((cloud) => cloud !== own);
  test(`the ${own} copy's /live/ reaches its own receiver, and the browser refuses the ${others.join(" and ")} ones`, async ({ page }) => {
    const came: string[] = [];
    for (const cloud of [own, ...others]) {
      await page.route(`${RECEIVERS[cloud]}/**`, (route) => {
        came.push(cloud);
        return route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: "{}" });
      });
    }
    // The page as that copy serves it: the same bytes, with that copy's header.
    await page.route("**/live/", async (route) => {
      const answer = await route.fetch();
      await route.fulfill({ response: answer, headers: { ...answer.headers(), "content-security-policy": HEADER[own] } });
    });
    await page.goto("/live/");
    const tried = await page.evaluate(async (receivers) => {
      const refused: string[] = [];
      document.addEventListener("securitypolicyviolation", (event) => refused.push(event.blockedURI));
      const outcome: Record<string, string> = {};
      for (const [cloud, address] of Object.entries(receivers)) {
        outcome[cloud] = await fetch(`${address}/live.json`).then((answer) => `answered ${answer.status}`, () => "refused");
      }
      await new Promise((resolve) => setTimeout(resolve, 100));
      return { outcome, refused };
    }, RECEIVERS);
    expect(tried.outcome).toEqual({ [own]: "answered 200", ...Object.fromEntries(others.map((other) => [other, "refused"])) });
    for (const other of others) expect(tried.refused.some((uri) => uri.startsWith(RECEIVERS[other])), other).toBe(true);
    expect(tried.refused.some((uri) => uri.startsWith(RECEIVERS[own]))).toBe(false);
    expect(came.filter((cloud) => cloud !== own)).toEqual([]);
  });
}
