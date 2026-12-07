# Where these files come from

- `stryker-10.1.1-report.json`, 2026-12-07 (#2638, section E):
  StrykerJS 10.1.1's JSON report, unedited beyond the whitespace biome
  formats JSON to (the document decodes identically). The project:
  `package.json` with devDependencies `@stryker-mutator/core` 10.1.1,
  `@stryker-mutator/vitest-runner` 10.1.1 and `vitest` ^3 (3.2.7
  resolved); `stryker.config.json`
  `{"testRunner":"vitest","plugins":["@stryker-mutator/vitest-runner"],"mutate":["src/add.js"]}`;
  `src/add.js`, `add(a, b)` returning `a - b` when `a > 100`, else
  `a + b`; `src/add.test.js`, the tests "adds two small numbers"
  (`add(1, 2)` is 3) and "is defined". Run:
  `node_modules/.bin/stryker run stryker.config.json --mutate src/add.js
  --reporters json,progress-append-only`, on node 24.12.0. 8 mutants:
  4 killed, 2 survived (`coveredBy: ["0"]`), 2 with no coverage.
