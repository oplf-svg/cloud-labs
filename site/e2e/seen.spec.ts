import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { lookAt } from "../scripts/look-at.mjs";

// The built files as each cloud would send them, with its header, and the same look that the live copies get after a deploy.
const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const RECEIVERS = JSON.parse(read("../packages/core/data/receivers.json")) as Record<"aws" | "azure" | "gcp", string>;
const POLICY = "content-security-policy";
const HEADERS = {
  azure: JSON.parse(read("../deploy/staticwebapp.config.json")).globalHeaders as Record<string, string>,
  aws: Object.fromEntries(Object.entries((new Function(`${read("../infra/aws/headers.js").replace('/* receiver *//* door */"', `${RECEIVERS.aws}"`)}; return handler;`)() as (event: object) => { headers: Record<string, { value: string }> })({ response: { headers: {} } }).headers).map(([name, { value }]) => [name, value])),
  gcp: JSON.parse(read("../deploy/hosting.json")).headers[0].headers as Record<string, string>,
};

for (const [cloud, headers] of Object.entries(HEADERS)) {
  test(`the ${cloud} copy's pages show, with nothing refused`, async ({ page, baseURL }) => {
    // Nothing leaves this machine: the receivers and GitHub are answered here.
    for (const address of [...Object.values(RECEIVERS), "https://api.github.com"]) {
      await page.route(`${address}/**`, (route) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: "{}" }));
    }
    await page.route(`${baseURL}/**`, async (route) => {
      const answer = await route.fetch();
      await route.fulfill({ response: answer, headers: { ...answer.headers(), ...headers } });
    });
    expect(headers[POLICY]).toContain(RECEIVERS[cloud as keyof typeof RECEIVERS]);
    expect(await lookAt(page, baseURL!)).toEqual([]);
  });
}

test("the look sees a page that a policy has made useless", async ({ page, baseURL }) => {
  await page.route(`${baseURL}/**`, async (route) => {
    const answer = await route.fetch();
    await route.fulfill({ response: answer, headers: { ...answer.headers(), [POLICY]: "default-src 'none'" } });
  });
  expect((await lookAt(page, baseURL!)).join("\n")).toContain("refused by the policy");
});
