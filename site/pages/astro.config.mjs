import { readFileSync } from "node:fs";
import { defineConfig } from "astro/config";

// L1: the page names every receiver, since its bytes are the same on every copy. Each copy's own header lets in only its own
// (deploy/staticwebapp.config.json on Azure, infra/aws/headers.js on AWS, deploy/hosting.json on Google), and a browser keeps
// to both policies, so no copy can reach another cloud.
const RECEIVERS = JSON.parse(readFileSync(new URL("../packages/core/data/receivers.json", import.meta.url), "utf8"));

export default defineConfig({
  trailingSlash: "always",
  devToolbar: { enabled: false },
  // Only the site's own scripts and styles may run, even if someone manages to put other ones into a page.
  security: { csp: { directives: ["default-src 'none'", "img-src 'self' data:", "font-src 'self'", `connect-src 'self' https://api.github.com ${RECEIVERS.azure} ${RECEIVERS.aws} ${RECEIVERS.gcp}`, "base-uri 'none'", "form-action 'none'"] } },
  vite: { server: { fs: { allow: [".."] } } },
});
