# MB85RC Device Reference

## Source Documents

Page numbers refer to the vendor revisions in
[`docs/reference-pdfs/`](https://github.com/janhavelka/MB85RC/tree/main/docs/reference-pdfs).
The library archive excludes these PDFs. Check the exact production part and
revision before using any limits in a board design.

| Part | Repository datasheet | Commands | AC characteristics | Power sequencing and FeRAM characteristics |
| --- | --- | ---: | ---: | ---: |
| MB85RC04V | `MB85RC04V-DS5v1-E.pdf` | 7-9 | 13 | 15 |
| MB85RC16V | `MB85RC16V-DS11v0-E.pdf` | 7-9 | 12 | 14 |
| MB85RC64TA | `MB85RC64TA-DS5v1-E.pdf` | 7-12 | 16 | 18 |
| MB85RC256V | `MB85RC256V-Data-Sheet-DS501-00017-11v2-E.pdf` | 7-9 | 12 | 14 |
| MB85RC512T | `MB85RC512T-DS6v1-E.pdf` | 7-11 | 15 | 17 |
| MB85RC1MT | `MB85RC1MT-DS5v1-E.pdf` | 7-11 | 15 | 17 |

The repository also includes the MB85RC256V fact sheet
`MB85RC256V-Fact-Sheet-NP501-00019-2v0-E.pdf`.

## Variant Matrix

| Variant | Capacity | Last address | Product ID | Supply | Normal speed across supply range | 3.4 MHz HS and Sleep |
| --- | ---: | ---: | --- | --- | ---: | --- |
| MB85RC04V | 512 B | `0x01FF` | `0x010` | 3.0-5.5 V | 400 kHz | No |
| MB85RC16V | 2 KiB | `0x07FF` | None | 3.0-5.5 V | 400 kHz | No |
| MB85RC64TA | 8 KiB | `0x1FFF` | `0x358` | 1.8-3.6 V | 1 MHz | Yes |
| MB85RC256V | 32 KiB | `0x7FFF` | `0x510` | 2.7-5.5 V | 1 MHz | No |
| MB85RC512T | 64 KiB | `0xFFFF` | `0x658` | 1.7-3.6 V | 1 MHz | Yes |
| MB85RC1MT | 128 KiB | `0x1FFFF` | `0x758` | 1.8-3.6 V | 1 MHz | Yes |

The three Device ID bytes encode the 12-bit manufacturer ID `0x00A` followed
by the 12-bit product ID. `AUTO` requires `Config::i2cSpecial` and a successful
Device ID read. Select `DeviceVariant::MB85RC16V` explicitly. Its datasheet
defines no Device ID command, so the driver checks presence by reading byte 0.

## Endurance and Retention

Count **both reads and writes** against per-byte endurance, including
verification reads. The FeRAM characteristics tables define combined cycles
in note 1 and the conditions for minimum retention in note 2. Each datasheet's
Features section on page 1 gives the operating ambient temperature range.

| Parts | Ambient range | Minimum cycles per byte at upper temperature | Minimum retention |
| --- | --- | ---: | --- |
| MB85RC04V, MB85RC16V, MB85RC256V | -40 to +85 °C | `10^12` | 10 years at +85 °C, 95 at +55 °C, at least 200 at +35 °C |
| MB85RC64TA | -40 to +105 °C | `10^13` | 19.1 years at +105 °C, 70.4 at +85 °C |
| MB85RC512T | -40 to +85 °C | `10^13` | 10 years at +85 °C, 95 at +55 °C |
| MB85RC1MT | -40 to +85 °C | `10^13` | 10 years at +85 °C, 95 at +55 °C, at least 200 at +35 °C |

## Wiring and Timing

- `SDA` is open drain and needs an external pull-up. The device samples data on
  rising `SCL` edges and changes its output on falling edges.
- `WP` high protects the whole array from writes. Reads remain enabled.
  Drive `WP` low to enable writes. An internal pull-down also enables writes
  when the pin is open.
- Strap address pins to `VDD` or `VSS`. Open pins read low. Keep the address
  pins and `WP` stable between START and STOP. See Pin Functional Descriptions
  (p. 2) and Write Protect (p. 6) in each datasheet.

The AC characteristics tables allow 1 MHz Fast Mode Plus on MB85RC04V and
MB85RC16V only at 4.5-5.5 V. For these parts `maxNormalBusHz()` reports
400 kHz. The application sets the actual clock. Check input thresholds,
pull-ups, bus capacitance, rise/fall times and setup/hold limits at the chosen
voltage and temperature, including the High-speed mode footnotes.

## Memory Model

Set `Config::i2cAddress` to the 7-bit base selected by the board straps. The
driver adds the upper memory bits on each transaction (Device Address Word,
p. 5). Account for every address a part occupies when sharing a bus.

| Parts | Address pins | Valid bases | Addresses per part | Memory address bytes | Memory bits in I2C address |
| --- | --- | --- | ---: | ---: | --- |
| MB85RC04V | A2, A1 | `0x50`, `0x52`, `0x54`, `0x56` | 2 | 1 | A8 |
| MB85RC16V | None | `0x50` | 8 | 1 | A10:A8 |
| MB85RC64TA, MB85RC256V, MB85RC512T | A2, A1, A0 | `0x50`-`0x57` | 1 | 2 | None |
| MB85RC1MT | A2, A1 | `0x50`, `0x52`, `0x54`, `0x56` | 2 | 2 | A16 |

For two-byte addresses, send the high byte first and zero unused bits
(Byte Write, p. 7). The high-byte masks are `0x1F` for MB85RC64TA, `0x7F` for
MB85RC256V and `0xFF` for MB85RC512T and MB85RC1MT.

The array is linear and byte-addressable. There are no configuration, status
or software block-protect registers. Writes take effect immediately without
EEPROM-style ACK polling or programming delays. Hardware `WP` may suppress an
acknowledged write. Verify critical data by readback and use a journal for
updates that must survive interruption. The power sequencing tables give the
limits for preserving data across supply changes.

Page Write (p. 7) and Sequential Read (p. 9) increment across bank boundaries
within a single transaction and wrap to zero at the end of the array. Public
bulk operations and staged jobs reject ranges that cross the end.

For parts with memory bits in the I2C address, Random Read and Current Address
Read (p. 8) use those bits differently.

- Random reads send the same upper bits in the write and read phases.
- Current-address reads combine the upper bits from the device address word
  with the lower bits in the device buffer, then add one. Send the upper bits
  of the **last accessed byte**, even when the next byte is in another bank.

The pointer is undefined at power-on and can be disturbed by failed transfers
or diagnostics. Use addressed reads when the pointer is uncertain.

## I2C Transactions

| Operation | Transaction shape |
| --- | --- |
| Byte or page write | START, device address write, memory address, one or more data bytes, STOP. |
| Random or sequential read | START, device address write, memory address, repeated START, device address read, ACK each data byte except the last, NACK last byte, STOP. |
| Current-address read | START, device address read, one data byte, NACK, STOP. The driver repeats this per byte. |
| Device ID read | START, `0xF8`, device address word, repeated START, `0xF9`, three ID bytes, NACK last byte, STOP. An ACK after byte 3 repeats the ID stream. |
| High-speed transfer | START, `0000 1XXX`, expected NACK, repeated START, memory command. STOP exits HS mode. |
| Sleep entry | START, `0xF8`, device address word, repeated START, `0x86`, ACK, STOP. Check the final ACK before assuming Sleep. |
| Wake | START, device address word, ninth clock, STOP. Allow recovery before access. |

Use `Config::i2cSpecial` for Device ID, High-speed and Sleep transactions. Keep
the reserved address `0x7C` (`0xF8`/`0xF9` on the wire) out of normal scans.
For Device ID, the target ignores the R/W bit in the device address word,
A8 on MB85RC04V and A16 on MB85RC1MT. Sleep entry and wake also ignore R/W
and, on MB85RC1MT, A16.

Only the HS master code expects a NACK from the target. The wake stimulus
can have an indeterminate ACK. Target NACKs during memory commands, Device ID
and Sleep entry remain errors. The application owns clock changes, retries
and bus recovery. Reconcile an indeterminate write by readback before retrying.

For Sleep-capable parts, recovery begins on the rising edge of the ninth
wake clock (Sleep Mode). The power sequencing tables give a maximum `tREC`
of 400 microseconds. Allow at least `sleepRecoveryUs()` before normal access.
With `Config::nowMs` the driver gates access while `WAKING`. Without it the
caller must time the wait even though the state changes to `AWAKE` immediately
after a successful wake.

The Software Reset Sequence or Command Retry section describes nine repetitions
of START plus one data bit set to 1 before a read or write. Release SDA to the
pull-up for a 1. Never drive it high against a device holding it low.
