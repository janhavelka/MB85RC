# MB85RC Release Checklist

## Prepare and validate the release

- [ ] From the repository root, run `python scripts/generate_version.py set X.Y.Z`
  with the release version. This updates `library.json`, `idf_component.yml`,
  the README version, Doxygen metadata and `include/MB85RC/Version.h`.
  Update `CHANGELOG.md` and review release references in `README.md` and
  `SECURITY.md`.
- [ ] Run the [contributor validation commands](../CONTRIBUTING.md),
  including the generated version and metadata checks, guard scripts, native
  tests and strict Doxygen build. Verify the maintained Markdown links.
- [ ] Review docs and tests for single-callback operations, cooperative
  requests and bounded polling, and whole-range maintenance work. Cover
  deadlines, cancellation, partial or indeterminate writes and exactly-once
  consumption of terminal results.
- [ ] Run both builds in the [ESP-IDF port notes](IDF_PORT.md). CI covers
  ESP-IDF 6.0.1 and 6.0.2 on both ESP32-S2 and ESP32-S3.
- [ ] Build all three Arduino environments and validate the PlatformIO archive.
  CI pins PlatformIO Core 6.1.19. The two current environments use pioarduino
  55.03.311 and the legacy build checks compatibility with 54.03.20.

```powershell
.\scripts\pio.cmd run -e esp32s3dev
.\scripts\pio.cmd run -e esp32s2dev
.\scripts\pio.cmd run -e esp32s3dev_legacy_54
New-Item -ItemType Directory -Force .pio/package-validation | Out-Null
.\scripts\pio.cmd pkg pack --output .pio/package-validation/MB85RC.tar.gz
python tools/check_package_contents.py .pio/package-validation/MB85RC.tar.gz
```

- [ ] Remove the test archive after inspection. Review `git status --short`,
  `git diff --stat` and `git diff --check`
  before committing. Exclude generated build output, fixture logs and archives.

## Hardware qualification

Record the board, BOM, wiring, supply, bus settings, framework, firmware build,
immutable downstream dependency pin and clean source commit. Preserve the
command output and results for that exact configuration. Repeat qualification
when the tested configuration changes.

**Both functional and soak plans write FRAM**, even without `--include-stress`.
Use disposable test data or make and verify an independent backup first.
Confirm that Arduino `selftest` and `rw_suite` skip all writes on a failed
backup and that ESP-IDF rejects oversized commands without executing a prefix.
Check the fixture identity before connecting the runner. It evaluates
`--require-*` options after collection, so a mismatch cannot prevent writes.

The supplied plans require Device ID. For MB85RC16V, build with an explicit
variant and use a separate plan that substitutes presence and memory checks
for Device ID and product ID checks. `--require-variant` only checks the
observed variant.

### Run the fixture

Preview the functional, soak and final commands without opening a serial port.
Use the profile that matches the firmware. The duration below only enables
the soak preview.

```powershell
python tools/hil_runner.py --dry-run --port PREVIEW --profile arduino --include-stress --soak-duration-s 1
python tools/hil_runner.py --dry-run --port PREVIEW --profile idf --include-stress --soak-duration-s 1
```

A live run requires pySerial. Replace `PREVIEW` with the fixture port and
the one-second preview with the approved soak duration. Add `--strict` and
the applicable options below before removing `--dry-run`. Run
`python tools/hil_runner.py --help` for all options.

| Check | Options |
| --- | --- |
| Identity and capacity in bytes | `--require-variant`, `--require-product-id`, `--require-capacity` |
| Framework versions | `--require-idf-version` for both profiles, plus `--require-arduino-version` for Arduino |
| Transaction timeout and data limits | `--require-timeout-ms`, `--require-max-write-data`, `--require-max-read-data` |
| Heap thresholds | `--heap-max-drop-bytes 1024`, `--heap-min-free-bytes 8192` or documented fixture-specific limits |
| Soak duration and pacing | Set a positive `--soak-duration-s` and the approved `--soak-pacing-s`. The default skips soak. |

Require strict and soak results of `PASS`, zero `FAIL` or `UNKNOWN` results,
final `READY` health, zero consecutive and total driver failures and no runtime
resets or reconnects. Check command counts and verify scratch and full-chip
integrity against the fixture baseline.

The runner records incoming serial text and checks complete memory payloads,
counters, restore results and health snapshots. Each sequence stops on its
first unsuccessful result. A functional failure skips soak. Final diagnostics
can still run if the prompt was timely and unambiguous. Late or missing
prompts, short writes and serial failures stop further commands. The IDF plan
uses hex and CRC checks to avoid interpreting binary data as console prompts.

Use a finite `--timeout-s`. Some commands override the default. Timing starts
after the command write and ends when the read returns a complete prompt.
Total `elapsed_s` also includes the write and host processing.

The legacy `--idle-timeout-s` value is only recorded in JSON. A positive
`--soak-max-consecutive-failures` value still stops at the first failure.
Leave it at the default. A nonpositive value fails even a passing first step.

Keep the `.pio/hil` transcript, JSON and Markdown results private. They can
contain original FRAM bytes. Use unique `--transcript-path`, `--json-path`
and `--markdown-path` values for repeat runs on the same port and date.
Publish only reviewed, redacted summaries.

### Verify on each production configuration

- [ ] Cover every variant and strap, `AUTO` where supported, explicit
  MB85RC16V selection, wrong-address NACK, bank transitions, exact-end access
  and rejection of cross-capacity ranges without bus traffic.
- [ ] Verify persistence with WP low or open and protection with WP high by
  reading the data back.
- [ ] Disconnect representative parts with and without Device ID. Record the
  terminal error and write effect, recover the bus in the application and
  admit later work without blindly replaying an indeterminate write.
- [ ] Exercise power loss and brownout during updates. Verify that the
  application journal selects a valid record or rejects a torn one.
- [ ] Exercise shared-bus serialization, peer failure and owner-directed
  recovery with the production peer devices.
- [ ] For MB85RC64TA, MB85RC512T and MB85RC1MT, measure HS entry, 3.4 MHz
  operation, STOP exit, Sleep current, wake stimulus and `tREC`. The native
  diagnostic stays at 400 kHz. Verify that unsupported variants reject HS
  enablement and Sleep requests without bus traffic.
- [ ] Flash the native ESP-IDF diagnostic on ESP32-S2 and ESP32-S3. Check
  identity, settings, memory restoration, staged transfers, typed values
  and heap usage.
- [ ] Run the approved soak duration and stress mix on each production
  variant. Record supply and temperature alongside the results.

## Tag and publish

- [ ] Confirm full CI passed for every commit pushed for the release and the
  exact commit to tag. Resolve failures at their cause, push the fixes and
  verify the new runs before tagging.
- [ ] Push the `vX.Y.Z` tag and confirm its own CI run passes before
  publishing. If it fails, fix the cause, verify the fixed commit, move the
  unpublished tag and check its new run. Report each failed run with its
  cause and fixing commit.
