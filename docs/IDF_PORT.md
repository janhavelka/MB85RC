# ESP-IDF Port

The core uses `Config` callbacks and has no Arduino or ESP-IDF dependencies.
The diagnostic-only application in `examples/espidf_basic` owns its I2C bus
and blocks on console input. Production applications must provide their own
bus management and storage policy.

## Build and configure

`idf_component.yml` requires ESP-IDF 6.0.1 or newer for ESP32-S2 and ESP32-S3.
CI builds both targets with 6.0.1 and 6.0.2. Run the command for your target
from the repository root in an initialized ESP-IDF shell.

```bash
idf.py -C examples/espidf_basic set-target esp32s3 build
idf.py -C examples/espidf_basic set-target esp32s2 build
```

Check the board settings in `examples/espidf_basic/main/main.cpp` before
building or flashing.

- The example uses I2C port 0, GPIO 8 for SDA, GPIO 9 for SCL, 400 kHz and a
  50 ms transaction timeout. Check external pull-ups and pin assignments.
- The default base address is `0x50`. For different straps, set
  `gCfg.i2cAddress` before `initializeDriverInterface(false)` in `app_main()`.
  The startup wake uses this address before `beginDriver()` runs.
- `beginDriver()` sets `gCfg.expectedVariant` to `DeviceVariant::AUTO`.
  For MB85RC16V, change it to `MB85RC::DeviceVariant::MB85RC16V` and rebuild.
  The example then uses `probe()` to read byte 0 because the part has no
  Device ID. See the [device reference](DEVICE_REFERENCE.md) for valid bases
  and supported commands.

## Console

The CLI reads commands with `fgets()` into fixed C buffers. Use `help` for
syntax, `version` or `ver` for the SDK version from `esp_get_idf_version()`,
and `settings`, `drv`, `size` and `heap` to inspect the active configuration,
driver health, memory capacity and heap. `variants` lists parts without
changing the selection.

The native CLI requires a `!` suffix for every command that writes FRAM.
Unsuffixed forms display a confirmation request. Check the address, length
and data before sending a confirmed command.

| Effect | Confirmed commands |
| --- | --- |
| Write or fill the selected range | `write! <addr> <byte> [byte...]`, `fill! <addr> <value> <len>` |
| Exercise scratch memory and attempt restoration | `selftest!`, `rw_suite!`, `xfer_demo!`, `typed_demo!`, `stress! [N]`, `stress_mix! [N]`, `randbench! [N]` |

Use disposable data or an independent backup. An interruption or failed
restore can leave memory changed. The CLI rejects overlong lines and
preserves the original arguments in confirmation prompts. The 192-byte
buffer must fit the command, `!`, newline and string terminator. Split a
long write into shorter commands. Both `write` and `verify` accept up to
64 bytes per line. Use decimal or a `0x` prefix for hexadecimal. A leading
zero selects octal. Byte values, including the fill value, must be 0 to 255.

## Transport

The example uses `driver/i2c_master.h` for synchronous transactions.
`examples/common/IdfI2cTransport.h` provides SDK-independent result mapping
and dispatch. A TX-only request ends with STOP, a read-only request skips
TX and a combined request uses a repeated START. The driver supplies a
timeout per transaction. Initialization and reset also manage the controller
and wait for wake recovery.

Each callback returns a terminal `TransportResult` without retrying or
recovering the bus. Success reports the full buffer lengths, excluding
special framing. On failure the example reports zero completed bytes
because it has no partial counts. A partial write is still possible.
A submitted write that returns `ESP_ERR_INVALID_RESPONSE`
or `ESP_ERR_NOT_FOUND` maps to `TransportCode::NACK_UNSPECIFIED`
(`Err::I2C_NACK`) with `WriteCommit::INDETERMINATE`. Reconcile by readback
before retrying.

`Config::i2cSpecial` handles Device ID, High-speed (HS), Sleep entry and
wake framing. The Device ID path emits `0xF8` and `0xF9` manually. Normal
scans cover `0x08` through `0x77`, excluding reserved address `0x7C`.

On supported variants, `hs enter` enables an HS prefix on subsequent memory
transactions. STOP ends HS on the device. The example keeps SCL at **400 kHz**
throughout. To test 3.4 MHz operation, use an adapter that changes the bus
speed after the master code and measure the resulting clock on the board.

## Wake and reset

The example supplies `Config::nowMs` from `esp_timer_get_time() / 1000`.
After a successful `sleep wake`, it waits one scheduler tick at a time,
samples the same clock and calls `tick()`. It calls `recover()` only after
the configured microsecond wait has elapsed and the driver reports `AWAKE`.
If the wait limit expires, it returns `TIMEOUT` without attempting recovery.

Startup and `iface_reset` follow the same order in
`examples/common/DiagnosticCore.h`.

1. Call `end()` to invalidate cached driver state. This cancels active work
   and retains any terminal transfer result. A pending result blocks the
   next `bind()` until the owner calls `takeTransferResult()`. Reset cannot
   undo partial writes.
2. Initialize the controller. On `iface_reset`, first delete the old bus and
   recover the pins. Failed deletion leaves the live handle and pins alone.
   GPIO errors or SDA/SCL held low also fail reset.
3. Send an address-only wake even if the MCU just restarted. A sleeping FRAM
   can retain its state across an MCU reset. Wait at least 400 microseconds
   and honor longer configured or previously active recovery times.
4. Call `bind()` without bus I/O, then check identity or presence. Interface
   or wake errors leave the driver unbound. Failed identification keeps the
   new binding for `id` or `recover`.

For production, keep controller locking, timing and recovery outside the
driver. Serialize access to each instance and keep callback contexts alive
until `end()` or a successful replacement binding, even when the subsequent
identity check fails. The driver is neither internally thread-safe nor ISR-safe.

Native tests exercise the shared helpers without an SDK.
`python tools/check_idf_example_contract.py` checks CLI coverage, integration
with the helpers and the absence of Arduino compatibility code.
