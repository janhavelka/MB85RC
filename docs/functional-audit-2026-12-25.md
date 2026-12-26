# MB85RC functional bug audit

2026-12-25 · [`main` at `cd95adaf59a9`](https://github.com/janhavelka/MB85RC/commit/cd95adaf59a9516689ed4b5e51c4497fe605f685)

**3 confirmed functional bugs.**

## Scope and evidence

Core lifecycle, variant selection, address encoding and range checks, synchronous and cooperative transfer operations, current-address tracking, write effect mapping, native and Wire transport adapters, and HIL command deadline classification.

Compiled and ran a focused C++17 probe with the unmodified driver and fake callbacks. Wake completed at 10999 us with tREC of 400 us, and an addressed read at 11000 us returned OK and invoked the transport. Reviewed the ESP-IDF v6.0.2 default 100 Hz FreeRTOS tick and integer-truncating pdMS_TO_TICKS implementation. A device-free Python fake serial port with a 100 ms response limit returned its prompt at 120 ms and received a PASS verdict. Other reviewed paths were checked statically against contracts and existing tests. No hardware was operated. A separate C++17 rebind probe returned success with address 0x50 and both transfer callbacks null after originally binding at 0x52.

The native Unity test binary passed all 186 tests with none ignored. It was built directly from the driver and test sources with MinGW GCC 15.1 on Windows.

[`src/MB85RC.cpp:135-245`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L135-L245) · [`src/MB85RC.cpp:402-490`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L402-L490) · [`src/MB85RC.cpp:674-813`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L674-L813) · [`src/MB85RC.cpp:820-948`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L820-L948) · [`src/MB85RC.cpp:1005-1155`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L1005-L1155) · [`src/MB85RC.cpp:1227-1331`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L1227-L1331) · [`src/MB85RC.cpp:1449-1516`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L1449-L1516) · [`src/MB85RC.cpp:1547-1805`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L1547-L1805) · [`src/MB85RC.cpp:1950-2014`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L1950-L2014) · [`examples/common/I2cTransport.h:193-332`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/examples/common/I2cTransport.h#L193-L332) · [`examples/espidf_basic/main/main.cpp:54-55`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/examples/espidf_basic/main/main.cpp#L54-L55) · [`examples/espidf_basic/main/main.cpp:751-770`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/examples/espidf_basic/main/main.cpp#L751-L770) · [`tools/hil_runner.py:830-891`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/tools/hil_runner.py#L830-L891)

## 1. Sleep recovery gate can open one microsecond after wake

**Medium severity.** With the clock hook enabled, the documented conservative deadline can open before the recovery interval expires. A caller that independently waits the full `sleepRecoveryUs()` avoids early access.

[`src/MB85RC.cpp:484-490`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L484-L490) · [`src/MB85RC.cpp:2069-2093`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L2069-L2093) · [`include/MB85RC/MB85RC.h:421-429`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/include/MB85RC/MB85RC.h#L421-L429) · [`examples/espidf_basic/main/main.cpp:54-55`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/examples/espidf_basic/main/main.cpp#L54-L55) · [`examples/espidf_basic/main/main.cpp:760-766`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/examples/espidf_basic/main/main.cpp#L760-L766) · [`include/MB85RC/CommandTable.h:64`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/include/MB85RC/CommandTable.h#L64) · [`include/MB85RC/CommandTable.h:201`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/include/MB85RC/CommandTable.h#L201)

**Reproduction** Bind MB85RC64TA with a nowMs hook that truncates microseconds to milliseconds. Complete wake at 10999 us, then call tick and readByte at 11000 us. The native CLI also uses vTaskDelay(pdMS_TO_TICKS(1)), which evaluates to zero ticks under the ESP-IDF default 100 Hz tick rate.

**Observed behavior** The core promises a conservative wake deadline but its rounded duration is added to a truncated timestamp. The probe returned OK, AWAKE and one read callback after only 1 us of a required 400 us recovery interval. In the native example, a zero-tick wait does not guarantee tREC. Actual elapsed time also depends on status printing and scheduling. The API separately requires the application to observe `sleepRecoveryUs()`.

**Recommended fix** Include the timestamp quantization margin in the wake deadline. Make the native CLI wait through the configured recovery interval and the core deadline before attempting recover. Use elapsed microsecond timing or an explicitly rounded scheduler wait.

**Regression test** Drive wake with a truncated millisecond hook just before a tick boundary. Assert that no memory callback is admitted before tREC. Cover a non-default recovery duration, clock rollover, and native CLI waiting with a 100 Hz tick rate.

## 2. HIL runner passes commands that exceed their response timeout

**Medium severity.** A host replay accepted a prompt at 120 ms against a 100 ms response limit. The problem affects the reliability of the test verdict.

[`tools/hil_runner.py:771-778`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/tools/hil_runner.py#L771-L778) · [`tools/hil_runner.py:830-859`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/tools/hil_runner.py#L830-L859) · [`tools/hil_runner.py:867-891`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/tools/hil_runner.py#L867-L891) · [`tools/hil_runner.py:398-411`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/tools/hil_runner.py#L398-L411) · [`tools/test_hil_runner.py:125-136`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/tools/test_hil_runner.py#L125-L136)

**Reproduction** Use a 100 ms command timeout and a fake serial reader returning data at 40 ms intervals. Return a valid success response ending in a prompt on the third read at 120 ms.

**Observed behavior** read_until_prompt checks time before the blocking read and accepts the late prompt without checking elapsed time. command assigns both completion flags from that prompt result, so the classifier returns PASS even when measured elapsed time is 120 ms against a 100 ms bound.

**Recommended fix** Check the response deadline immediately after each read, and cap blocking reads to the time remaining. Preserve the observed prompt separately from the deadline verdict.

**Regression test** Use a fake monotonic clock and fake serial reads. Assert FAIL and completed_within_deadline false when a valid prompt arrives after the deadline.

## 3. Rebinding from getConfig silently discards the transport

**Medium severity.** The host recheck returned success with both callbacks cleared. Later addressed reads detect the missing callback and fail. Rebinding with a separate configuration copy avoids the alias.

[`src/MB85RC.cpp:135-149`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L135-L149) · [`src/MB85RC.cpp:204-231`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/src/MB85RC.cpp#L204-L231) · [`include/MB85RC/MB85RC.h:335`](https://github.com/janhavelka/MB85RC/blob/cd95adaf59a9516689ed4b5e51c4497fe605f685/include/MB85RC/MB85RC.h#L335)

**Reproduction** Bind an MB85RC64TA at 0x52 with valid I2C callbacks and no pending job. Call dev.bind(dev.getConfig()) and inspect the resulting configuration.

**Observed behavior** The call returns success, but the address changes to 0x50 and both the write and write-read callbacks are null. The getter returns a reference to the stored configuration. Clearing that object after validation also clears the input that bind then tries to copy.

**Recommended fix** Copy the supplied configuration into a local value before modifying the stored configuration. Use the same validated copy for the entire binding.

**Regression test** Rebind from the getter with a non-default address and fake callbacks. Verify all fields survive and an addressed read reaches the original callback at 0x52. Repeat through begin.
