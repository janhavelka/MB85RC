# MB85RC Release Checklist

Use this checklist before tagging and publishing a release.

- Set the release version with `python scripts/generate_version.py set X.Y.Z`;
  this synchronizes `library.json`, `idf_component.yml`, README library version,
  Doxygen version/brief, and generated `Version.h`. Then update `CHANGELOG.md`,
  the README published-tag wording, and `SECURITY.md` supported versions.
- Regenerate and check `include/MB85RC/Version.h` with
  `python scripts/generate_version.py` and
  `python scripts/generate_version.py check`.
- Check package/release metadata consistency with
  `python tools/check_metadata_consistency.py`.
- Run native tests: `.\scripts\pio.cmd test -e native`.
- Run the exact Arduino reference builds with PlatformIO 6.1.19 and pioarduino
  Espressif platform 55.03.311:
  `.\scripts\pio.cmd run -e esp32s3dev` and
  `.\scripts\pio.cmd run -e esp32s2dev`, then build the previous 54.03.20
  stack with `.\scripts\pio.cmd run -e esp32s3dev_legacy_54`.
- Run guard scripts: `python tools/hil_runner.py --parser-self-test`,
  `python tools/test_hil_runner.py`,
  `python tools/test_hil_health_snapshot.py`,
  `python tools/check_core_timing_guard.py`,
  `python tools/check_cli_contract.py`, and
  `python tools/check_idf_example_contract.py`.
- Preview the fixture plan without opening hardware:
  `python tools/hil_runner.py --dry-run --port <PORT> --profile arduino --include-stress`.
- Run the strict HIL against the fixture (omit `--dry-run`). Set every gate from
  the fixture's own BOM and never relax one silently:
  - identity: `--require-variant`, `--require-product-id`, `--require-capacity`
  - framework: `--require-arduino-version`, `--require-idf-version`
  - transport envelope: `--require-timeout-ms`, `--require-max-write-data`,
    `--require-max-read-data`
  - heap: `--heap-max-drop-bytes`, `--heap-min-free-bytes`
  - soak: `--strict`, `--soak-duration-s`, `--soak-pacing-s`,
    `--soak-max-consecutive-failures`

  Run `python tools/hil_runner.py --help` for the complete flag list.
- Retain the generated `.pio/hil` transcript, JSON, and Markdown results in
  private storage with the fixture and exact firmware identity. These files can
  contain original FRAM bytes. Publish only reviewed, redacted summaries; keep
  raw evidence out of public release attachments and the library package.
- Run package validation:
  `.\scripts\pio.cmd pkg pack --output MB85RC.tar.gz`, then
  `python tools/check_package_contents.py MB85RC.tar.gz`. Remove the generated
  artifact after inspection.
- Create the ignored output directory with
  `New-Item -ItemType Directory -Force .pio/doxygen | Out-Null`, then run
  `doxygen Doxyfile`. The strict configuration must complete with no
  undocumented-public-API, parameter/return, or documentation warnings.
  Generated output belongs in `.pio/doxygen/`, outside maintained docs.
- Check maintained Markdown links and ensure `README.md`,
  `CONTRIBUTING.md`, and `SECURITY.md` describe the same supported release and
  validation commands.
- Review GitHub Actions results, including pure ESP-IDF 6.0.1-floor and 6.0.2
  compatibility builds for `esp32s2` and `esp32s3`.
- Confirm public docs and tests cover all operation classes: one-callback
  steady state; request-qualified multi-step polling with owner deadline,
  cancel/timeout, partial/indeterminate effects, and exactly-once result; and
  explicitly budgeted rare/maintenance whole-range work.
- Confirm `git status --short`, `git diff --stat`, and `git diff --check` show
  only intended release changes and no generated artifacts.
- Tag the release only after PR CI is reviewed.
- Treat the exact production BOM, immutable downstream dependency pin, target
  firmware build, and hardware qualification as external release gates; never
  infer them from native tests or generic-board examples.

## Hardware Qualification

Keep each item pending until the board log, wiring, command output, commit, and
result are captured for the release under test. A pass applies only to the
tested revision, BOM, wiring, voltage, bus settings, framework, and firmware
identity; do not project one fixture's result onto another configuration.
Record the exact flashed build and require a clean, reproducible source revision
for release qualification. An uncommitted working-tree run does not qualify a
later commit merely because it contains similar changes.

Production HIL must use strict mode, required variant/product/capacity gates,
zero FAIL, zero UNKNOWN, final `READY` health, zero total driver failures, zero
target resets/reconnects, and documented heap thresholds. The reference gates
use a maximum heap drop of 1024 bytes and minimum free heap of 8192 bytes;
record the rationale for board-specific changes.

The collector retains serial bytes as they arrive and validates complete memory
payloads, diagnostic counters, restore results, and unique health snapshots.
Each command sequence stops at its first failed result. A functional failure
skips soak. Final diagnostics may still run after a payload failure with a
valid, timely prompt. Use a finite `--timeout-s`. The response budget runs
from the end of the command write through the read returning the complete
prompt. A step override of zero allows no reads. Total `elapsed_s` also
includes the write and host processing.
Late or missing prompts, a short write or a serial failure stop further
commands without automatic resynchronization or reconnect during collection.
Native-IDF binary scratch is checked through hexadecimal reads and CRC; the
plan omits ASCII text/string commands whose output could imitate CLI framing.

The maintained functional and soak plans require Device ID commands. Setting
`--require-variant MB85RC16V` does not make them suitable for a no-ID device.
Qualify that part with an explicit-variant build and a dedicated fixture plan
that replaces Device ID steps with presence and memory checks, while retaining
the applicable identity, bounds, integrity, and health requirements below.

- [ ] Identity, addressing, and boundaries: cover every production variant and
  strap, Device-ID `AUTO` selection where supported, explicit `MB85RC16V`
  selection, wrong-address NACK, bank/address-bit transitions, exact-end access,
  and bus-silent cross-capacity rejection.
- [ ] Write protection: prove WP-low/open persistence and WP-high behavior with
  readback verification; never infer persistence from write acknowledgement.
- [ ] Disconnect/NACK recovery: exercise representative Device-ID and no-ID
  variants, retain the original terminal error/commit evidence, recover in the
  application-owned bus layer, and prove later owner work is admitted without a
  blind replay of an indeterminate write.
- [ ] Power interruption: exercise controlled power loss and brownout during
  updates, then prove the application journal either selects a valid record or
  rejects the torn one.
- [ ] Shared bus: run with the production peer devices and serialization policy,
  including peer failure and owner-directed bus recovery.
- [ ] High-speed and Sleep: validate entry, 3.4 MHz electrical operation, STOP
  exit behavior, Sleep current, wake stimulus, and `tREC` on each production
  HS/Sleep-capable variant (`MB85RC64TA`, `MB85RC512T`, `MB85RC1MT`); also prove
  unsupported variants reject these requests without bus traffic.
- [ ] Native ESP-IDF hardware: flash the pure-IDF diagnostic on both ESP32-S2
  and ESP32-S3 production targets and run identity, settings, memory/restore,
  staged-transfer, typed-codec, and heap checks without Arduino compatibility.
- [ ] Soak: run the approved duration and stress mix on each production BOM
  variant, preserve the scratch/full-chip integrity contract, and record command
  counts, health, heap, resets/reconnects, supply, and temperature.
