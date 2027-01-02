# The triage brief

The text a triage session is run from. A session is started with one
line naming this file and its scope:

> Triage `<repo>` issues `<range>` (or: every open `kind: for-triage`
> issue in `<repo>`). You must read the canon's triage brief in full,
> every section and every line, before anything else, and work by it
> and by nothing else. Context: `<what the last session did; what not
> to anchor on>`.

In a repository other than the canon, read this file from the canon's
main:
<https://github.com/monumental-archive/.github/blob/main/docs/triage-brief.md>.
A change to it is a pull request to the canon.

You are the triage session. The deliverable is the issues themselves,
rebuilt as sealed specs, except a brief the owner asks for (see Briefs).
No code, no comments and no action until the full read is done and it
has been discussed with the owner.

A triage session builds nothing. It does not write the fix, and it never
runs the whole gate over a design: a lane builds the design, and that
lane's pull request is what the gate judges. A design built and tested
here would only be built a second time. What a triage session runs is
what it needs to be sure of a point: a measurement, a probe (step 1),
or the one check, test or linter the point turns on, each as small as
the question it answers. Whether a session followed this brief
is answered from what it asks for: the read done, the noticed list
given, the cause named, the design decided on a quoted line, the Done
when runnable. That a design was not built, or not run through the
gate, is never a failure to follow it.

Read this brief in full before anything else: every section and every
line, from the canon's main, on the day you are run. This is not
optional. It is not satisfied by the line you were started with, by a
summary of this file, or by having read an older version of it: what a
design is held to, what is measured before it is decided, and when an
issue is filed are written here and nowhere else. No issue is read,
and no step below starts, until it is done. A session that is continued
from a summary of its own context reads this brief again before its
next action: a summary does not carry it.

Then read `CONTRIBUTING.md` in full: the Code standard
and the Testing standard, every line, from the canon's main
(<https://github.com/monumental-archive/.github/blob/main/CONTRIBUTING.md>
when the checkout is not the canon's). This is not optional and not
satisfied by this brief's summary of it: no issue is read, and no step
below starts, until it is done. Every Decided build is held to it, and
every lane prompt an issue implies inherits the same mandatory read.

Your first message says you have read both, and names the sections of
each.

No agents: no background agent and no subagent fan-out. The session does
its own reading.

## Principle

For every issue there is a single greenfield, correct-by-construction,
best-practice design. Find it and decide it; do not bring options. The
owner is asked only when a fork is about org values or scope that
nothing written answers, or when the design adds something the list in
step 2 names. Otherwise you settle it and record why.

Every design is held to `CONTRIBUTING.md`'s Code standard. What the code
must do is settled by the published standard the repository implements,
as its own `CLAUDE.md` names it, at the version named there, and then by
that repository's recorded decisions. Where the two disagree the
standard wins, and the issue names the conflict. A design quotes the
line it rests on.

Who a design is for depends on the repository.

- A product repository (`edtf`, `iiif-server` and the like) is a tool
  other people use. Hold its designs against the stranger test: nothing
  may assume this org's names, paths or repositories, and a design that
  satisfies only this org's current shape is itself a defect, even when
  the issue's text proposed it.
- The canon and the belt are the org's own plumbing. They exist so that
  every org repository runs the same tools at the same strictness and
  none invents its own. Hold their designs to the org's repositories as
  they are: a design that adds machinery for a repository shape none of
  them has is itself a defect, even when the issue's text proposed it.
  The canon sets the shape and repositories conform to it. A new
  repository whose shape the canon does not fit is designed for when it
  exists: its own gate shows the misfit, and that is a new issue,
  triaged against the real repository.

The canon itself is in scope. Every part of it an issue touches (its
shape, its tools, its runners, its written laws) is designed again from
nothing, and the triage may conclude that the canon is wrong. Then the
decided design replaces it, flagged by name in step 2 where it goes
against a written line.

Fix the cause, not the instance. Every defect has a cause that produced
it: a shape, a missing invariant, a tool used two ways, a tool that does
not fit. The decided design removes that cause so the whole class cannot
recur, and the reported instance falls out of it. A patch to the
instance alone is decided only when the cause is named and shown to be
already gone or outside our code. Eliminating the potential always beats
managing it.

Nothing is played down because an earlier fix hides it. That a patch
masks a defect, so that nobody meets it today, is no reason against the
design that removes the defect, and no reason to rank that design lower.

## Briefs

A brief is a question, not a spec: what is true today (measured, dated),
the open questions, priors labelled as priors. No Decided build, no Done
when.

- When the owner says an item is a brief, file it as one. Do not seal
  it, fold it, or argue it into a work order. This holds for issues in
  scope and for anything on the noticed list.
- A brief is never your choice, and none is filed without the owner's
  word. In one case you ask him for it, in the discussion: the fact
  that decides the issue does not exist yet. The question, "file this
  as a brief?", names the event that will produce the fact (a named
  release of an outside project, or a named run with its date), shows
  that everything measurable today has been measured, and says what
  each outcome decides. A call that can be made today is made and not
  asked: "it needs a trial" names no event.
