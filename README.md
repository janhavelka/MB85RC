# MB85RC Driver Library

I2C driver for six [MB85RC FRAM variants](docs/DEVICE_REFERENCE.md), from
512 bytes to 128 KiB. Applications supply the bus callbacks. The repository
includes Arduino and ESP-IDF examples for ESP32-S2 and ESP32-S3.

Library version: `4.2.0` (package metadata).
Release tag: [v4.2.0](https://github.com/janhavelka/MB85RC/releases/tag/v4.2.0).
The [changelog](CHANGELOG.md) lists later changes under Unreleased.

## Features

- Injected, terminal I2C callbacks with no framework dependency in library code
- Zero-I/O `bind()`, bus-silent `tick()` and `end()`, plus compatibility `begin()`
- One-transaction read/write/verify primitives and bounded chunked helpers
- Cooperative jobs with request IDs, cancellation, timeout, partial progress,
  readback reconciliation, and retained exactly-once results
- Current-address reads, Device ID, and variant-gated High-speed/Sleep operations
- Cache-only settings and diagnostic health that never suppresses owner-directed work

## Installation

### PlatformIO

For the published release, add this dependency to your environment in
`platformio.ini`.

```ini
lib_deps =
  https://github.com/janhavelka/MB85RC.git#v4.2.0
```

To include unreleased changes, replace `v4.2.0` with the full SHA of a
reviewed commit.

### Manual

Take `include/MB85RC/`, `src/` and `LICENSE` from the same revision.
Record its commit and any local changes so the snapshot can be refreshed.
When updating a snapshot, replay any partial-write tests through the
application's I2C callbacks. The application decides how to recover its
settings after an interrupted write.

### ESP-IDF Component

This repository includes pure ESP-IDF component metadata and CI build coverage.
Add the repo as an extra component or dependency, then include
`MB85RC/MB85RC.h` and provide `Config::i2cWrite` / `Config::i2cWriteRead`
callbacks from your project-owned I2C master bus. Provide `Config::i2cSpecial`
when using `DeviceVariant::AUTO`, Device ID, High-speed, or Sleep operations.
The component metadata requires ESP-IDF 6.0.1 or newer. CI builds the declared
6.0.1 floor and 6.0.2 for both supported targets. Local validation requires
`idf.py` on PATH.

From an initialized ESP-IDF shell, run the command for your target.

```bash
idf.py -C examples/espidf_basic set-target esp32s3 build
idf.py -C examples/espidf_basic set-target esp32s2 build
```

The native boundary, command/confirmation policy, transport mapping, and runtime
version telemetry are maintained in the [ESP-IDF port notes](docs/IDF_PORT.md).

## Quick Start

This Arduino sketch checks the identity of an MB85RC256V at `0x50` and reads
byte zero without writing FRAM. Check the SDA and SCL pins for your board.
Put `examples/` on the include path to use the bundled Wire adapter. It is
example code, separate from the public driver API.

```cpp
#include <Arduino.h>
#include <Wire.h>
#include "MB85RC/MB85RC.h"
#include "common/I2cTransport.h"

MB85RC::MB85RC device;
transport::WireContext wireContext;

void setup() {
  Serial.begin(115200);
  constexpr uint16_t timeoutMs = 10;
  if (!transport::initWire(wireContext, Wire, 8, 9, 400000, timeoutMs)) {
    Serial.println("Wire initialization failed");
    return;
  }

  MB85RC::Config cfg;
  cfg.i2cWrite = transport::wireWrite;
  cfg.i2cWriteRead = transport::wireWriteRead;
  cfg.i2cSpecial = transport::wireSpecial;
  cfg.i2cUser = &wireContext;
  cfg.maxTxBytes = transport::MAX_TX_BYTES;
  cfg.maxRxBytes = transport::MAX_RX_BYTES;
  cfg.i2cAddress = 0x50;
  cfg.i2cTimeoutMs = timeoutMs;
  cfg.expectedVariant = MB85RC::DeviceVariant::MB85RC256V;

  // Validate configuration without touching the bus.
  MB85RC::Status st = device.bind(cfg);
  if (!st.ok()) {
    Serial.printf("Bind failed: %s\n", st.msg);
    return;
  }

  MB85RC::DeviceId identity;
  st = device.readDeviceId(identity);
  if (!st.ok()) {
    Serial.printf("Identification failed: %s\n", st.msg);
    return;
  }

  uint8_t value = 0;
  st = device.readByte(0, value);
  if (st.ok()) {
    Serial.printf("Read: 0x%02X\n", static_cast<unsigned>(value));
  } else {
    Serial.printf("Read failed: %s\n", st.msg);
  }
}

void loop() {
  device.tick(millis());
}
```

### Selecting a device

The default `DeviceVariant::AUTO` requires `Config::i2cSpecial`. After
`bind()`, call `readDeviceId()` to select a variant before accessing memory.
`probe()` and `readDeviceIdRaw()` leave the selection unchanged. For a known
part, set `expectedVariant` explicitly and check the identity before use.
MB85RC16V has no Device ID. Select it explicitly and call `probe()` for a
presence check that reads byte zero.

Set `Config::i2cAddress` to the 7-bit base selected by the board straps. The
driver adds any bank bits. MB85RC04V and MB85RC1MT require an even base from
`0x50` to `0x56`. MB85RC16V requires `0x50`. The other parts accept any base
from `0x50` to `0x57`. See the address table in the [device reference](docs/DEVICE_REFERENCE.md).

### Transport limits and binding lifetime

`Config::i2cTimeoutMs` defaults to `MB85RC::DEFAULT_I2C_TIMEOUT_MS` (`50`) and
must be in `MB85RC::MIN_I2C_TIMEOUT_MS..MB85RC::MAX_I2C_TIMEOUT_MS`
(`1..1000`). The injected transport owns the actual controller timeout; this
value is the per-transaction deadline passed to callbacks.

`Config::maxTxBytes` must hold the memory address and at least one data byte.
`Config::maxRxBytes` must be positive. `AUTO` requires at least three bytes
in each direction. Fixed variants can bind with smaller buffers where the
address fits, but a Device ID read always needs three RX bytes.
The core caps transactions at 128 bytes in each direction. For a two-byte
address and `maxTxBytes = 126`, `maxWriteDataBytes()` is 124.

You can reuse the current settings with `device.bind(device.getConfig())` or
`device.begin(device.getConfig())`. An accepted binding resets identity,
health counters, mode flags and current-address tracking. Ensure the bus
is ready and the part awake before communicating with it.
`Config::i2cUser`, `Config::timeUser`, and the state they reference must remain
valid until `end()` or another accepted binding replaces the configuration.
A rejected `bind()` preserves the previous binding. Compatibility `begin()`
binds first, then identifies or probes the device. If the second step fails,
`begin()` returns an error and keeps the new configuration.

For health timestamps and Sleep recovery, supply `Config::nowMs` and use the
same millisecond clock for `tick()` and `pollTransfer()`. Without it, timestamps
remain zero and the caller must enforce the recovery wait.

## I2C Ownership And Concurrency

The core driver never owns the I2C bus. It does not initialize pins, create
Arduino `Wire` or ESP-IDF handles, configure bus recovery, change clock speed,
or implement shared-bus locking. The application owns those policies through
`Config::i2cWrite`, `Config::i2cWriteRead`, `Config::i2cSpecial`, and the user
context pointer.

Each transport callback is synchronous and represents exactly one completed
physical transaction. `TransportCode::OK` means the complete requested TX/RX
lengths were transferred; short completion is rejected by the core. A
write-read callback with both TX and RX must use a repeated START with no
intervening STOP. TX-only requests end with STOP; RX-only requests perform a
current-address read without an address-setting write.
Callbacks return no queued/in-progress state, perform no hidden retry or bus
recovery, and never recursively call the same driver. Failed-read buffers are
unspecified. Failed writes report `WriteCommit::NOT_COMMITTED` only when the
transport can prove no requested data was accepted; an uncertain effect is
`INDETERMINATE`. Completion counts cover the callback buffers, so memory-write
TX counts include the one- or two-byte memory-address prefix. Special-operation
counts cover only `I2cSpecialTransfer::txData`/`rxData`, not hidden Device-ID,
High-speed, Sleep, or wake framing. A failed full `ACCEPTED` claim is valid only
for a later timeout/bus/I/O error; a NACK contradicts full acceptance and is
normalized conservatively.

`MB85RC` instances are not internally thread-safe. Use one task, or serialize
all public calls that can touch driver state or I2C. Public I2C APIs are not
ISR-safe because transport callbacks can block until the configured timeout.

The example Wire adapter temporarily applies each callback's supplied
`1..1000` ms timeout, restoring the prior controller timeout on return. Serialize
the complete callback and keep Wire's mutex uncontended: the controller timeout
does not bound its mutex wait or scheduler overhead.

`TransportCode::NACK_UNSPECIFIED` becomes `Err::I2C_NACK` when the backend cannot
identify which byte was rejected. ESP32 Wire result 2 and IDF NACK outcomes
retain `INDETERMINATE` once a memory write was issued. Wire short reads remain
`IO_ERROR` because their cause is not exposed.

## Bounded Operation Classes

Let `T` be `Config::i2cTimeoutMs`, `W` be `maxWriteDataBytes()`, `R` be
`maxReadDataBytes()`, and `B` be the caller's poll budget clamped to
`cmd::MAX_TRANSFER_INSTRUCTIONS_PER_POLL` (`8`). The core bounds callback counts;
the time estimates below assume the transport enforces its callback deadline.
They exclude owner queueing, framework/scheduler overhead, and bus recovery.

### Steady-State Owner Operations

`readOnce()`, `writeOnce()`, and `verifyOnce()` validate the complete request
before I2C and invoke zero or one transport callback. Valid work therefore has
transport occupancy bounded by `T` when the callback enforces that deadline.
Length must be `1..R` for reads/verifies or `1..W` for writes. There is no hidden
wait, retry, recovery, or allocation.
`writeOnce()` returns a `Status`. Pass a `WriteCommit*` to also receive the
transport's knowledge of the write. Read back critical data to check for
hardware write protection or a mismatch.

This is the preferred surface for normal reads/writes performed by an external
bus-owner task when one physical transaction per scheduler poll is required.

### Multi-Step Runtime Operations

`requestRead()`, `requestWrite()`, `requestFill()`, `requestVerify()`, and
`requestVerifiedWrite()` perform zero I2C. `pollTransfer(nowMs, B)` performs at
most `B` complete callbacks, so one call occupies at most `B * T` in transport.
`B = 0` performs no I2C; the budget cannot preempt a callback or enforce an
elapsed-time deadline.
A length-`N` read/verify takes at most `ceil(N/R)` callbacks; a write takes at
most `ceil(N/W)`; a fill uses at most `ceil(N/min(W, 64))`. A verified write
must fit one write and one read transaction and takes at most two callbacks,
normally in separate polls when `B = 1`.

The external owner supplies a request ID in `1..0x7FFFFFFF` and owns the
absolute deadline. Unqualified compatibility requests use the reserved upper
half of the ID space. On expiry the owner calls `timeoutTransfer(requestId)`;
cancellation uses `cancelTransfer(requestId)`. Both terminalize between
callbacks and issue no I2C. A synchronous callback already in flight cannot be
interrupted by the core, so its own `T` bound remains mandatory. Accepted
prefixes are never rolled back.

If the write step of a cooperative verified write fails with
`WriteCommit::INDETERMINATE` or `WriteCommit::ACCEPTED`, it enters
`WAITING_FOR_RECONCILIATION`. Polling then performs zero callbacks until the
owner has recovered the bus and calls `resumeVerifiedWrite(requestId)`. Resume
authorizes readback only; the write is never replayed. Progress/results retain
request ID, kind, terminal state, byte counts, failed chunk, original write
status, readback status, commit state, and mismatch evidence without retaining
buffer pointers in those snapshots. Caller buffers must remain valid while the
request is active or waiting for reconciliation, and input bytes must remain unchanged.
One terminal result blocks new cooperative requests and rebinding until
`takeTransferResult()` consumes it. Even `end()` retains the result and
cancels active work. Check the terminal state and status even when every
byte was accepted. Cancellation, timeout or failed verification can still
follow the write.

### Rare Or Maintenance Operations

Whole-range synchronous helpers are intentionally allowed to use the same
finite chunk formulas in one blocking call. Across the largest supported
128 KiB part, their upper bound is therefore finite and derived from capacity,
`W`, `R`, and `T`. Read, write, fill, and verify use the chunk counts above;
`writeVerify()` adds the write and verify counts, and `fillVerify()` adds the
fill and verify counts. The diagnostic `readCurrentAddress(buffer,N)` uses at
most `N` one-byte callbacks, completing all `N` on success. Each bound
therefore has worst-case transport occupancy equal to its callback count times
`T`. Use these helpers only in startup, diagnostics, commissioning, or a
maintenance window whose caller budget can tolerate that occupancy.

Device ID, Sleep entry, and wake stimulus each use at most one special callback.
High-speed enable/disable changes driver state without I2C; enabled memory
transfers carry the prefix in their own callback. With an injected clock, Sleep
recovery advances from caller-supplied time and inserts no hidden delay.

## High-Speed And Sleep Modes

The supported-variant table below lists High-speed/Sleep capability. Other parts
return `UNSUPPORTED` for High-speed enablement and Sleep entry/wake without bus
traffic.

MB85RC core does not change the MCU I2C clock, pins, controller mode, or bus
locking. `enterHighSpeedMode()` enables HS-prefixed memory/current-address
transfers through the optional `Config::i2cSpecial` callback; each transfer
sends the `0000 1XXX` master-code prefix because a STOP exits HS state. The
application bus manager must configure and validate 3.4 MHz operation if that
bus speed is used. The example adapters' different capabilities are listed in
the Examples section.

Sleep entry is emitted through `Config::i2cSpecial` as `F8h` plus the active
device address word, repeated START, then `86h`. On success the driver marks the
device asleep and invalidates current-address tracking. On a Sleep-capable
part, `wake()` sends a stimulus when the state is `ASLEEP` or `UNKNOWN`.
It does nothing when already `AWAKE`. After the stimulus, wait at least
`sleepRecoveryUs()` (400 microseconds by default) before access or
`recover()`. With `Config::nowMs` supplied, the driver also gates I/O until
the rounded-up recovery interval plus one more
millisecond has passed on that clock. This gives a 2 ms default gate even
when the next clock boundary follows wake immediately. Use `tick()` with the
same clock to refresh the state. Without a clock the driver reports `AWAKE`
immediately and the application enforces the wait alone.
The core inserts no hidden delay. An unspecified NACK,
timeout, bus/I/O error, or malformed completion during Sleep entry can leave the
hardware effect ambiguous; the driver then reports
`SleepState::UNKNOWN`, blocks normal I2C, and requires an explicit `wake()`.
If the wake transaction fails, the state becomes `UNKNOWN`. With an
injected clock, a successful wake enters `WAKING` until the recovery gate expires.

## Data And Driver State

### FRAM Write Semantics

FRAM writes are immediate for supported variants. There is no EEPROM-style
program cycle, erase procedure, write delay, or ACK polling.

`writeByte()`, `write()`, and `fill()` report transport acceptance. A successful
status means the addressed I2C write transaction, or every chunk in a bulk
operation, returned `TransportCode::OK` with complete byte counts. It does not prove
that bytes persisted when the external `WP` pin is asserted. The device can ACK a
write while hardware write protection prevents memory from changing, and the core
driver has no software-visible WP state.

Bulk `write()` and `fill()` calls may be split into multiple I2C chunks. They are
not atomic: if a later chunk fails, earlier accepted chunks are not rolled back.
The simple APIs return the first failing `Status`; use `writeDetailed()` or
`fillDetailed()` when recovery code needs the accepted-prefix length. Their
`bytesAccepted` field is not committed persistence. Only bytes confirmed equal
by `verify()` or `verifyDetailed()` should be treated as verified.
For critical writes or fills, use `writeVerify()` / `fillVerify()` or call
`verify()` after `write()` / `fill()`.

An uncertain write/fill chunk retains `WriteCommit::INDETERMINATE`; a timeout
alone does not prove that no bytes were accepted. Synchronous `writeVerify()` and `fillVerify()`
return the write/fill error without issuing readback. The cooperative
`requestVerifiedWrite()` instead pauses without bus traffic, lets the external
owner recover the bus, and resumes with readback only. Never resend an
indeterminate write before reconciliation.

If you already know the stored bytes match the desired value, skip the write.
A separate comparison read also consumes endurance.

### Current Address Semantics

Current-address read is an I2C/FRAM device feature that returns data from the
device's internal pointer. That pointer is undefined after power-up and can be
disturbed by diagnostics or failed transactions. Use explicit-address
`read(address, ...)` for deterministic production workflows, especially after
power loss, bus errors, `probe()`, or `recover()`. `readCurrentAddress()` is best
reserved for diagnostics or carefully controlled transaction sequences after a
known successful addressed read/write by the same instance. The driver
rejects an unknown pointer or a range that crosses the end of memory. A
successful access ending at the last byte sets the next address to zero.

### State And Health

`isInitialized()` and `isOnline()` both report whether a binding exists.
They stay true in diagnostic `DEGRADED` and `OFFLINE` states. `state()`
reports health without suppressing owner-requested transactions.

`probe()` checks identity or presence without updating health counters.
`recover()` performs a tracked check and clears current-address tracking.
It can select an `AUTO` variant. The application handles physical bus recovery.

`getSettings()` returns a cache-only `SettingsSnapshot` and never touches the
bus or health counters. `totalSuccess()`/`totalFailures()` count tracked results
since the latest accepted binding; `end()` also clears them. They are `uint32_t`
and wrap at `UINT32_MAX`; the `consecutiveFailures()` streak is `uint8_t` and
saturates.

## Supported Runtime Variants

| Variant | Capacity | Identity selection | High-speed / Sleep |
| --- | ---: | --- | --- |
| `MB85RC04V` | 512 B | Device ID, `AUTO` supported | No |
| `MB85RC16V` | 2 KiB | Explicit selection only | No |
| `MB85RC64TA` | 8 KiB | Device ID, `AUTO` supported | Yes |
| `MB85RC256V` | 32 KiB | Device ID, `AUTO` supported | No |
| `MB85RC512T` | 64 KiB | Device ID, `AUTO` supported | Yes |
| `MB85RC1MT` | 128 KiB | Device ID, `AUTO` supported | Yes |

The maintained [device reference](docs/DEVICE_REFERENCE.md) is the canonical
source for address encoding, product IDs, electrical limits, bus modes,
endurance, and retention notes. Use the exact BOM datasheet for final design
decisions.

## Production Storage Pattern

For configuration records or other critical data, keep the transaction policy in
the application layer:

1. Keep the last valid record intact. Choose a different slot in a small
   journal, invalidate its marker and verify that the marker is invalid.
2. Write the header and payload, with CRC covering the payload and any fields
   needed to reject torn records.
3. Read back with `verify()` and reject the update if any byte mismatches.
4. Mark the record valid last, then verify that marker.
5. On boot, scan records, validate magic/version/length/CRC and the valid marker,
   then choose the newest sequence number.
6. Count both reads and writes, including verification reads, against
   [per-byte endurance](docs/DEVICE_REFERENCE.md).
   Size the journal for the part's retention, voltage and temperature limits.

## Examples

The Arduino CLI in `examples/01_basic_bringup_cli/` and the native ESP-IDF CLI
in `examples/espidf_basic/` own their diagnostic buses. Use an application bus
manager and storage policy for production integrations.

Both bundled CLIs configure `Config::expectedVariant` as `DeviceVariant::AUTO`.
The `variants` command lists supported-part metadata; it does not select a
different part. To use `MB85RC16V`, set the example's `expectedVariant` to
`DeviceVariant::MB85RC16V` and rebuild, because that part has no Device ID
command. Other fixed-variant configurations also require editing this setting.

Run `help` on either CLI for command syntax.

| Commands | Purpose |
| --- | --- |
| `cfg` / `settings`, `drv`, `heap` | Configuration, driver health, and firmware heap |
| `id`, `idraw`, `variants`, `size` | Identity, supported parts, and active capacity |
| `read` / `dump` / `hexdump`, `text`, `strings`, `crc`, `verify` | Memory inspection and comparison |
| `write`, `fill` | Replace bytes or fill a range with a single value |
| `current` / `cur` | Current-address reads after a known addressed access |
| `hs`, `sleep` | Capability reports and supported mode transitions |
| `scan`, `probe`, `recover`, `iface_reset` | Bus and device diagnostics/recovery |
| `selftest`, `rw_suite`, `xfer_demo`, `typed_demo` | Read/write/verify, cooperative transfer, and typed storage demos |
| `stress`, `stress_mix`, `randbench` | Scratch-memory stress and timing |

**Use disposable data or a verified backup.** Arduino executes write commands
immediately. ESP-IDF requires a `!` suffix for every command that writes
FRAM. Neither `write` nor `fill` restores the previous contents.
The diagnostic suites and benchmarks attempt to restore scratch data.
Interruption or a failed restore can leave memory changed. Scratch ranges
and stress limits differ between the examples.

### Adapter Capabilities

The bundled Arduino board configuration uses a 10 ms controller/callback timeout
and configures the pinned ESP32 Wire buffer for 128-byte TX/RX transactions. On
two-byte-address variants this permits 126-byte write-data and 128-byte read
chunks while keeping timeout ownership in the example transport.

If the Arduino interface becomes unready, `scan` and transport operations refuse
further bus traffic. Run `iface_reset` to reinitialize it. A successful reset
rebinds the driver and repeats the identity or presence check. The Validation section
below describes the legacy-core recovery exception.

The Arduino `Wire` adapter implements the Device ID special operation only;
`hs enter`, `hs exit`, `sleep enter`, and `sleep wake` return `UNSUPPORTED`
before bus traffic. The native ESP-IDF adapter implements Device ID, HS-prefixed
transfers, Sleep entry, and wake stimulus. It keeps SCL at **400 kHz** even
after `hs enter`. Actual 3.4 MHz operation and Sleep current require hardware
qualification.

ESP-IDF startup and `iface_reset` invalidate cached driver state, initialize the
interface, and wake the FRAM before binding and checking identity or presence. This handles
a part that stayed asleep through an MCU reset. See the
[ESP-IDF port notes](docs/IDF_PORT.md) for reset failure and retained-result
behavior.

### ESP-IDF CLI Inspection Examples

| Read-only command | Result |
| --- | --- |
| `hexdump 0x0000 128` | Addressed rows of hexadecimal bytes |
| `text 0x0000 64` | Printable ASCII with other bytes escaped as `\xNN` |
| `strings 0 512 6` | Printable runs of at least six bytes in the first 512 bytes |
| `crc 0 512` | CRC32 over the first 512 bytes |
| `verify 0x0020 0x55 0x55` | Compare two bytes at offset 32 with the specified values |
| `current 16` | Read 16 bytes from a known current address |

### Example Helpers

`examples/common/` is outside the public library API. Its integration helpers are:

| File | Purpose |
|------|---------|
| `BoardConfig.h` | Board-specific pin defaults and `Wire` setup |
| `I2cTransport.h` | Wire-backed transport adapter and owner-level interface reset |
| `IdfI2cTransport.h` | Framework-neutral IDF result mapping and transaction dispatch, shared with native tests |
| `DiagnosticCore.h` | Shared CRC, range, verified-restore, staged-transfer, and enum-name helpers |
| `I2cScanner.h` | Bus scan helper that preserves owner clock/timeout settings |
| `TypedMemory.h` | Example-only fixed-width integer/float/double codec on top of the raw driver |

## Validation

The Arduino ESP32-S3/S2 examples are exact-pinned to pioarduino
Espressif platform `55.03.311` (Arduino-ESP32 `3.3.11`, ESP-IDF `5.5.5`).
CI pins PlatformIO Core `6.1.19`. The `esp32s3dev_legacy_54`
environment is a build-only source-compatibility check for the previous
`54.03.20` stack; normal builds and HIL use the current pin.
The legacy 3.2.0 Wire core can retain its mutex when buffers are missing. After
an ambiguous close failure the adapter refuses further reset attempts on that
core; restart the board. The current core has a public cleanup path for this
case. Ordinary failed initialization remains retryable with `iface_reset`.

On Windows hosts where long-path support is disabled, the Arduino 3.3.11
package can exceed the default PlatformIO extraction path. Enable Windows long
paths or use a short session-local core path, for example
`$env:PLATFORMIO_CORE_DIR='C:/pio'`, before installing/building the environment.

Run the required native tests, Python contract/evidence checks, and strict
Doxygen build listed under Validation in [Contributing](CONTRIBUTING.md). The
[release checklist](docs/RELEASE_CHECKLIST.md) adds complete Arduino/ESP-IDF
builds, packaging, and physical qualification. On Windows, use
`.\scripts\pio.cmd` for PlatformIO commands.

**Both hardware-in-the-loop (HIL) plans write FRAM**, even without stress
tests. Check the fixture first. `tools/hil_runner.py` evaluates
`--require-variant` after collection. Both plans require Device ID, so use a
separate plan without `id` or `idraw` for MB85RC16V. To preview commands
without opening hardware, use `--dry-run --port PREVIEW` and specify
`--profile arduino` or `--profile idf`.

HIL checks response timing and completeness, memory byte counts, restoration
results and driver health. The response budget starts after each command write.
The host must receive the complete prompt by the deadline for that step.
A late prompt fails the run and stops further commands.

The ESP-IDF plan omits `text` because printable data can resemble the console
prompt. It checks hexadecimal byte counts and the CRC response format and
range. Compare contents against an independent fixture baseline. Keep full
transcripts and result excerpts private because they can contain original FRAM
contents. The release checklist describes collection integrity, strict gates,
and how to share reviewed summaries.

Native tests and CI builds cannot qualify electrical behavior. Hardware evidence
applies only to the tested revision, variant, board, address straps, WP wiring,
power profile, and bus topology; qualify each production configuration.

## Documentation

The public headers under `include/MB85RC/` are the authoritative API contract.
Create `.pio/doxygen/`, then run `doxygen Doxyfile` from the checkout to
generate `.pio/doxygen/html/index.html`. Strict generation rejects undocumented public API,
parameter/return omissions, invalid commands, and unresolved documentation links.

- [Device reference](docs/DEVICE_REFERENCE.md) covers the six parts and cites
  the vendor PDFs in the source checkout under `docs/reference-pdfs/`.
- [ESP-IDF port notes](docs/IDF_PORT.md) cover the native bus and CLI.
- [Contributing](CONTRIBUTING.md) and the [release checklist](docs/RELEASE_CHECKLIST.md)
  list local tests, builds, packaging and hardware checks.
- [Changelog](CHANGELOG.md) and [security policy](SECURITY.md) cover release
  history, supported versions and reporting.

## License

MIT License. See [LICENSE](LICENSE).
