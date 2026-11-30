/*
 * ubx_probe: identify the NXP UBX radio on the FRDM-MCXN947 mikroBUS socket (OM-UBX100-001 / OM-UBX200-001)
 * with NXP's Host Radio Modem Library (HRML, UBX100 SDK 5.3.0).
 *
 * Only queries: version, hardware ID, supported protocols, board configuration, TX power limits, temperature,
 * supply voltage, radio state. Nothing is transmitted and nothing is written to the radio's flash or NV memory.
 * Pin variant: build with -DUBX_REV=A or B (IRQ_N/RDY_N on P3_19/P5_7 swapped between the two).
 * Output: debug UART (MCU-Link VCOM), 115200 8N1, repeated every 10 s.
 */
#include <string.h>
#include "fsl_debug_console.h"
#include "fsl_clock.h"
#include "fsl_gpio.h"
#include "app.h"
#include "board.h"
#include "phscaRadioModemCommon.h"
#include "phscaRadioModemUtils.h"
#include "phscaFsci.h"
#include "phscaUtilsHostSoftwareVersion.h"


/* quiet variant: returns the 32-bit status word of the confirmation (0xFFFFFFFF on transport failure) */
static uint32_t req(uint8_t og, uint8_t mt, const uint8_t *pl, uint16_t n, uint8_t *out, uint32_t *outlen)
{
    phscaFsci_ResetBuffer();
    phscaFsci_BufferInfo_t *const b = phscaFsci_GetBufferInfo();
    for (uint16_t i = 0; i < n; i++) b->bufferAddress[i] = pl[i];
    phscaFsci_Status_t fs = phscaFsci_AssembleFrame(og, mt, n);
    if (fs == PHSCA_FSCI_STATUS_SUCCESS) fs = phscaFsci_TransceiveFrame();
    if (fs != PHSCA_FSCI_STATUS_SUCCESS) return 0xFFFFFFFFu;
    uint32_t len = phscaFsci_GetApplicationDataLength();
    if (out && outlen) { uint32_t m = len < *outlen ? len : *outlen; for (uint32_t i = 0; i < m; i++) out[i] = b->bufferAddress[i]; *outlen = m; }
    return (uint32_t)b->bufferAddress[0] | ((uint32_t)b->bufferAddress[1] << 8) | ((uint32_t)b->bufferAddress[2] << 16) |
           ((uint32_t)b->bufferAddress[3] << 24);
}

static void mode_scan(const char *name, uint8_t og, int with_fec)
{
    PRINTF("--- %s SetMode scan (%02X 01), then GetTxPowerLimits (D0 10)\r\n", name, og);
    for (uint32_t m = 0; m < 16; m++) {
        for (int fec = 0; fec <= with_fec; fec++) {
            uint8_t pl[5] = {(uint8_t)m, 0, 0, 0, (uint8_t)fec};
            uint32_t st = req(og, 0x01, pl, with_fec ? 5 : 4, NULL, NULL);
            PRINTF("  mode %u%s: status %u", (unsigned)m, with_fec ? (fec ? " FEC" : "    ") : "", (unsigned)st);
            if (st == 0) {
                uint8_t o[16]; uint32_t ol = sizeof(o);
                uint32_t s2 = req(0xD0, 0x10, NULL, 0, o, &ol);
                PRINTF("  power limits: status %u data", (unsigned)s2);
                for (uint32_t i = 4; i < ol; i++) PRINTF(" %02X", o[i]);
            }
            PRINTF("\r\n");
        }
    }
}

/* send one FSCI request (opcode group, message type, optional payload) and dump the raw confirmation */
static void raw(const char *name, uint8_t og, uint8_t mt, const uint8_t *pl, uint16_t n)
{
    phscaFsci_ResetBuffer();
    phscaFsci_BufferInfo_t *const b = phscaFsci_GetBufferInfo();
    for (uint16_t i = 0; i < n; i++) b->bufferAddress[i] = pl[i];
    phscaFsci_Status_t fs = phscaFsci_AssembleFrame(og, mt, n);
    if (fs == PHSCA_FSCI_STATUS_SUCCESS) fs = phscaFsci_TransceiveFrame();
    uint32_t len = phscaFsci_GetApplicationDataLength();
    PRINTF("raw %s (%02X %02X) -> fsci=%d len=%u:", name, og, mt, (int)fs, (unsigned)len);
    if (len > 300) len = 300;
    for (uint32_t i = 0; i < len; i++) PRINTF("%s%02X", (i % 32) ? " " : "\r\n    ", b->bufferAddress[i]);
    PRINTF("\r\n    ascii: ");
    for (uint32_t i = 0; i < len; i++) { uint8_t c = b->bufferAddress[i]; PRINTF("%c", (c >= 32 && c < 127) ? c : (c ? '.' : '|')); }
    PRINTF("\r\n");
}