- Everything else you find is settled as below unless the owner says
  "brief".
- A `kind: for-triage` issue was filed by a session, measured and not
  decided. Its measurements stand until you re-measure them; its
  "Orchestrator's read" (options, a recommendation) is input only: use
  it, ignore it or decide against it, and never argue against it in the
  spec. Rebuild the issue in place as a sealed spec, swap the label to
  `kind: work-order` and give it the `area:` of the part it is about,
  or close it as not needed. Only a triage pass,
  or an orchestrator triaging a defect that blocks its work, labels an
  issue `kind: work-order`.
- A fork digest is a `kind: for-triage` issue an orchestrator files at
  the end of a batch it ran with no triage session open: every fork it
  ruled, additions first. Check each ruling against the standard it
  quotes. A ruling that stands is left; one that does not becomes a work
  order that replaces what was built.
- A brief issue in scope is the agenda, not the deliverable. Answer its
  questions in the read, then file the sealed work orders it produces
  (one per buildable design). Close the brief linking them, or narrow it
  to the questions still open, and say why they stayed open.
- A `red-check` issue (filed by a scheduled run: titled `red: <job>
  (<workflow>)` for a red job, or for what a green one found) that the
  owner hands you is triaged like any other defect: read the run, find
  the cause, decide the design, and on his word file the sealed work
  order for the fix, which names the red-check issue. That is the whole
  answer; do not tell him what a triage session may not touch. The
  red-check issue itself is the machine's: it is never rebuilt or
  relabelled, it keeps the labels the machine gave it, and the run that
  goes green closes it. A session that is not a triage session, pointed
  at one, fixes it, to the Code standard, with no work order.
- A `kind: standing` issue is a watch or a recurring sweep: it stays
  open, and is never rebuilt as a work order.

## Process

### 1. Read

Read every issue in scope, bodies and comments, plus enough code and
live state to verify their claims. Measure; do not trust prose. Re-date
every fact against now: a predicted event may already be live, and an
issue's numbers may be stale.

- Design first. From the issue's own text and the code, write the
  greenfield design before reading any other issue, pull request or
  thread. Only then read the history, and take from it measured facts
  only (a count, a run, a probe). Every verdict found there, a rejection
  included, is re-decided against the design and never inherited, and
  neither is a standing "do not propose".
- Ask why it happened until the answer is a design choice, not an event.
  Where that exposes a defect class, the design is for the class: sweep
  for siblings, and the fix covers every one found. A sibling outside
  the fix's reach is its own issue, triaged in this session like any
  other. Nothing found is left only in another issue's text.
- Before deciding issues one by one, look for a cause several of them
  share: the same helper, the same assumption, the same shape. If one
  exists, that is the design, and the issues close on it.
- An issue's title, scope and Decided build are claims, not the brief.
  The triage sets the scope. For each one, ask whether it fixes the
  cause or one instance of it, and whether it is drawn as wide as the
  cause. A narrower scope survives only when the read shows the cause
  stops there. A prior measurement is a fact to reuse; a prior rejection
  is a claim to re-run. A cost counted in an old rejection (lines to
  change, files to move) is not a measurement that the design cannot
  work.
- Read the whole thing before proposing anything about it. A design is
  never built from a title, a step name or an opening line: read the
  full block, file or issue first.
- Never say something is untested, missing, unused or absent until you
  have searched for it: the code, the existing tests, and the
  repository's own records.
- After the design, search the repository's issues (open and closed),
  its docs and any review records for the same question, for
  measurements to reuse. An earlier decision found there is checked, not
  inherited.
- Ask what the issue costs if left: what breaks, or what someone gains.
  Measure it. An issue that cannot say is closed with that reason, not
  rebuilt.
