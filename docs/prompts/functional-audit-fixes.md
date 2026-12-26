# Fix the three open MB85RC functional audit findings

Implement, test, review, commit and push all three corrections in one session
on the existing branch. Work through verification without stopping after a plan.
Use the [reviewed audit](../functional-audit-2026-12-25.md) at `1e9e21c` as
the starting evidence. Only findings 1, 2 and 3 are in scope. Leave the 12
historical items closed. Preserve the audit as a record of what was tested.

## Start with the repository

1. Read [AGENTS.md](../../AGENTS.md), any applicable nested instructions,
   [CONTRIBUTING.md](../../CONTRIBUTING.md#validation), the
   [CI workflow](../../.github/workflows/ci.yml), `platformio.ini` and the
   [release checklist](../RELEASE_CHECKLIST.md). Follow the current repository
   rules, hooks, pins, test registration and attribution policy.
2. Before editing, fetch, inspect `git status --short --branch`, `git branch -vv`
   and the upstream difference. Fast-forward only when safe. Record the starting
   SHA and pre-existing staged and unstaged changes. Stay on this branch with
   one shared worktree. Preserve unrelated edits and staging. Never stash,
   discard, overwrite or commit someone else's work. Never force-push.
3. Recheck each finding at the actual tip. Trace the contract, implementation,
   callers and tests. If an issue is already fixed, show the passing regression
   and avoid reapplying the change. Continue with the remaining work.
4. Keep public C++ signatures, configuration layout, status values, ownership
   and transport contracts stable. Keep the core framework-independent,
   allocation-free in steady state and free of delays, retries and hidden I/O.
   No release, tag, version bump, hardware access or destructive fixture runs.

## Delegate and coordinate

Spawn subagents with the relevant repository instructions and the acceptance
criteria below. Give each a specific file boundary. Use these assignments.

- **Lead** owns `src/MB85RC.cpp`, `include/MB85RC/`, `test/test_basic.cpp`,
  shared documentation, changelog, integration, PlatformIO and all Git mutations.
  Implement finding 3 first, then the core and native tests for finding 1.
- **HIL subagent** owns `tools/hil_runner.py` and `tools/test_hil_runner.py`
  for finding 2. Run the device-free Python checks. Work in parallel with the
  lead on finding 3.
- **ESP-IDF subagent** owns `examples/espidf_basic/main/main.cpp`, the wait
  helper in `examples/common/DiagnosticCore.h` and the corresponding
  `tools/check_idf_example_contract.py` check for finding 1. Agree on the
  helper interface and fake-clock cases with the lead before editing. The
  lead registers and runs the C++ tests. During finding 3, plan and review
  only. Begin editing when the lead starts finding 1.
- **Independent reviewer** starts after integration. Spawn a fresh read-only
  subagent to challenge all three changes and the tests against the original
  findings. Ask for concrete counterexamples, file and line evidence, impact
  and uncovered cases. Do not have an implementer approve its own changes.

Subagents must not create branches or worktrees, stage, commit, push or dispatch
CI. Have each return its files, evidence, checks, failures and remaining risks.
Serialize shared build output. If slots are limited, sequence the roles. The
lead inspects every diff and owns the final verdict.

For each defect, first add a regression and demonstrate the original failure
on the unchanged affected code. Then apply the smallest fix and rerun it.
Register native Unity tests with `RUN_TEST` in `test/test_basic.cpp`. Extend
existing fakes and use deterministic clocks. Preserve coverage when correcting
tests that encode the old behavior.

## Finding 3 — Preserve the binding when the input aliases the stored config

Read `MB85RC::bind`, `begin`, `end`, `getConfig()` and the lifetime contract in
`include/MB85RC/Config.h`. The current `bind(const Config&)` validates the input,
clears `_config` and copies from the now-cleared reference.

- Remove the redundant clear in `bind()` if assignment covers the full object,
  or take a value snapshot before mutation and use it consistently. Keep the
  clear in `end()`. Preserve validation and busy checks before state changes.
  Do not short-circuit a self-bind. Successful rebinding must still reset cached
  health, identity, modes, pointer and transfer state as documented.
- In separate cases bind a fake MB85RC64TA at `0x52` with working write,
  write-read and matching Device ID callbacks, context pointers, clock and
  non-default settings. Save an independent expected value. Call the exact
  expressions `dev.bind(dev.getConfig())` and `dev.begin(dev.getConfig())`.
  A copy created at the call site would hide the defect. Confirm the old
  `bind()` returns `OK` with address `0x50` and null callbacks while the old
  `begin()` returns `UNSUPPORTED` on this fixture.
- Require `OK` for both. Assert zero bus calls for `bind()`, one identity
  transaction for `begin()`, all configuration fields preserved individually
  and subsequent reads and writes reaching the original callbacks at `0x52`.
  Compare against separate-copy controls. Avoid byte comparisons of padding.
- Cover fixed MB85RC16V at `0x50` with its one-byte presence check and `AUTO`
  with explicit identification after passive binding. Recheck invalid input,
  active transfer and unconsumed result rejection. A later identity failure
  must leave the accepted passive binding installed.

## Finding 2 — Enforce the serial response deadline

Trace `SerialSession.read_until_prompt()`, `command()`, `wait_for_prompt()`,
`classify()`, `run_steps()`, `run_soak()` and the boot and final steps in `main()`.

- Start one monotonic response deadline after a successful write using the
  step override or default. Keep the separate write timeout and total
  `elapsed_s` telemetry. Never restart the budget for a new chunk.
- Recheck the remaining time after querying `in_waiting`. Skip reads once
  exhausted. Cap each blocking read at the smaller of the original serial
  timeout and remaining budget. Restore the original timeout on every exit,
  including exceptions. Timestamp read completion immediately on return,
  before decoding, transcript writes or classification.
- Keep prompt validity separate from timeliness. For an otherwise valid
  response with a unique late prompt, require `prompt_detected=True`,
  `completed_within_deadline=False` and a deadline `FAIL`. Preserve existing
  failure diagnostics and record received text exactly once. A backend can
  overrun a requested timeout, so the post-read check is essential.
- Keep missing or duplicate prompts, target resets, short writes and serial
  errors failing closed. A late boot prompt must not authorize a command.
  After a response timeout send no follow-up, sync, soak or final commands.
  Preserve normal final diagnostics on unrelated, fully framed responses.

Use the real HIL-009 `probe` step, a fake monotonic clock and a port with a
mutable timeout. With a 100 ms response budget, deliver `Status: OK`, a newline
and `>` by 80 ms. Vary only the final space. Exercise the capture and runner,
including an overshooting fake that returns despite the shortened timeout.

| Case | Expected evidence |
| --- | --- |
| Space at 90 ms | Both flags true and PASS |
| Space at exactly 100 ms | Accept a read completed at the deadline. Start no new read then. |
| Space at 120 ms | Final read requested at most 20 ms, prompt seen, deadline false, FAIL |
| Missing space | No valid prompt, FAIL, no later command |
| 40 ms write then 90 ms response | PASS despite 130 ms total elapsed time |
| On-time final read, slow transcript processing | PASS based on the read timestamp |

Allow for floating-point rounding when asserting the requested 20 ms cap in
the test. Do not add a grace period to the actual deadline. Check timeout
restoration on success, expiry and error. Verify boot, functional
and soak paths cannot turn a late prompt into success. Keep the existing
payload, reset, transcript and strict qualification checks intact.

## Finding 1 — Make wake recovery conservative in the core and native CLI

Read `wake()`, `sleepRecoveryUs()`, `_advanceWakeState()`,
`_ensureAwakeForI2c()`, `deadlineReached()` and the public Sleep comments.
The [MB85RC64TA datasheet](../reference-pdfs/MB85RC64TA-DS5v1-E.pdf)
DS501-00044-5v1-E, p. 11 and the p. 18 `tREC` row specify recovery from the
ninth rising edge with a 400 µs maximum. Host tests measure simulated time
after the callback. Keep the application's obligation to wait.

- Sample `nowMs` after the successful wake stimulus. For a truncating 1 ms
  clock use `(uint32_t(sleepRecoveryUs()) + 999u) / 1000u + 1u` milliseconds
  to include the lost fractional millisecond. Use the effective recovery
  value, including the variant fallback for zero. Keep the 400 µs device
  value unchanged. Reconcile `cmd::SLEEP_RECOVERY_MS`, its comment and callers
  with the 2 ms default gate. Apply the extra margin exactly once.
- Preserve unsigned deadline addition and rollover-safe comparison. A zero
  deadline is valid while `WAKING`. Keep immediate `AWAKE` without a hook,
  already-awake no-op behavior and bus-silent `tick()`. A failed
  `WAKE_FROM_SLEEP` attempt must leave `UNKNOWN`. Preserve existing preflight
  rejection behavior. Update the old one-tick expectation in
  `test_sleep_wake_deadline_handles_uint32_clock_wrap_without_io_wait`.
  Review all `SLEEP_RECOVERY_MS` uses, including staged requests and tests
  for reset paths that issue a raw wake separately.
- Exercise MB85RC64TA, MB85RC512T and MB85RC1MT with a fake clock truncating
  microseconds. Use fresh cases with and without explicit `tick()`. Assert
  `BUSY` with `BusyDetail::WAKING`, no bus traffic or health changes before
  expiry, then `AWAKE` and exactly one successful addressed read at expiry.
  Check the reported deadline and ensure Device ID and staged access cannot
  bypass the gate.

| Wake sample | Effective recovery | Still blocked | First allowed |
| --- | ---: | --- | --- |
| 10,999 µs | 400 µs | 11,000 and 11,999 µs | 12,000 µs |
| 10,999 µs | 1,500 µs | 12,000 and 12,999 µs | 13,000 µs |
| `UINT32_MAX` ms | 400 µs | 0 ms | 1 ms |
| `UINT32_MAX - 1` ms | 400 µs | `UINT32_MAX` ms | 0 ms |

In the native `handleSleepCommand("sleep wake")` path, allow `recover()` once
only after successful wake, elapsed `sleepRecoveryUs()` and `AWAKE`. Use a
bounded example-side wait with the same `esp_timer_get_time()` clock domain,
refresh `tick()` and recheck both conditions. Surface failure without recovery
if readiness cannot be established. Preserve startup/reset's independent
microsecond wait and Arduino's unsupported-mode behavior.

For the first failing CLI test, either model the current wait sequence with
a fake clock or extract it unchanged into a host-testable helper. Test the
actual helper used by the corrected command before finishing. Simulate 100 Hz
with a first scheduler tick only 1 µs away and a subsequent tick 10,000 µs
later. Assert no premature recovery, exactly one recovery when ready and none
on failed wake. Include a longer configured delay. Printing, a zero-tick
conversion and a single scheduler tick cannot guarantee the wait. If the IDF
contract checker requires a superseded `SLEEP_RECOVERY_MS` token, replace that
specific assertion with a check for the actual helper wiring backed by the
behavioral tests. Never satisfy it with a comment or weaken other checks.

## Integrate, audit your own work and verify

- Update affected Doxygen comments, README and [IDF notes](../IDF_PORT.md).
  Add concise fixes under `[Unreleased]` in `CHANGELOG.md`. Keep prompts, audit
  history and raw logs out of maintained documentation and package exports.
- After focused checks pass, the lead stages only the owned hunks, inspects
  `git diff --cached`, runs `git diff --cached --check` and commits and pushes
  each completed fix with its tests and documentation. Aim for three
  conventional `fix:` commits in order 3, 2, 1. Isolate any unrelated staged
  work from each commit and verify it remains staged afterward. Follow
  repository attribution.
- Personally review the complete diff from the recorded starting SHA, including
  local changes. Trace every acceptance case to an executed test. Check for
  missing registration, weakened assertions, accidental API changes, extra
  I/O, clock wrap, timeout leakage and unintended files. Evaluate the independent
  review against the code, fix substantiated defects, rerun affected checks
  and repeat the review until the scoped issues are resolved or explicitly
  blocked.

Run the current repository validation from the root. On Windows use only
`.\scripts\pio.cmd` for PlatformIO. If it cannot find the managed Core, stop
and report it as required by AGENTS.md. Never install another Core. Check
each exit code and retain actual results.

```powershell
python scripts/generate_version.py check
python tools/check_metadata_consistency.py
python tools/check_core_timing_guard.py
python tools/hil_runner.py --parser-self-test
python tools/test_hil_runner.py
python tools/test_hil_health_snapshot.py
python tools/check_cli_contract.py
python tools/check_idf_example_contract.py
.\scripts\pio.cmd test -e native
.\scripts\pio.cmd run -e esp32s3dev
.\scripts\pio.cmd run -e esp32s2dev
.\scripts\pio.cmd run -e esp32s3dev_legacy_54
New-Item -ItemType Directory -Force .pio/doxygen, .pio/package-validation | Out-Null
doxygen Doxyfile
.\scripts\pio.cmd pkg pack --output .pio/package-validation/MB85RC.tar.gz
python tools/check_package_contents.py .pio/package-validation/MB85RC.tar.gz
```

When `idf.py` is available, protect existing local target settings and run
both native builds. Record unavailable local tooling and verify the CI matrix.

```powershell
idf.py --version
idf.py -C examples/espidf_basic set-target esp32s3 build
idf.py -C examples/espidf_basic set-target esp32s2 build
```

This implementation spans the driver, example and tooling. Verify the existing
CI workflow for the exact final pushed SHA. Reuse an automatic run, dispatch
only if needed, and wait for terminal results. Check all jobs including both
IDF versions and targets. Diagnose failures at their cause, push tested
corrections and verify the new SHA. Never relax checks or alter triggers.
Confirm local HEAD, upstream and the remote branch agree.

Finish with one row per finding showing the reproduced failure, fix, regression
evidence and commit. Report the self-audit and independent review outcomes,
test counts, build and package results, final SHA, CI run link and conclusion,
upstream status, remaining risks and anything failed, blocked or skipped.
Distinguish host evidence from hardware qualification.