#if defined(OM_UBX100_001_REV_A) && OM_UBX100_001_REV_A
#define REV "A (IRQ_N P3_19, RDY_N P5_7)"
#else
#define REV "B (IRQ_N P5_7, RDY_N P3_19)"
#endif

static const char *st(phscaRadioModem_Status_t s)
{
    switch (s) {
    case PHSCA_RADIOMODEM_STATUS_SUCCESS: return "SUCCESS";
    case PHSCA_RADIOMODEM_STATUS_TIMEOUT: return "TIMEOUT";
    case PHSCA_RADIOMODEM_STATUS_HOST_TIMEOUT: return "HOST_TIMEOUT";
    case PHSCA_RADIOMODEM_STATUS_INVALID_PARAMETER: return "INVALID_PARAMETER";
    case PHSCA_RADIOMODEM_STATUS_BUSY: return "BUSY";
    case PHSCA_RADIOMODEM_STATUS_NOT_INITIALIZED: return "NOT_INITIALIZED";
    case PHSCA_RADIOMODEM_STATUS_NOT_CONNECTED: return "NOT_CONNECTED (major/minor version mismatch)";
    case PHSCA_RADIOMODEM_STATUS_INVALID_RESPONSE: return "INVALID_RESPONSE";
    case PHSCA_RADIOMODEM_STATUS_LIMITED_CLOCK: return "LIMITED_CLOCK";
    case PHSCA_RADIOMODEM_STATUS_UNKNOWN_COMMAND: return "UNKNOWN_COMMAND";
    case PHSCA_RADIOMODEM_STATUS_NOT_IMPLEMENTED: return "NOT_IMPLEMENTED";
    case PHSCA_RADIOMODEM_STATUS_ERROR: return "ERROR";
    default: return "?";
    }
}

static void delay_ms(uint32_t ms) { SDK_DelayAtLeastUs(ms * 1000u, SystemCoreClock); }

static void print_ascii_list(const uint8_t *b, uint32_t n)
{
    /* NUL-separated ASCII strings */
    PRINTF("    ");
    for (uint32_t i = 0; i < n; i++) {
        if (b[i] == 0) PRINTF(" | ");
        else PRINTF("%c", (b[i] >= 32 && b[i] < 127) ? b[i] : '.');
    }
    PRINTF("\r\n");
}

static int get_version(void)
{
    static uint8_t buf[128];
    uint32_t len = sizeof(buf);
    memset(buf, 0, sizeof(buf));
    phscaRadioModem_Status_t s = phscaRadioModemUtils_GetVersion(buf, &len);
    PRINTF("GetVersion: %s, %u bytes (host lib | modem fw | modem hw)\r\n", st(s), (unsigned)len);
    if (s == PHSCA_RADIOMODEM_STATUS_SUCCESS) print_ascii_list(buf, len);
    return s == PHSCA_RADIOMODEM_STATUS_SUCCESS;
}

static void query_all(void)
{
    phscaRadioModem_Status_t s;

    uint8_t hw[32]; uint8_t hwlen = sizeof(hw);
    memset(hw, 0, sizeof(hw));
    s = phscaRadioModemUtils_GetHardwareID(hw, &hwlen);
    PRINTF("GetHardwareID: %s, %u bytes: ", st(s), hwlen);
    for (int i = 0; i < hwlen && i < (int)sizeof(hw); i++) PRINTF("%c", (hw[i] >= 32 && hw[i] < 127) ? hw[i] : '.');
    PRINTF("  [");
    for (int i = 0; i < hwlen && i < (int)sizeof(hw); i++) PRINTF("%02X", hw[i]);
    PRINTF("]\r\n");

    static phscaRadioModem_SupportedProtocols_t sp;
    memset(&sp, 0, sizeof(sp));
    s = phscaRadioModemUtils_GetSupportedProtocols(&sp);
    PRINTF("GetSupportedProtocols: %s, %u protocol(s)\r\n", st(s), sp.numberOfSupportedProtocols);
    for (unsigned i = 0; i < sp.numberOfSupportedProtocols && i < PHSCA_RADIOMODEM_MAX_NUM_OF_SUPPORTED_PROTOCOLS; i++) {
        PRINTF("    [%u] ", i);
        for (unsigned j = 0; j < PHSCA_RADIOMODEM_PROTOCOL_DESCRIPTION_DATA_SIZE; j++) {
            uint8_t c = sp.protocolData[i][j];
            if (!c) break;
            PRINTF("%c", (c >= 32 && c < 127) ? c : '.');
        }
        PRINTF("   (");
        for (unsigned j = 0; j < PHSCA_RADIOMODEM_PROTOCOL_DESCRIPTION_DATA_SIZE; j++) PRINTF("%02X", sp.protocolData[i][j]);
        PRINTF(")\r\n");
    }

    static const char *comp[] = {"RX switch", "TX switch", "external PA", "LNA", "TCXO"};
    for (int c = 0; c < PHSCA_RADIOMODEM_RF_COMPONENTS_MAX; c++) {
        phscaRadioModem_ComponentCfg_t cfg;
        memset(&cfg, 0, sizeof(cfg));
        s = phscaRadioModemUtils_GetBoardCfg((phscaRadioModem_Component_t)c, &cfg);
        PRINTF("GetBoardCfg(%s): %s enable=%u t_on=%u t_off=%u\r\n", comp[c], st(s), cfg.enable, cfg.t_on, cfg.t_off);
    }

    phscaRadioModem_PowerLimits_t pl = {0, 0};
    s = phscaRadioModemCommon_GetTxPowerLimits(&pl);
    PRINTF("GetTxPowerLimits: %s min=%d max=%d (power steps)\r\n", st(s), pl.minPowerLevel, pl.maxPowerLevel);

    int16_t t = 0;
    s = phscaRadioModemUtils_GetTemperature(&t);
    PRINTF("GetTemperature: %s %d (raw, see UM)\r\n", st(s), t);

    uint16_t v = 0;
    s = phscaRadioModemUtils_GetBatteryVoltage(&v, PHSCA_RADIOMODEM_VOLTAGE_MEASUREMENT_IMMEDIATE);
    PRINTF("GetBatteryVoltage: %s %u (raw, see UM)\r\n", st(s), v);

    phscaRadioModem_CurrentState_t rs = PHSCA_RADIOMODEM_CURRENT_STATE_COUNT;
    s = phscaRadioModemCommon_GetRadioState(&rs);
    PRINTF("GetRadioState: %s state=%u (0 RX active, 1 RX in progress, 2 TX active, 3 idle)\r\n", st(s), rs);
}