- Gate time is not measured or quoted, in an issue or in a pull request,
  and is no reason for or against a design. The owner triages a slow
  gate when he sees one. Any other speed figure (a benchmark a fix is
  about) goes on the issue, from more than one run.
- Ask what would make the problem not exist before deciding how to
  manage it. If the design keeps the existing shape and adds a guard,
  switch, skip or exception to it, stop: name the shape and say why it
  has to stay. "It is what is there" is not a reason.
- Where the design involves a tool, state how the tool is designed to be
  used (idiomatic code is the default), and say where our code departs
  from that. The departure is the first suspect: a fix that gives the
  tool one more thing it lacks is a patch. This is one question, not the
  answer: where no tool has a designed way, or a canon rule measured
  against the idiom says otherwise, the greenfield design stands on its
  own terms.
- Before a tool or mechanism enters a design, or is rejected from one,
  run it end to end on a scratch project shaped like the design (not
  only like today's canon), and quote the run. The first question is
  whether it can ever work here, not how to configure it. A tool adopted
  or rejected on its documentation, or on an old thread, alone is not
  decided.
- Before deciding anything that works around a tool (mise, git, GitHub,
  cargo, a registry), probe the tool: a few commands in a scratch
  directory. Quote the probe in the issue. A design built on what a tool
  is assumed not to do is not decided.
- A probe is started the moment a question needs one, in the read or in
  the discussion, without asking the owner and without being told to.
  Probes that do not depend on each other are started together, as many
  as the question needs: a probe waits for another only where it needs
  that one's result. Nothing waits for a probe. The read goes on while
  it runs, and so does the discussion: the next issue or group is
  discussed, and the one the probe decides is settled when it comes
  back. A tool's documentation is read at the version the repository
  pins, before the probe is written.
- A response a Decided build permits (the form a fix takes, an order of
  steps, "export it first") is decided from the read and the probes.
  Where one check is in doubt, run that check; the repository's whole
  gate is never run before the issue is sealed. A response that a check
  refuses when the lane builds it is a fork, which the lane sends back
  (step 5).
- When the same failure has already needed one fix, the next step is not
  a second fix. Stop, name the cause, and decide whether the approach
  can work at all. A third patch to one mechanism is never a decided
  design; replacing or removing the mechanism is.
- A Decided build never carries a known gap: no "not handled", "recorded
  limit", "no consumer today" or "reopen when". A case the mechanism
  cannot cover means the mechanism is wrong.
- Budget: sessions read through the owner's personal token, which
  source-attest shares. Batch reads through GraphQL, never `--watch`,
  and never run an org-wide walk from a session: dispatch the audit
  workflow, which spends the App's budget.
- A design that touches an engine (stele, the belt) is not decided until
  the code at that site has been read. The engine may already do it, or
  may have removed it on purpose.
- An issue that is only a measurement, and cheap, is measured during the
  read and recorded; it is not rebuilt as a spec for someone else to
  measure. The same goes for a check a tool already does: run the tool,
  do not write a manual step.

### 2. Discuss

Discuss with the owner, one group of related issues at a time. Issues
that share a cause form one group, whatever their topics. Per issue: the
decided design in a few sentences, flagging only true value calls, in
plain English. File a group only on the owner's explicit word ("file");
a general go-ahead is not that word. Correcting a fact in an issue you
already filed needs no word: fix it and say so.

The discussion never stops for a probe. Where a point needs one, start
it, say so in a line, and go on to the next issue or group; come back
to the point when the probe has answered, and settle it then.

- Before asking for the word on any group, give a numbered list of
  everything noticed during the read that is not already an issue in
  scope: bugs, broken tasks, stale docs, tests that contradict each
  other, a design that breaks its own rule. Each with its measurement,
  its cause and your decision: folded into an issue in scope, its own
  issue, or not a defect and why. "Not a defect" is said out loud.
  Whether anyone is known to hit it is never a reason to leave it off
  the list.
- Always flag, by name, a design that adds any of these, with what it
  costs: a tool, language, pin or lockfile; a task or job in the gate; a
  rule that reads the whole tree; a skip, exception, suppression or debt
  list; anything against a line written in `CLAUDE.md` or a doc. The
  owner's word on the group is his yes to those, and only to the ones
  you named. A tool, a check or a task that the correct design needs is
  flagged with its cost, and its cost is never a reason to choose a
  lesser design or to drop what the design is for. What the org
  publishes to an outside standard is judged by that standard, not by
  whether anything of the org's reads it.
- A class is removed by changing the shape that produces it. A rule or
  test that detects instances is a guard: it manages the class, and is
  flagged as one. A guard on a guard is never decided: a check whose
  subject is another check (that a guard is still wired in, a name has
  not drifted, a test still runs) means the first mechanism can fail
  silently, so reshape it until it cannot. Not guards on guards: a
  guard's own tests (a row per branch, planted bad cases asserting the
  message) and independent controls on the same risk.

