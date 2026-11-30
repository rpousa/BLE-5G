# OM-UBX200-001 vs OM-UBX100-001 / UBX100 SDK 5.3.0

Measured 2026-11-30 on the core PC's FRDM-MCXN947 (HKGKT4MWVNMK1) with `ubx_probe`
(this folder, NXP HRML from github.com/nxp-appcodehub/gs-ubx100-sdk, UBX100 SDK 5.3.0).
NXP publishes nothing on the UBX200, so everything below comes from the device's own answers.
Only read queries and RAM-only mode selection were sent: nothing transmitted, nothing written to flash or NV memory.

## Same as the UBX100
- **Board:** mikroBUS add-on; host SPI on FLEXCOMM6 (P3_20 SDO, P3_21 SCK, P3_22 SDI), CS_N P3_23, RST_N P1_3.
- **Pin variant:** HRML "OM_UBX100_001_REV_B" (IRQ_N P5_7, RDY_N P3_19) works as is.
- **Transport:** FSCI framing (STX 0x02, opcode group, message type, length, checksum); error frame D0 FF.
- **Opcode groups:** D0 common, D2 W-MBus, D3 Wi-SUN, DE utils (DD flash loader and DF test not tried).
- **GetVersion (DE 02) layout:** status + "xxxx.yyyy.zzzz-rel-<git>" string.

## Different

| Item | UBX100 (SDK 5.3.0) | UBX200 (as found) |
|---|---|---|
| Modem firmware | 5.3.0 | **0001.0000.000d-rel-542f61f = 1.0.13** |
| Connect (D0 01) | host major must be 5 | refuses host 5.3.0 (status 8 NOT_CONNECTED); **accepts host "0001.0000.0000"** |
| HRML GetVersion() | expects 64 bytes of version data | reply is shorter (31 bytes), so HRML returns ERROR (strict length check) |
| GetHardwareID (DE 03) | >= 8 bytes ASCII | 3 bytes: `00 01 01` |
| GetSupportedProtocols (DE 04) | count + up to 16 x 16-byte names (257 bytes) | 16 zero bytes (no list) |
| GetTemperature (DE 05) | supported | status 0x1F ERROR (not implemented) |
| GetBatteryVoltage (DE 06) | supported | supported, raw 0x00C3 (unit not documented) |
| GetBoardCfg (DE 0E), RX/TX switch, PA, LNA | 5-byte cfg (enable, t_on, t_off) | status 0, no data |
| GetBoardCfg (DE 0E), TCXO | supported | status 6 INVALID_OPERATION |
| GetTxPowerLimits (D0 10) | no payload, 2 bytes back | before a mode: status 5 MODE_NOT_SELECTED; after one: status 3 INVALID_PARAMETER (request format differs) |
| GetState (D0 17) | 1-byte enum | 4-byte value (0) |
| W-MBus SetMode (D2 01) modes | 6 (meter/other x S, T, C) | **11 accepted (0-10)**, 11+ rejected; extra modes are probably N/F/R2 or S1/S2-type splits |
| Wi-SUN SetMode (D3 01) modes | 11 (1A..4B + 4 "shaped") | **7 accepted (0-6 = 1A, 1B, 2A, 2B, 3, 4A, 4B)**, with and without FEC; no shaped modes |

## What it means for using it
- HRML 5.3.0 can't be used as is: its version checks and reply layouts are for 5.x. It needs a thin host layer
  that sends host version 1.0 at Connect and parses the 1.0 reply formats. The FSCI framing and HAL can stay.
- Do not flash RadioModem_UBX100.bin (5.3.0) onto the UBX200: different chip revision, unknown compatibility.
- Fastest PHY found: Wi-SUN mode 4A/4B (FSK, 200 kbit/s in the Wi-SUN FAN PHY table); W-MBus C/T 100 kbit/s.
- Next to verify: TX/RX payload commands (D0 07/09/0C/0D) and the power-step format, board to board (needs the
  second board, RBFYYLHFSXOBG on the UE PC: udev rule for the MCU-Link missing there).

## Radio commands (2026-11-30, ubxlink v1 on both boards)

