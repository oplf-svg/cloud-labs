// Builds the recorder with Angular's own builder, @angular/build:application, as angular.json sets it, without @angular/cli.
// The CLI only reads angular.json and hands the target to this same builder, but it brings npm's installer with it (pacote,
// tar, node-gyp, sigstore) and an MCP server, none of which a build runs. So it is left out, and with it their advisories.
//
//   node build.mjs
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

// CommonJS packages whose subpaths are folders, which an import cannot name.
const require = createRequire(import.meta.url);
const { Architect } = require("@angular-devkit/architect");
const { WorkspaceNodeModulesArchitectHost } = require("@angular-devkit/architect/node");
const { logging, schema, workspaces } = require("@angular-devkit/core");
const { NodeJsSyncHost } = require("@angular-devkit/core/node");

const root = fileURLToPath(new URL(".", import.meta.url));
const registry = new schema.CoreSchemaRegistry();
registry.addPostTransform(schema.transforms.addUndefinedDefaults);
const { workspace } = await workspaces.readWorkspace(root, workspaces.createWorkspaceHost(new NodeJsSyncHost()));
const logger = new logging.IndentLogger("build");
logger.subscribe(({ level, message }) => (level === "error" || level === "fatal" ? console.error : console.log)(message));

const architect = new Architect(new WorkspaceNodeModulesArchitectHost(workspace, root), registry);
const run = await architect.scheduleTarget({ project: "recorder-angular", target: "build" }, {}, { logger });
const { success } = await run.lastOutput;
await run.stop();
if (!success) process.exit(1);
