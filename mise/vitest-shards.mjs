// The belt's vitest plugin (#2664): runs this shard's share, and records
// each test file's time, for the gate's timed deal.
//
// The deal is the belt's, in Python (belt/shard.py `deal`); this file
// keeps the share it was handed and writes what vitest measured. A
// repository names it once in its vitest config:
//
//   const { orgShards } = await import(
//     `${process.env.ORG_CANON_DIR}/mise/vitest-shards.mjs`
//   );
//   export default { plugins: [orgShards()] };
//
// It imports nothing from vitest: it is loaded from the belt, outside the
// repository, where the repository's vitest cannot be resolved. It
// subclasses the sequencer the config already has, and adds a reporter
// beside the config's own, so a repository's own sequencer and reporters
// stay.
//
//   ORG_SHARD_SHARE      a JSON list of the files this shard runs, each
//                        as `vitest list --filesOnly` names it (relative
//                        to the root); unset, vitest's own `--shard`
//                        slices run.
//   ORG_SHARD_DURATIONS  where to write `{file: milliseconds}`, each
//                        file's `diagnostic().duration`; unset, nothing.
//
// vitest loads this plugin into its own Node process, never a browser.
// biome-ignore lint/correctness/noNodejsModules: reads the share, writes times
import { readFile, writeFile } from "node:fs/promises";
// biome-ignore lint/correctness/noNodejsModules: names files from vitest's root
import { relative } from "node:path";
// biome-ignore lint/correctness/noNodejsModules: the belt's handoff is the env
import process from "node:process";

function named(root, spec) {
  return relative(root, spec.moduleId);
}

function sharing(Sequencer, root, file) {
  return class extends Sequencer {
    async shard(specs) {
      if (!file) {
        return super.shard(specs);
      }
      const share = new Set(JSON.parse(await readFile(file, "utf8")));
      return specs.filter((spec) => share.has(named(root, spec)));
    }
  };
}

function recording(root, file) {
  return {
    async onTestRunEnd(modules) {
      const durations = Object.fromEntries(
        modules.map((module) => [
          named(root, module),
          module.diagnostic().duration,
        ]),
      );
      await writeFile(file, JSON.stringify(durations));
    },
  };
}

export function orgShards() {
  return {
    name: "org-shards",
    configureVitest({ vitest }) {
      const { config } = vitest;
      // The belt hands each shard its share and its durations' file here
      // (#2664): vitest gives a plugin no other way in.
      // biome-ignore lint/style/noProcessEnv: the belt's handoff (#2664)
      const handed = process.env;
      const { ORG_SHARD_SHARE: share, ORG_SHARD_DURATIONS: durations } = handed;
      config.sequence.sequencer = sharing(
        config.sequence.sequencer,
        config.root,
        share,
      );
      if (durations) {
        config.reporters.push(recording(config.root, durations));
      }
    },
  };
}
