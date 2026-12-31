import { readFileSync, readdirSync } from "node:fs";
import { defineConfig } from "astro/config";

// L1: the page names every receiver, since its bytes are the same on every copy. Each copy's own header lets in only its own
// (deploy/staticwebapp.config.json on Azure, infra/aws/headers.js on AWS, deploy/hosting.json on Google), and a browser keeps
// to both policies, so no copy can reach another cloud.
const RECEIVERS = JSON.parse(readFileSync(new URL("../packages/core/data/receivers.json", import.meta.url), "utf8"));

// The page about the arena is there only if a real round is on file: otherwise it would show nothing, or something made up. The tests
// build it with made-up rounds (ARENA_TRIAL=1), into a folder of their own that nothing publishes.
const TRIAL = process.env.ARENA_TRIAL === "1";
const ROUNDS = readdirSync(new URL("../evidence/arena/", import.meta.url)).filter((name) => name.endsWith(".json"));
const arena = {
  name: "arena",
  hooks: {
    "astro:config:setup": ({ injectRoute }) => {
      if (!TRIAL && ROUNDS.length === 0) return;
      injectRoute({ pattern: "/[...lang]/arena", entrypoint: "./src/arena/page.astro", prerender: true });
      injectRoute({ pattern: "/arena/[round].json", entrypoint: "./src/arena/file.json.ts", prerender: true });
    },
  },
};

// The arena's two addresses (packages/core/data/arena.json), which only the pages of the copy on AWS may call: AWS's header lets them
// in, the others' do not. The tests' own build has two that no name can have.
const ARENA = TRIAL ? { start: "https://start.invalid", read: "https://read.invalid" } : JSON.parse(readFileSync(new URL("../packages/core/data/arena.json", import.meta.url), "utf8"));
const DOORS = [ARENA.start, ARENA.read].map((one) => (one ? ` ${one}` : "")).join("");

export default defineConfig({
  integrations: [arena],
  ...(TRIAL ? { outDir: "./dist-trial" } : {}),
  trailingSlash: "always",
  devToolbar: { enabled: false },
  // Only the site's own scripts and styles may run, even if someone manages to put other ones into a page.
  security: { csp: { directives: ["default-src 'none'", "img-src 'self' data:", "font-src 'self'", `connect-src 'self' https://api.github.com ${RECEIVERS.azure} ${RECEIVERS.aws} ${RECEIVERS.gcp}${DOORS}`, "base-uri 'none'", "form-action 'none'"] } },
  vite: { server: { fs: { allow: [".."] } } },
});
