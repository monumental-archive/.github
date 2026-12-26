# Findings

A belt check that finds something wrong reports it as a **finding**: a
record written where the finding is known, by one of two writers. A
scheduled run keeps one red-check issue per red job (#1966), titled
`red: <job> (<workflow>)`, and writes each from those records.
Nothing reads a finding back out of a log.

## The rule

1. **A check reports a finding through a writer**, never by printing
   it alone. Shell sources `mise/findings.sh` and calls
   `org_finding <subject> <message> [<detail>…]`; Python imports
   `belt/findings.py` and calls `finding(subject, message, detail)`.
   Nothing else writes a record. A check that reports what it found in
   the tree writes a finding and goes on, or ends its walk with its own
   status. Code that cannot go on (an input not set, a tool missing or
   too old, a file or an answer that does not read) does not report: it
   raises `findings.RefusedError`, which carries the same fields, and
   the launcher writes it (#2675). A caller with more to say catches
   the refusal: it raises it in an `ExceptionGroup` with its own, or,
   in a walk, writes it with `write()` and goes on.
2. **Each red job's issue is written from records.** The report,
   the canon action `.github/actions/standing-issue` given
   `findings: <dir>` (#2224), runs
   `belt standing-issue --findings <dir>`, which reads every `*.jsonl`
   in the directory of each job. The directory's name is the job's id
   in the run's job list (#3178), so a finding belongs to the job that
   wrote it, and nothing about it is read from a log. A red job's issue
   lists the findings its red legs wrote, each task's new apart from
   those still red since the issue's last body. A finding whose leg is
   not red, or is not in the run's latest attempt, is in no issue.
3. **A red leg always shows its failing step.** A leg that recorded a
   finding points at its findings above the output, by their tasks; any
   other says no finding was recorded. The output is shown either way:
   a tool's own report beside its finding, or a stranger's own audit
   task that reported nothing through a writer, is otherwise in no
   issue. A leg that ran out of time shows the forge's own message in
   its output's place, read from the leg's annotations (#3180), since
   its log is not read (#3167). Legs with the same output, and findings
   of the same tasks, share one excerpt.
4. **A fact is reported once** (#1967). Either its job is red and the
   red-check issue carries it as findings, or a filer carries it in
   its own issue and its job is green. Never both. The signer-identity
   watch takes the first form: its `gaining` job is red when a run did
   not gain on the log, with one finding, and keeps no issue of its
   own. A security release takes the second: it files its own issue
   and its job is green.
5. **A finding is red** (#2280). `belt/findings.py` counts the
   findings its process writes, and the launcher's `ended`
   (`belt/launcher.py`) turns a command's 0 into 1 when that count
   rose during the command, so a belt command that wrote a finding
   never exits 0, and a test that ends a command through `ended` sees
   the status production gives (#2690). A message that is not
   a defect, with nothing to fix, is printed, not a finding. Shell
   task bodies are not covered; #2191 moves them into the belt.

## How the writer reaches a task

A belt task body never sources `mise/findings.sh`. The belt's `[env]`
names it in `BASH_ENV`, beside the belt (`${ORG_BELT_DIR}/findings.sh`),
and bash sources that file before it runs any non-interactive script.
So every task body under the belt's shell (`bash --norc -euo pipefail -c`),
and every bash a body starts, can call `org_finding` and
`org_finding_annotated`, and `org_tracked` and `org_tracked_read`,
the one producer of the tracked-file list (`mise/tracked.sh`, #1986),
and `org_tracked_has`, which asks it whether one path is tracked
(#2013). It holds wherever `ORG_BELT_DIR` is stated (#2190): locally
by the clone's `belt-dir.toml` beside its copy of the belt, in the canon's
checkout by its tracked file of that name under every carrier, and in
a clone's CI by `MISE_GLOBAL_CONFIG_FILE`. With no belt,
`BASH_ENV` is empty and nothing is sourced. A `sh` script never reads
it.

A test that runs a body by hand gets the shell and the variables
mise gives it from `hermetic.task_run`. Loading the writer runs no
command, so a bash whose `PATH` holds nothing still has it. The cost,
accepted by the owner (#1934): a fault in `findings.sh`,
`workflow-command.sh` or `tracked.sh` reaches every bash under the
belt's environment.

A script that knows its task names it with `org_task <task>` once it
has the writer (#1979). Under `mise run` the name mise gave stands;
run outside it, by a person, a test or a workflow step, the script's
own name is exported, so every child it starts, a Python helper above
all, records under the task rather than its own file name. The
function exports; a site written as a bare `${MISE_TASK_NAME:=…}`
would name the task to the script alone.

## The record

One JSON object on one line:

```json
{"v": 1, "task": "audit:deny", "subject": "chrono@0.4.45", "message": "RUSTSEC-2026-0543 is undecided", "detail": ["reached through object_store 0.14.2"]}
```

| Key | What it holds |
| --- | --- |
| `v` | The record's version, `1`. |
| `task` | `MISE_TASK_NAME`, which a child of a mise task inherits. Where mise named none: `GITHUB_JOB` when the running script is a workflow step's own (a file directly under `RUNNER_TEMP`, named by a guid), else the running script's file name. |
| `subject` | What the finding is about: a file, a repository, a crate, an advisory. May be empty. |
| `message` | One line. |
| `detail` | A list of lines. May be empty. |

A character that UTF-8 cannot carry (a lone surrogate, as Python's
`os.fsdecode` makes of a file name that is not UTF-8) is recorded as
its backslash escape, `\udcff`, as it is printed, so the log line and
the record are the same text (#1984).

A finding's identity is its task, subject and message. The report keeps
a short hash of the identity of each finding an issue shows in its
body, per issue. A finding listed in that issue's previous body reads
as still red; any other is new. So a finding the body's size limit
cut is new when a later run first shows it.

## Where records go

The writer names the file (#1976), whatever ran it: `mise run`, a
workflow step, a script run bare. `ORG_FINDINGS`, when it is set and
not empty, is the file. Unset on a runner (`RUNNER_TEMP` and
`GITHUB_JOB` both set), it is
`${RUNNER_TEMP}/findings/<job>-<16 random hex>.jsonl`, the hex drawn
once per process on its first record, so two legs of one matrix, or
two processes of one job, never share a file. Off a runner, or with
`ORG_FINDINGS` empty, a writer prints the finding and records
nothing, so a check run by hand behaves as it always has. No step and
no `[env]` names the file. The writer creates the file's directory and
appends one line per finding.

Every job of a reporting workflow (one whose `report` job runs the
standing-issue action, `belt/standing_issue.py`) that has steps ends
with the canon action `.github/actions/findings`, however the job
ended, so one that was cut off hands on what it had recorded (#3161).
It uploads the records as `findings-<id>`, in a directory named `<id>`,
the job's id (`job.check_run_id`, the number the run's job list gives
the job). The directory is in the artifact, since a download gives a
lone artifact none of its own (#2178). The report job downloads every
job's into one directory (#1933), which then holds one directory for
each job that recorded a finding, and gives it to the action as
`findings:`. Every job, not only those that run a belt task, so no way
of writing a record falls outside the set. The one exception is a job
that uses `ossf/scorecard-action`, whose publish refuses any action
outside its own list: it runs no belt command and records nothing.
`tests/repo/test_findings_handoff.py` holds each job to it. A job that
calls a reusable workflow has no steps of its own and hands nothing on.

A record that cannot be appended is said in one more line on stderr
and does not change the check's status: the finding was printed, and
the issue shows it in the step's output.

## What a writer prints

To stderr, the form the belt already used by hand:

```text
audit:deny: chrono@0.4.45: RUSTSEC-2026-0543 is undecided
  reached through object_store 0.14.2
```

`<task>: <message>` when the subject is empty; each detail line
indented two spaces. A site that annotates calls the annotated entry
(`org_finding_annotated`, `finding(..., annotate=True)`), which prints
that first line as an error annotation through the canon's
workflow-command writer instead. The record is the same.

Annotations are a display, never the record: the runner keeps ten of
each type per step and cuts a message at 4,096 characters.

## Why a record, not the log

The belt's lines already share a shape, but nothing holds it: the
Python helpers speak in their own names, stele in its own, and cargo's
`error:` lines match the same shape. A finding's fields are known only
where the finding is made, so that is where they are written down.
