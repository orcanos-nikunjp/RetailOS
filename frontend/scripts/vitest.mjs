// Runs Vitest from the folder's real path. On Windows a shell can hand Node a lower-case drive letter ("d:\"),
// and Vitest then loads its runner twice and finds no tests. realpathSync.native returns the canonical spelling.
import { spawnSync } from "node:child_process";
import { realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";

process.chdir(realpathSync.native(process.cwd()));
const cli = fileURLToPath(new URL("../node_modules/vitest/vitest.mjs", import.meta.url));
const result = spawnSync(process.execPath, [realpathSync.native(cli), ...process.argv.slice(2)], { stdio: "inherit" });
process.exit(result.status ?? 1);