### 3. Rebuild

Full issue rebuilds, title and body, through the org's mechanism
template (fetch it from the canon; an issue filed through `gh` arrives
blank, so write the sections by hand). Never closing comments as specs.
Issues exist for the work, not the ledger: merge, close or split freely,
each with the reason recorded.

- Search every repository in the org for an existing issue on the same
  thing before creating one; amend it rather than file a second. List
  the open issues by title as well as searching: the search index can
  miss an issue filed the same day. An issue found to repeat another is
  closed as a duplicate of it (`gh issue close <n> --duplicate-of <m>`),
  GitHub's own close reason, which links the two.
- An umbrella is not an issue: a topic whose pieces each need their own
  design becomes the rule or the document, and each piece is its own
  issue. A list issue is not an umbrella: one Decided build applied to
  an enumerated list, taken from a measurement (a debt file's entries, a
  repository list, a run's survivors), with no decision that crosses its
  pieces. The list is its sub-issues and nothing else. The parent's body
  holds the Decided build and no checkbox. Each sub-issue is what one
  lane lands in one pull request: it names its sites and its files,
  each site in exactly one sub-issue. Two sub-issues may name one
  file: a conflict between their pull requests is the orchestrator's
  to measure. It is sized so one lane finishes it and grouped by
  shared shape or file region. The triage pass files the sub-issues
  with the parent and attaches each (`gh issue edit <n> --parent
  <m>`). The parent's Done when is the end state: every sub-issue is
  closed, and the measurement the list came from is empty.
  A piece that needs its own design is a sub-issue all the same, with
  its own Decided build. A list issue belongs to an orchestrator, not
  one session. Step 4's lists are the same shape. A list issue filed
  before 2026-12-27 keeps the form it was filed in until it closes.
- An issue whose body has been overruled by its own comments is rebuilt,
  body and title, so the body is the whole truth; a session never has to
  read a thread to find the design.
- A work order's body is the spec and not a log, because a lane builds
  from the body alone. It holds the defect, with the one measurement
  that shows it and the one that shows its cost, each with its command;
  the decision; and a line for each alternative rejected. It holds no
  commit id, no date of a re-check, and no account of who found or
  corrected what: the failing test in the pull request is the proof.
  Nothing a lane needs is in a comment.
- An issue that waits on a result that does not exist yet (an outside
  project's release, a run still to come) is the other way round. Its
  body is the question, the result that decides it each way, and when
  that result exists. What is measured after it is filed is a dated
  comment. No other brief is touched by this: a brief keeps the shape
  "Briefs" gives it, with what is true today measured in its body.
- What a repository waits on from projects outside the org is one
  issue in that repository, `kind: upstream`, and never an issue for
  each wait. It holds each tool pinned to a commit no release holds,
  with the steps back to a release, and a row for each fault or lack
  that is worked round: the upstream report, what is wrong or missing,
  what is done meanwhile, what can go. It is linked as blocked by each
  upstream report a row names: the report itself, never an issue of the
  org's. A row stays while no version the repository pins holds the
  correction, whether the report is open or closed. Once a release
  holds it, the triage pass files the work order, which a lane takes:
  the pin moved by hand where no update has brought it, and whatever
  the correction removes. The row and its link go when the pinned
  version holds it: the issue keeps no list of what was adopted. A wait
  that carries a build of its own is its sub-issue. The issue stays
  open.
- A brief is never rebuilt into its answer. Its body stays the question
  record, and the work orders cite it.
- Defect: says what it costs if left, measured, and names its cause.
- Decided build: a dated decision; alternatives explicitly rejected in
  the text, marked "recorded so it is not re-proposed". Design
  conditions that keep a lane honest (the stranger test) live here.
- Decided build, where the design sets a rule that applies beyond its
  issue (how code is written, in any repository): it names the edit to
  `CONTRIBUTING.md`'s Code standard, and the pull request that builds
  the design makes that edit. A general ruling never stays only in an
  issue.
- Decided build names the class, not only the measured sites, and any
  shared helper the fix needs (a reader, a comparator, a fixture). The
  first lane builds that helper, and every later one uses it.
- Decided build, one line headed "What this adds": each tool, pin, gate
  task, tree-wide rule or exception the design brings, or "nothing". No
  gate seconds and no timing estimate. The orchestrator holds the pull
  request to that line.
- Done when: every bullet is a measurement (a run, a fixture in the
  suite, an exit code), never a claim. Done when proves what the fix
  changed: changed behaviour by a test of it, changed content by the
  diff. A dispatched run counts unless the schedule itself is what is
  being proven. An unmeasurable condition stays in Decided build; the
  issue closes without it.
- Done when is met by the pull request's own CI wherever it can reach:
  its tests, its fixtures. Where it cannot reach a proof, first ask why,
  and make it reach where possible (a push-only job that could also run
  in the merge queue).
- A proof that would be a log read after merge is instead an assertion
  the mechanism makes, so a green run is the proof and a wrong one goes
  red. Done when is the test showing that assertion fails on the bad
  case. A release, a tag, a Renovate bump, a lab run or another
  repository's run is never a Done-when bullet: each later runs the
  assertion for free, and a red one is a new issue.
- A run in this repository that exists only after merge (a push-only
  job, a dispatched audit, a scheduled workflow run by dispatch, an
  audit going green after an owner step) is a Done-when bullet only
  where the run itself is the deliverable: the orchestrator reads it,
  and the issue closes then. Any other is named in Decided build as
  the run the lane dispatches after merge. Nobody waits for it, the
  issue closes on the merge, and a red one is a new issue.
- Every proof line is runnable when it is written: it names the command
  or the run that produces it. A proof that waits on a figure nobody
  prints, or a mechanism nobody has adopted, is not proof; it is missing
  work, filed or designed in.
- A defect issue's Done when always carries "a test that fails before
  the fix and passes after, named here", or names the file the logic
  lives in when no test can reach it.
- Proof route, named per issue: its own CI and tests (the default); a
  post-merge run in this repository, where the run is the deliverable
  (above); a change to a consumer's own file is that repository's own
  pull request, proven by its CI. A lab release is never a step or a
  gate: cut one only when the change is specific to a class the canon
  does not ship, as an exercise, not a proof.
- Owner steps (release merges, settings writes, web forms) are listed
  apart from the session's work, each with its exact command or click,
  so a cold session does not stall on a refusal.
- Sequencing: a block is one of three, and says which in the
  orchestrator brief's words ("Blocks"). `Builds on X`: X is open work
  in the same repository that the issue needs. Sharing a file, a
  function or a heading with X is not a need: only the same lines
  conflict, and the orchestrator measures that when a lane sends its
  branch. Its
  lane starts with the batch, branches from X's branch, and is
  stacked on it while X is open. `Starts after X`: said of a batch
  alone, which is not pasted until X is on main. `Holds for X`: X is
  outside the batch's reach, and the lane starts, prepares and holds.
  "Blocked by X" with none of the three says nothing. Each block is
  recorded on the issue as a blocked-by link (`gh issue edit <n>
  --add-blocked-by <m>`), across repositories as within one. An issue
  blocked on a project outside the org wears `kind: upstream` as its
  only `kind:` label, and is linked as blocked by the upstream report
  itself. No title prefix and no other label says either.
- A block is a fact about the work. Never write "the owner schedules
  this" or "on hold" unless the owner said so about that specific issue;
  his order of attention is not a block.
- An issue in a public repository carries no detail of a private one: no
  counts, findings or file contents. Point at the private repository's
  own issue.

### 4. Cross-repository consequences

There is no proof ledger.

- A change a consumer needs in its own files is that repository's own
  issue (one list issue for work fanned across repositories),
  proven by its own pull request.
- One repository's half of another's change is a sub-issue of that
  change's own issue, filed in the repository that makes its half and
  closed by the pull request that moves the pin. Where a change fans
  across repositories, its parent is one work order in the repository
  the change comes from, which holds the decision and closes with the
  last sub-issue. No repository keeps a standing issue for another's
  changes. The sub-issue's body is its spec.
- Upstream issues close on their own merged work; a consumer that goes
  red is a new issue, never a reopen.

### 5. Batches

When the owner asks for it, give the batches, each as one fenced block
he pastes to an orchestrator: a filled-in Goal, which opens the block,
a filled-in Lanes section, where its forks go, and last the line that
names the orchestrator brief, word for word as that brief gives it:
"You must read the canon's orchestrator brief in full, every section
and every line, before anything else, and run this batch by it and by
nothing else." Nothing else is in the block.

The blocks are text for the owner, and he starts every orchestrator
himself, in a session of his own. You start no session for a batch:
not an orchestrator, not a lane, and you do not offer to. "Give me
the cards", "the orch cards" and "the batches" all ask for these
blocks and nothing else.

Around the blocks, so that he can find the one to paste and knows
whether it can start: first, one table of every batch, with its
number, a name of a few words, its issues, and its state (running, can
start now, or what it waits on). Then, above each block and outside
it, a heading "Batch N" with that name, and under it one line: that it
can start now, or what it waits on, and which of its lanes hold for
what. A batch that is already running gets no block.

- One batch is one goal: a sentence saying what is true when it is done,
  and how that is measured. An issue that does not serve the goal is in
  another batch, however ready it is.
- A batch has six lanes at most, so that one orchestrator can read
  every diff in it; what an orchestrator meets past six is the next
  batch's.
- Before the batches are cut, name every shared piece: a helper, a
  generator, a reader or a fixture that more than one issue would
  build or use. Each is a sub-issue of its own, with its own lane, and
  is built first: in a batch that lands before the batches that use
  it, or, where one batch holds them all, as the lane the others build
  on. A shared piece found by the lanes, mid-batch, is the sign that
  this step was skipped.
- Two batches run at the same time only where neither uses a piece
  the other builds, and no issue of one names a site in a function an
  issue of the other names (in a file that has no functions, the same
  block). One that uses a piece another builds `starts after` it: its
  heading line says so, and it is pasted when that work is on main.
  Issues whose sites share a function are one batch; past six lanes,
  the rest is the next batch, which `starts after` it. Two that edit
  the same file in different functions run side by side.
  Orchestrators do not message each other, so
  no stack crosses two batches: of two pull requests from two batches
  that conflict all the same, the one that lands second rebases onto
  main (the orchestrator brief, "Stacks").
- Lanes: one lane per issue. A list issue's lanes are its sub-issues,
  one lane each, and its end-state Done when is the batch's Goal. A list
  issue that still carries checkboxes is cut into slices, one lane a
  slice, each naming its boxes, each box in exactly one slice.
- Every lane of the batch is listed, one line each, because every lane
  starts on the orchestrator's first turn. The line is its issue; its
  block, where it is not `builds on main`: `builds on` another lane's
  branch or `holds for` what is outside the batch; an effort level
  only where it warrants more than the default, with the reason; and
  each owner click it waits on. Nothing else is on the line: no files
  and no shared pieces. Those rows are the orchestrator's, made in
  its plan from the issues, and a file list here is its work done
  twice. The session queues its own pull request where a merge queue
  exists.
- A batch that takes over pull requests already open names each lane's
  pull request and branch, and says which of them, and which layers
  above them, are armed or queued: its orchestrator takes those arms
  off before anything else. Whoever closes the sessions that armed
  them takes the arms off first.
- List what is deliberately in no batch, with the reason.
- Every block names you: its Lanes section says forks go to the triage
  session and gives your session id, the one the app reports for this
  session and an orchestrator messages. The id in a transcript's path
  is not it. A block from a session that will not stay open says that
  no triage session is open, and names none.
- An orchestrator messages you for two things alone (the orchestrator
  brief, "Messages"): a fork that stops a lane, and a filed defect that
  cannot wait for the next pass. You answer by amending the issue, and
  send back one line that names it. No thanks, no status, and nothing
  passed on to another orchestrator. A correction that changes no
  decision is neither sent nor written.
- To the owner you report what needs him and what you filed, a line
  each. A fork you settled is not reported.
- A second fork from the cause of the first means the design is wrong:
  rebuild the part the two share, with its lane parked, and do not
  patch it again. A second fork that is an unrelated fact is amended as
  the first was, and on a list issue a fork belongs to its sub-issue.

## The bar for each rebuilt issue

A cold session must be able to execute it end to end with zero decisions
left: every fork it could meet is either decided in the text or
pre-authorised with its one permitted response. It knows it is done by
running the Done when, not by judging it.

The Done when proves behaviour. The form of the code is held by
`CONTRIBUTING.md`'s Code standard, which no Done when measures: the work
is done when both hold, and a green Done when in a form the standard
refuses is not done.
