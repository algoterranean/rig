// Runs an adapter of Rig.app on the app's own Electron, as Node
// (doc/DISTRIBUTION.md 3.3):
//
//   ELECTRON_RUN_AS_NODE=1 "Electron Helper" run.mjs ADAPTER [ARGUMENT...]
//
// The variable is taken out of the environment before the adapter starts,
// so that the programs that it runs, and the programs that an agent runs,
// do not inherit it: an Electron app that an agent started would otherwise
// run as Node too.  The adapter is then given the arguments that it would
// have had if `node` had run it.
import { pathToFileURL } from "node:url";

delete process.env["ELECTRON_RUN_AS_NODE"];
const adapter = process.argv[2];
if (!adapter) {
  process.stderr.write("run.mjs: name the adapter to run\n");
  process.exit(2);
}
process.argv.splice(1, 1);
await import(pathToFileURL(adapter).href);
