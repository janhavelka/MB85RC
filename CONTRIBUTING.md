# Contributing

Thank you for considering contributing to this project!

## Quick Start

1. Fork the repository
2. Create a feature branch: `git checkout -b feature/my-feature`
3. Make your changes
4. Run the relevant validation commands below
5. Commit with a clear message: `git commit -m "feat: add X"`
6. Push and open a Pull Request

## Guidelines

### Code Style

- Follow the existing local formatting and naming style
- Use `constexpr` instead of macros for constants
- Prefer explicit over implicit
- No heap allocations in steady-state library code

### Commits

- Use [Conventional Commits](https://www.conventionalcommits.org/) format:
  - `feat:` new feature
  - `fix:` bug fix
  - `docs:` documentation only
  - `refactor:` code change that neither fixes a bug nor adds a feature
  - `test:` adding or updating tests
  - `chore:` maintenance tasks

### Pull Requests

- Keep PRs focused (one feature/fix per PR)
- Update README, public Doxygen comments, examples, and device references when
  their contracts change
- Add changelog entry under `[Unreleased]`
- Ensure CI passes

### Validation

Run the following checks from a full source checkout. The library archive
omits the test suite, tools, build configuration and vendor PDFs. On Windows,
use `.\scripts\pio.cmd` to select the VS Code-managed PlatformIO installation.
On other platforms, replace that wrapper with `pio`.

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
New-Item -ItemType Directory -Force .pio/doxygen | Out-Null
doxygen Doxyfile
```

Arduino build validation uses PlatformIO Core 6.1.19. Changes affecting Arduino
compilation should also build `esp32s3dev`, `esp32s2dev`, and
`esp32s3dev_legacy_54` through `.\scripts\pio.cmd`. Changes affecting the native
ESP-IDF example should build both configured IDF targets when `idf.py` is
available. See the [ESP-IDF port notes](docs/IDF_PORT.md) for target commands.

Undocumented public members or enum values, missing parameter/return
documentation and other Doxygen errors fail the build.
Generated HTML is written to `.pio/doxygen/html/`.
The complete packaging and hardware qualification commands live in the
[release checklist](docs/RELEASE_CHECKLIST.md).

Keep maintained device facts in `docs/DEVICE_REFERENCE.md`, integration details
in README and the port notes, and release changes in `CHANGELOG.md`. Preserve
vendor datasheets in `docs/reference-pdfs/`; keep task prompts, completed audit
reports, generated documentation, and raw fixture logs out of maintained docs.

### What We Accept

- Bug fixes
- Documentation improvements
- Performance improvements (with benchmarks)
- New examples (if they demonstrate a common use case)

### What We Probably Won't Accept

- Breaking API changes without discussion
- Heavy dependencies
- Platform-specific code in the library core
- Features that add heap allocations in steady state

## Questions?

Open a GitHub Discussion or Issue for questions.
