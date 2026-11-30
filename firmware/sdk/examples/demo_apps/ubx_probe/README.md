# NXP UBX sub-GHz radio on the FRDM-MCXN947 (30 Nov 2026)

Firmware for the OM-UBX200-001 mikroBUS radios on the two FRDM-MCXN947 boards (core HKGKT4MWVNMK1, UE RBFYYLHFSXOBG).
Findings and the UBX200 against UBX100 comparison: [UBX200_vs_UBX100.md](UBX200_vs_UBX100.md). Status: the radios
connect and configure, but every TX/RX trigger stays busy (needs NXP's UBX200 fw 1.0.13 command reference).

| Example | What |
|---|---|
| `ubx_probe` | read-only identification of the radio (version, hardware ID, modes, board config) |
| `ubxlink` | text-command modem on the MCU-Link VCOM, 115200 baud; host tool `nxp-tools/ubx_cmd.py`; image `firmware/images/ubxlink_v1.bin` |
| `lora_probe` | bit-banged SPI probe for SX127x/SX126x/SX128x/LR11xx on the Arduino header and mikroBUS (found none) |

**HRML is not in this repository** (NXP proprietary licence). Both UBX examples build against NXP's Host Radio Modem
Library from the UBX100 SDK 5.3.0, https://github.com/nxp-appcodehub/gs-ubx100-sdk: copy its `hrml/` folder
(`fsci`, `hal`, `interface`) to `examples/demo_apps/ubx_probe/hrml/` in the MCUXpresso SDK tree. Build:

    west build -p always -b frdmmcxn947 examples/demo_apps/ubxlink -Dcore_id=cm33_core0 -d ../build_ubxlink -DUBX_REV=B
    pyocd load -t mcxn947vdf ../build_ubxlink/ubxlink_cm33_core0.bin --probe <serial>