int main(void)
{
    BOARD_InitHardware();
    /* HRML clocks: FLEXCOMM6 (SPI) from PLL_DIV = PLL0 150 MHz / 6 = 25 MHz, CTIMER4 from PLL0 */
    CLOCK_AttachClk(kPLL0_to_PLLCLKDIV);
    CLOCK_SetClkDiv(kCLOCK_DivPllClk, 6U);

    for (int run = 0;; run++) {
        PRINTF("\r\n=== ubx_probe run %d, pin variant rev %s ===\r\n", run, REV);
        phscaRadioModem_Status_t s = phscaRadioModemCommon_Init();
        PRINTF("Init: %s\r\n", st(s));
        PRINTF("lines: P3_19=%u P5_7=%u\r\n", (unsigned)GPIO_PinRead(GPIO3, 19), (unsigned)GPIO_PinRead(GPIO5, 7));

        if (!get_version()) {
            s = phscaRadioModemUtils_Reset(PHSCA_RADIOMODEM_RESET_HARD_PHYSICAL);
            PRINTF("Reset(HARD_PHYSICAL): %s\r\n", st(s));
            delay_ms(50);
            get_version();
        }
        raw("GetVersion", 0xDE, 0x02, NULL, 0);
        raw("Connect(host 5.3.0)", 0xD0, 0x01, (const uint8_t *)hostSoftwareVersion, PHSCA_HRMI_HOST_SOFTWARE_VERSION_LENGTH);
        {
            /* present host version 1.0.x: the modem accepts a host with its own major version */
            static const char v1[PHSCA_HRMI_HOST_SOFTWARE_VERSION_LENGTH] = "0001.0000.0000-rel-0000000";
            raw("Connect(host 1.0.0)", 0xD0, 0x01, (const uint8_t *)v1, PHSCA_HRMI_HOST_SOFTWARE_VERSION_LENGTH);
        }
        raw("GetHardwareID", 0xDE, 0x03, NULL, 0);
        raw("GetSupportedProtocols", 0xDE, 0x04, NULL, 0);
        raw("GetTemperature", 0xDE, 0x05, NULL, 0);
        raw("GetTxPowerLimits", 0xD0, 0x10, NULL, 0);
        raw("GetState", 0xD0, 0x17, NULL, 0);
        for (uint8_t c = 0; c < 5; c++) raw("GetBoardCfg(component)", 0xDE, 0x0E, &c, 1);
        { uint8_t m = 0; raw("GetBatteryVoltage(now)", 0xDE, 0x06, &m, 1); }
        mode_scan("W-MBus", 0xD2, 0);
        mode_scan("Wi-SUN", 0xD3, 1);
        raw("GetState", 0xD0, 0x17, NULL, 0);
        s = phscaRadioModemCommon_Connect();
        PRINTF("Connect: %s\r\n", st(s));
        if (s == PHSCA_RADIOMODEM_STATUS_SUCCESS || s == PHSCA_RADIOMODEM_STATUS_LIMITED_CLOCK) query_all();
        PRINTF("=== end ===\r\n");
        delay_ms(10000);
    }
}
