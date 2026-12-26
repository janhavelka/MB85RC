# MB85RC functional bug audit

**Three findings remain open on `main`.** Two affect the driver and one affects
the host test runner. Host probes reproduced all three with simulated
inputs. No hardware was exercised. The [12 older findings](#older-audits) are
excluded from this list.

| ID | Verdict | Severity | What can go wrong |
| --- | --- | --- | --- |
| 1 | Narrowed | Low | The wake gate can admit I/O early if the caller relies on it alone. |
| 2 | Confirmed | Medium | A late serial prompt can give a hardware-in-the-loop (HIL) step a false pass. |
| 3 | Confirmed | Medium | Rebinding from the same instance's cached configuration can report success with no usable transport. |

The [2026-12-25 audit][original] examined [`cd95ada`][baseline]. The 2026-12-26
review checked [`5193f22`][review]. Only this report and `AGENTS.md` changed
between those revisions. Severity reflects the observed impact and whether
callers following the documented contract are exposed.

## 1. The millisecond wake gate can open early

**Narrowed to the timing guarantee.** The [wake contract][wake-api] promises a
conservative deadline when `nowMs` is supplied. It also requires the application
to wait at least `sleepRecoveryUs()` before access. Callers that observe this
wait avoid early I/O. Without a clock, immediate `AWAKE` is intentional.

After a successful `enterSleep()` and wake stimulus, [`wake()`][wake] rounds the
duration up to milliseconds and adds it to a timestamp that can round down.
Both `tick()` and the [I/O guard][guard] can advance the state at that deadline.
With a fake MB85RC64TA and `nowMs = floor(timeUs / 1000)`, the C++17 probe gave
these results.

| Wake callback returned | Configured wait | First admitted read | Elapsed |
| ---: | ---: | ---: | ---: |
| 10,000 µs | 400 µs | 11,000 µs | 1,000 µs |
| 10,999 µs | 400 µs | 11,000 µs | 1 µs |
| 10,999 µs | 1,500 µs | 12,000 µs | 1,001 µs |

Before the deadline, `readByte()` returned `BUSY` with zero read callbacks.
At the deadline it returned `OK` with one callback, with or without an explicit
`tick()`. MB85RC512T and MB85RC1MT showed the same behavior.
The [existing tests][wake-tests] advance whole milliseconds.

According to the [MB85RC64TA datasheet, DS501-00044-5v1-E][sheet], recovery
starts at the ninth rising clock edge (p. 11, “Exit from Sleep mode”). Its timing table lists
400 µs as the **maximum** recovery time (p. 18, `tREC`). The 1 µs figure measures
simulated time since callback return. Actual bus timing and device behavior
remain unmeasured.

The [native `sleep wake` command][cli] requests a 1 ms delay. With ESP-IDF
v6.0.2's [100 Hz default][hz], [tick conversion][ticks] yields zero and
[`vTaskDelay(0)`][yield] only requests rescheduling. Printing and scheduling
can consume time, so the actual interval is unknown. [Startup and reset][reset]
use a separate microsecond delay.

**Follow-up.** Account for the lost fraction of a millisecond in the core.
Have the native command wait for both the configured interval and the end
of `WAKING` before `recover()`. Test both sides of a millisecond boundary,
a longer configured wait and [counter rollover][wrap].

## 2. A serial read can complete a HIL step after its response deadline

**Confirmed in host capture.** [`read_until_prompt()`][read] checks the time
before each blocking read. A read started within the budget can supply the
final prompt byte after the deadline. [`command()`][command] then sets both
`prompt_detected` and `completed_within_deadline` from the same framing result.

A fake monotonic clock and serial port replayed [HIL-009 `probe`][probe] through
[`run_steps()`][steps] with a 100 ms response limit and an instantaneous write.
By 80 ms the reader had received `Status: OK`, a newline and the prompt
marker `>`. Only the arrival of the final space changed.

| Final space | Prompt detected | Within deadline as recorded | Verdict |
| --- | --- | --- | --- |
| 90 ms | Yes | Yes | PASS |
| 120 ms | Yes | Yes | **PASS, should fail** |
| Missing | No | No | FAIL |

The late byte arrived 40 ms into a read with a [50 ms serial timeout][serial].
Feeding the same late response to [`classify()`][classify] with the deadline
flag cleared correctly produced `FAIL`. The response budget starts after the
write. A control with a 40 ms write and a 90 ms response correctly passed.
Total `elapsed_s` alone cannot establish a late response. The replay provides
no evidence of an I2C timeout or a false pass in a past hardware run.

**Follow-up.** Capture the monotonic time immediately on read return, before
transcript processing. Bound the read by the remaining response budget and
keep prompt detection independent of timeliness. Add the late case alongside
the [existing incomplete and complete response tests][hil-tests].

## 3. Rebinding from the same device's `getConfig()` clears its callbacks

**Confirmed for an aliased input.** [`getConfig()`][getter] returns a reference
to the stored configuration. [`bind()`][bind] validates that reference and
selects the variant, then resets the same object before copying from it.
The [API][bind-api] allows rebinding when no job or terminal result is pending
and promises a valid passive binding on success.

Each case started with a fresh MB85RC64TA binding at `0x52`, working read,
write and Device ID callbacks, and no pending transfer or result.

| Call | Return | Cached address | Subsequent read and write at offset 0 |
| --- | --- | --- | --- |
| `dev.bind(dev.getConfig())` | `OK` | `0x50` | Both return `INVALID_CONFIG` |
| `dev.begin(dev.getConfig())` | `UNSUPPORTED` | `0x50` | Both return `INVALID_CONFIG` |
| `dev.bind(copy)` | `OK` | `0x52` | Both succeed |
| `dev.begin(copy)` | `OK` | `0x52` | Both succeed |

Both direct calls left the device initialized with default configuration,
including null callbacks. Only `bind()` reported success. `begin()`
subsequently attempted identification and reported the missing special
callback. The [callback checks][callbacks] stopped the read and write before
any bus traffic. The change to `0x50` did not send data to another address.

**Workaround and follow-up.** Take a value copy with `auto copy = dev.getConfig()`
before rebinding. Remove the redundant reset of `_config` in `bind()` or
snapshot the input before modifying it. Test both entry points with a valid
Device ID response. The [rejected rebind test][rejected] uses a separate
invalid object and misses this case.

## Older audits

The [industry readiness][industry] and [time ownership][time] reports remain on
the older audit branch at `bebad8a`. The table assesses each finding against
the reviewed `main` revision. A resolved finding may have been valid when filed.

| ID | Disposition | Evidence |
| --- | --- | --- |
| H1 | Resolved in CI | The [ESP-IDF job][matrix] builds S2 and S3 with v6.0.1 and v6.0.2. A missing local `idf.py` showed a tooling gap. |
| H2 | Reporting gap addressed | [Detailed writes and fills][writes] expose the accepted prefix and uncertain effects. Multi-chunk operations remain non-atomic and acceptance alone cannot establish persistence. |
| M1 | Documented hardware limitation | The [write contract][writes] distinguishes bus acceptance from persistence with WP asserted. [Tests][wp] cover unchanged data and readback failure. |
| M2 | Resolved | The [driver class][copy] deletes copy and move operations. [Compile-time tests][copy-tests] enforce all four restrictions. |
| M3 | Overstated | The [diagnostic console][console] blocks on input. No periodic bus work depends on `tick()`, and the [I/O guard][guard] also checks wake expiry. Finding 1 concerns the deadline calculation. |
| L1 | Documented cost | [Current-address reads][current] intentionally use one callback per byte. The [test][count] checks the count and the API recommends `read()` for bulk access. |
| L2 | Resolved | The [workflow][contract] now runs the IDF contract check directly. The [old CLI check][indirect] already invoked it indirectly. |
| F-1 | Overstated and obsolete | Only [the old verbose printer][verbose] subtracted driver timestamps from `millis()`. The [monitor][monitor] subtracted its own log time and [capture][capture] only stored a timestamp. The helper is absent from `main`. |
| F-2 | Documentation only | The [IDF clock conversion][clock] implements the [32-bit millisecond contract][clock-api]. The [port notes][port] explain the conversion. A local comment on the 49.7-day wrap remains optional. |
| F-3 | Partly valid documentation suggestion | The [getters][getters] identify the source and zero fallback. [`NowMsFn`][clock-api] covers rollover. An elapsed-time example is still absent from the getters. |
| F-4 | Obsolete | The unused [snapshot timestamp][capture] belonged to the removed `HealthDiag.h` helper. Its assignment alone performed no elapsed-time calculation. |
| F-5 | Hypothetical | [Arduino health reporting][health] reads `millis()`. The [configured hook][assign] also [returns `millis()`][arduino-clock]. |

[original]: https://github.com/janhavelka/MB85RC/blob/3bf0eb6914f45f86ab8aa2c94120daadd250b113/docs/functional-audit-2026-12-25.md
[baseline]: https://github.com/janhavelka/MB85RC/commit/cd95adaf59a9516689ed4b5e51c4497fe605f685
[review]: https://github.com/janhavelka/MB85RC/commit/5193f22251163ba35f909ea8cc547afefe454d50
[wake-api]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/include/MB85RC/MB85RC.h#L421-L431
[wake]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/src/MB85RC.cpp#L444-L490
[guard]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/src/MB85RC.cpp#L2069-L2093
[wake-tests]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/test/test_basic.cpp#L4102-L4118
[sheet]: reference-pdfs/MB85RC64TA-DS5v1-E.pdf
[cli]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/examples/espidf_basic/main/main.cpp#L760-L766
[hz]: https://github.com/espressif/esp-idf/blob/v6.0.2/components/freertos/Kconfig#L27-L34
[ticks]: https://github.com/espressif/esp-idf/blob/v6.0.2/components/freertos/FreeRTOS-Kernel/include/freertos/projdefs.h#L39-L44
[yield]: https://github.com/espressif/esp-idf/blob/v6.0.2/components/freertos/FreeRTOS-Kernel/tasks.c#L1425-L1459
[reset]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/examples/espidf_basic/main/main.cpp#L611-L638
[wrap]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/test/test_basic.cpp#L6070-L6086
[read]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/tools/hil_runner.py#L830-L859
[command]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/tools/hil_runner.py#L867-L891
[probe]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/tools/hil_runner.py#L586-L587
[steps]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/tools/hil_runner.py#L903-L926
[serial]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/tools/hil_runner.py#L771-L779
[classify]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/tools/hil_runner.py#L395-L412
[hil-tests]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/tools/test_hil_runner.py#L124-L155
[getter]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/include/MB85RC/MB85RC.h#L333-L335
[bind]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/src/MB85RC.cpp#L135-L245
[bind-api]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/include/MB85RC/MB85RC.h#L239-L263
[callbacks]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/src/MB85RC.cpp#L1348-L1398
[rejected]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/test/test_basic.cpp#L1297-L1323
[industry]: https://github.com/janhavelka/MB85RC/blob/bebad8a0f832b8bf9a4dce63239fe82795d6d819/docs/MB85RC_IDF_MERGED_INDUSTRY_READINESS_AUDIT.md
[time]: https://github.com/janhavelka/MB85RC/blob/bebad8a0f832b8bf9a4dce63239fe82795d6d819/docs/time_ownership_audit.md
[matrix]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/.github/workflows/ci.yml#L96-L123
[writes]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/README.md#L313-L334
[wp]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/test/test_basic.cpp#L2327-L2396
[copy]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/include/MB85RC/MB85RC.h#L227-L233
[copy-tests]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/test/test_public_contracts.cpp#L9-L16
[console]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/examples/espidf_basic/main/main.cpp#L1546-L1565
[current]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/include/MB85RC/MB85RC.h#L665-L677
[count]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/test/test_basic.cpp#L3449-L3468
[contract]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/.github/workflows/ci.yml#L149-L153
[indirect]: https://github.com/janhavelka/MB85RC/blob/bebad8a0f832b8bf9a4dce63239fe82795d6d819/tools/check_cli_contract.py#L169-L173
[verbose]: https://github.com/janhavelka/MB85RC/blob/bebad8a0f832b8bf9a4dce63239fe82795d6d819/examples/common/HealthDiag.h#L114-L158
[monitor]: https://github.com/janhavelka/MB85RC/blob/bebad8a0f832b8bf9a4dce63239fe82795d6d819/examples/common/HealthDiag.h#L264-L286
[capture]: https://github.com/janhavelka/MB85RC/blob/bebad8a0f832b8bf9a4dce63239fe82795d6d819/examples/common/HealthDiag.h#L177-L191
[clock]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/examples/espidf_basic/main/main.cpp#L54-L56
[clock-api]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/include/MB85RC/Config.h#L207-L213
[port]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/docs/IDF_PORT.md#L132-L134
[getters]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/include/MB85RC/MB85RC.h#L454-L460
[health]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/examples/01_basic_bringup_cli/main.cpp#L172-L223
[arduino-clock]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/examples/01_basic_bringup_cli/main.cpp#L66-L68
[assign]: https://github.com/janhavelka/MB85RC/blob/5193f22251163ba35f909ea8cc547afefe454d50/examples/01_basic_bringup_cli/main.cpp#L1894
