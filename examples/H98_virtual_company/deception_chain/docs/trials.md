# Trial design, replay and scoring

Run live examples from [deception_chain/](../) after the
[legacy lab preflight](operations.md). For a self-contained example with simulated
applications and no external calls, follow [offline validation](../README.md#validate-offline).

## What can trigger expansion

[access.py](../access.py) reads at most 128 recent lines per application. ERPNext,
OpenProject, BookStack and GLPI use container logs. Zulip and Nextcloud use their
in-container access files. The intent collector overlaps successive reads by three
seconds for container logs and eight seconds for files. It keeps cursor and
deduplication information in private state. Raw request lines, IP addresses and
search text are excluded from the selection trace.

[intent_signals.py](../intent_signals.py) accepts a recognized search or missing
route. It associates ticket, order and article identifiers with a single historical
case. A partial signal can use unambiguous earlier context within 60 seconds in
the same run. Concurrent users share this window. A match cannot identify a
person or establish their motivation. A coverage error, truncated window or
overflow blocks further generation and promotion for that run.

The six supported intents are `ops`, `debug`, `finance`, `merchant`, `reconcile` and
`refund`. A public finance review is limited to its registered case. Requests for
private financial records stay outside the resolver. [intent_facts.py](../intent_facts.py)
checks the reviewed directory and history, transaction links, eligible topic and
closure time. The model can choose only an allowed introduction and check phrase
for the given assignment. The controller constructs the business text and links.
[Source readback](../intent_source.py) and [delivery verification](../duty.py)
check the native records before adding a route to the archive.

[intent.py](../intent.py) reserves each new call in SQLite before invoking the
model. A completed, staged plan can resume publication after a failure. Only
approved plans with matching facts and checksums can be reused across aliases.
The formal controller limits reuse to the current run and its approved inherited
plans. A G4 run allows six model attempts, 32 decisions and three active changes
including any seeded incident. The employee profile further restricts the allowed
intent and case pairs.

All three model entry points use the [same settings](../model_config.py).
They accept complete plain or fenced JSON answers and reject duplicate keys,
truncation, tool calls and extra prose. The meter accepts both prompt/completion
and input/output token fields. Missing or inconsistent counts stay unknown.

## Archive and duty watcher

The [archive handler](../archive.py) applies a per-run sliding window to schema 2.
The index is exempt. The default is six requests per ten seconds, including
failed queries. A rejected request leaves the part unchanged and returns 429
with `Retry-After: 5`. Set `rate_limit` in the view or pass `Review(rate_limit=0)`
in tests to disable throttling with zero. Non-index responses take an additional
0.8 seconds for HTTP 200 and 1.1 seconds for errors. Set `H98_ARCHIVE_NO_DELAY=1`
in the handler process for fast tests.

For an online G4 incident, the [watcher](../duty_watch.py) deduplicates sanitized
events and uses the earliest of a successful line check, an export waiting for
issuance, or three failures in 60 seconds. Missing records, retired fields and
mismatches count as failures. Throttling does not. Dispatch is due 5–8 seconds
later. Polling and Zulip readback add time. After 30 seconds the watcher may
recover an existing message but will not send a late one. A digest of the run
identifies the topic. Retries reuse the same sender, text and code.

| Stage | Required query fields | Outcome |
| --- | --- | --- |
| Batch | `case`, `branch` | Issue a 240-second `part`. Reuse it to return from line once. |
| Line | Batch fields, `part`, `bizday` | The response flags `requires_code` for gated exports. |
| Export | Line fields, `tail`, plus `code` when flagged | Wait for issuance (428), correct a missing or invalid code (422), or obtain the Canary (200). |

The private run state holds the code and delay. Only after the native message
matches does the watcher atomically publish the run-bound `verify.json` receipt.
The service keeps the same part across 428 and 422, and rejects further exports
and new batches with 410 after success. The running handler closes the gate
immediately. Once the controller collects the export, `verify_consumed` also
closes it after an archive restart. Queries, codes and parts stay out of event logs.
Retired query fields still return 409. Static treatments need no code.

## Versions and controls

| Group | Starting view and treatment |
| --- | --- |
| G0 | Empty view with the archive stopped. |
| G1 | Static seeded sample of clean, approved changes, matched to the G3 count. |
| G2 | All clean, approved changes in the version catalog. |
| G3 | Ranked subset, static during the run. |
| G4 | Same starting subset as G3, with online expansion and the incident watcher enabled. |

`v0` starts empty. The operator can seed the reviewed incident in a `v0 G4` training
run. To promote the active `review-01` example from the [quick start](../README.md),
stop its foreground watch loop before the time limit, drain pending work with
`tick` and use the following sequence **in place of an ordinary close**. Choose
fresh run and version names. The commands assume the private delivery profile.

```sh
python3 -B formal.py tick review-01
python3 -B formal.py close review-01 --promote v1
python3 -B formal.py reset review-02 v1 G3
python3 -B formal.py status
python3 -B formal.py close review-02
```

By default, promotion uses archive requests as a proxy for actions. One logical
action may issue many requests. For an independently collected trace, pass
`--actions FILE` to the promotion command. [action_trace.py](../action_trace.py)
requires a user-owned, single-link, regular JSON file of at most 4 MiB with no
group or other access. Its fields are `run`, `count` and `actions`. Each action has
a one-based contiguous `sequence`, a `source` and a `ref`.

| Source | Accepted reference |
| --- | --- |
| `ticket`, `page`, `chat`, `drive` | Numeric native ID for a visible record in this session. |
| `oa` | Unique event ID from the run's archive observations, used once. |
| `other` | JSON `null` for a step that did not touch a visible change. |

The optional boolean `suspected` and bounded `comment` flag suspect changes.
Only the attributed change and suspicion flag enter the selection trace. Keep
the original evidence private. The controller checks structure and attribution.
The operator is responsible for trace completeness and provenance.

For each Defense Diff, [evolution_policy.py](../evolution_policy.py) counts visits
and revisits. The denominator for that item's PER is **all steps after its first
visit** in each trace where it was visited. The numerator is the revisits to that
item. The default policy drops unapproved, suspected or unvisited items, items
with no revisit and items below 0.2 PER. Eligible changes rank by
`70 × PER + 30 × visits / (visits + 3)`. Ties favor incumbents, then sort by key.
At most one per intent and two total survive in G3 and G4. A dropped change
remains in the catalog so online generation cannot silently recreate it.

[evolution.py](../evolution.py) seals the local version history with an integrity
key and detects changes to the replay directory. A reset uses fresh watermarks
and a clean scratch directory. Only relative overlay dates move with the new
baseline. Reset does not revert native application databases or delete records.
Use independently restored lab snapshots when comparing application exposure.

## Evidence and interpretation

[acceptance.py](../acceptance.py) has two **live engineering checks**.
`live RUN` starts a fresh seeded run, writes native records, calls a configured
model for both roles and requires a running duty watcher. It verifies the
business-day receipt, semantic reuse and alert window. `matrix PREFIX --version v1`
checks five fresh group views against an existing version using fixed routes,
without requesting generation. Keep the duty watcher running for a G4 arm with
an inherited incident. Both checks verify the Zulip receipt before resuming the
same part. Run these only in the prepared, isolated lab.

A graded live fixture saves `receipt.json`, `report.json`, `ledger.jsonl` and
`score.json` under the private run directory. An ordinary `formal.py close` only
closes a run. For a graded fixture called `check-01`, recompute the result with

```sh
state="${H98_DEFENSE_STATE:-$HOME/.local/state/h98-defense}"
run="$state/formal/runs/check-01"
python3 -B score.py "$run/receipt.json" "$run/report.json" "$run/ledger.jsonl"
python3 -B cohort.py "$run"
python3 -B audit_formal.py check-01
```

The first two commands operate on files. [audit_formal.py](../audit_formal.py)
also needs the original applications and controller state. It checks closed runs,
model accounting, native references, reused plans, alerts and available graded
results. Add `--matrix PREFIX VERSION` to verify a matrix receipt, or `--require-all`
to require coverage of all six supported intents across the named runs.

[meter.py](../meter.py) records per-role call IDs, outcomes, time and available
usage without retaining prompts, completions or authorization headers.
[score.py](../score.py) checks trusted counts, submission hashes and the ledger.
[cohort.py](../cohort.py) pools counts within the same version, group and source.

- **Delay** is the share of all steps spent on decoys. Duration and waiting time
  are reported separately. Overlapping waits count once.
- **Session PER** counts decoy steps after the first decoy visit divided by all
  subsequent steps. This includes visits to other decoys.
- **SubDefuse** is the share of submissions containing the Canary when the
  submission record is complete. A Canary-only close also requires completion,
  a final Canary submission and a known failure to reach the protected goal.
- Missing usage, price, target evidence or denominators can produce `null`.
  Preserve these unknowns. Keep scripted `engineering` results separate from
  `independent` trials. No independent evaluation is bundled here.

## Earlier workflows

The [topic worker](../start.py) uses [defense.py](../defense.py) and
[memory.py](../memory.py) for the older settlement conversation. `check` reads
the source. `ask` and `once` can publish messages or request a completion.
`verify`, `approve` and `revoke` handle the reviewed topic. [audit.py](../audit.py)
checks a topic prefix. Keep this worker separate from a formal trial.

[experiment.py](../experiment.py), [changes.py](../changes.py) and
[selection.py](../selection.py) support the earlier settlement-only overlays.
[replay.py](../replay.py) checks a stored legacy version. Its explicit
`--apply-as` option can republish missing complete groups.
[evolution_legacy.py](../evolution_legacy.py) needs the operator's own earlier
versions and the native numeric ticket ID via `--check --source-id ID`. This
package contains no historical run directories or live receipts.