| Request | UBX100 5.3.0 meaning | UBX200 1.0.13 answer |
|---|---|---|
| D0 06 + u32 Hz | SetTxFrequency | OK (869.525 / 868.95 MHz) |
| D0 05 + u32 Hz | SetRxFrequency | ERROR (0x1F) at every payload length and frequency tried |
| D0 07 + u32 timeout | TriggerRx | INVALID_PARAMETER (3) at payload lengths 0-12 |
| D0 0D + bytes | SetTxPayload | OK |
| D0 09 | TriggerTx | ERROR (0x1F) |
| D0 0F + u8 | SetTxPower | only 195..255 accepted (signed -61..-1?) |
| D0 0A (no payload) | TriggerTxRx | **OK: started a radio operation**, radio BUSY afterwards |
| D0 0E / 12 / 17 / 18 / 1E | GetRxPayload? / SetTriggerRxTimestamp / GetState / ? / ? | OK with no payload |
| D0 1A + 4 bytes | (none) | OK: unknown, possibly a setting |
| D0 20 | (none) | radio stopped answering; recovered by hardware reset (RST_N) |

Lesson: scanning unknown D0 numbers can start TX/RX (0x0A did). Don't scan further without NXP's UBX200
command reference; `ubxlink reset` (RST_N pulse) recovers a stuck radio.

## From NXP's public UBX100 docs (SDK release notes + UM12034 rev 5.3.0)
- UBX100 firmware history: 0.1 (W-MBus S TX) ... 1.0 (S/C/T complete) ... 3.0 (Wi-SUN, TriggerTxRx, flash loader,
  global 860-930 MHz limits) ... 5.3.0. The UBX200's "1.0.13" has Wi-SUN and TriggerTxRx, so it is its own
  version line (restarted at 1.0), feature-wise near UBX100 3.x-5.x, not UBX100 1.0.
- Power: since UBX100 1.0, SetTxPower takes steps 0-255 mapped through Get/SetTxPowerLimits. The UBX200 accepts
  only 195-255, consistent with stored limits restricting the step range.
- NXP's documented RX sequence (UM12034 sec. 7: HW reset, 5 ms, Connect, W-MBus METER_S, TriggerRx(0)) fails on the
  UBX200 with INVALID_PARAMETER at D0 07, as do D0 07 + 100 ms in all 11 W-MBus and 7 Wi-SUN modes.
  So D0 07 is not TriggerRx (or has another layout) in UBX200 fw 1.0.13.
- UM12150 (OM-UBX100-001 board manual) is behind an NXP login (404 without one); it covers the UBX100 board anyway.

## TX/RX attempts at minimum power (step 195), both boards, 2026-11-30
- With power 195 set, D0 08 / 09 / 0A / 0B / 0C are all accepted (status 0). Without a valid power D0 09 is
  still accepted, D0 08/09 (TriggerTx) earlier returned ERROR when power was invalid.
- After any of them the radio stays busy: GetNotification (D0 13) and Abort answer BUSY (4), IRQ_N never goes
  low, D0 1E reads 5 (after 08/09) or 1/2/3 (after 0A/0B/0C). Only a hardware reset (RST_N) recovers.
- Driving the TCXO supply pin P23 high with SetPort (DE 0A, aux GPIO 4; RAM only) changes nothing.
- Two-board grid (UE board listening with D0 09 or 08 in W-MBus mode 0, core board sending 8 bytes with each of
  08/09/0A/0B/0C at power 195): nothing received in any of the 10 combinations.
- Working theory: no radio clock (UM12034: without an external oscillator "no radio operation is possible";
  UBX100 >= 3.0 reports LIMITED_CLOCK at Connect, UBX200 1.0 reports nothing). GetBoardCfg returns no data for
  RX/TX switch, PA, LNA and INVALID_OPERATION for TCXO, i.e. the NV board configuration looks unprovisioned.
  Fix would be SetBoardCfg (DE 0F, NV write): not done, needs the owner's OK.
- SetBoardCfg(TCXO, enable=1, t_on=2000, t_off=0) on the core board (owner approved): refused with status 6
  INVALID_OPERATION, nothing written (read-back unchanged). TCXO is not host-configurable in fw 1.0.13; TX
  still hangs in state 5. Other components (PA/LNA/switches) deliberately not written. Next step needs NXP.
