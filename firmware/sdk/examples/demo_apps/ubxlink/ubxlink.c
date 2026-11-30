/*
 * ubxlink: text-command modem for the NXP OM-UBX200-001 (UBX200, modem firmware 1.0.x) on the FRDM-MCXN947
 * mikroBUS socket. A host script drives it over the MCU-Link VCOM (115200 8N1), one command per line:
 *
 *   connect                      init HRML transport, Connect with host version 1.0 (the UBX200 rejects 5.x)
 *   mode wmbus <n>               W-MBus SetMode (D2 01), n = 0..10 accepted by fw 1.0.13
 *   mode wisun <n> <fec>         Wi-SUN SetMode (D3 01), n = 0..6 (1A,1B,2A,2B,3,4A,4B), fec 0/1
 *   freq <rx|tx> <hz>            SetRx/TxFrequency (D0 05 / D0 06)
 *   power <steps>                SetTxPower (D0 0F)
 *   tx <hex>                     SetTxPayload (D0 0D) + TriggerTx (D0 09), wait for the notification
 *   rx <timeout_us>              TriggerRx (D0 07), wait for the notification, GetRxPayload (D0 0C) on RXDONE
 *   notif | state | abort        GetNotification (D0 13) | GetState (D0 17) | Abort (D0 16)
 *   raw <og> <mt> [hex]          any request, except the ones that can change the radio's flash/NV/power state
 *
 * Every answer is one line: "OK ..." or "ERR ...", replies as raw hex (status word first), because the 1.0
 * reply formats are undocumented (see ubx_probe/UBX200_vs_UBX100.md).
 */
#include <string.h>
#include <stdlib.h>
#include "fsl_debug_console.h"
#include "fsl_clock.h"
#include "fsl_gpio.h"
#include "app.h"
#include "board.h"
#include "phscaRadioModemCommon.h"
#include "phscaFsci.h"
#include "phscaUtilsHostSoftwareVersion.h"
#include "phscaRadioModemUtils.h"

#define MAXP 512
static uint8_t rbuf[MAXP];
static uint32_t rlen;

static void delay_us(uint32_t us) { SDK_DelayAtLeastUs(us, SystemCoreClock); }

/* one FSCI request; reply payload (status word first) in rbuf/rlen. Returns status word or 0xFFFFFFFF. */
static uint32_t req(uint8_t og, uint8_t mt, const uint8_t *pl, uint32_t n)
{
    phscaFsci_ResetBuffer();
    phscaFsci_BufferInfo_t *const b = phscaFsci_GetBufferInfo();
    if (n > b->bufferSize) return 0xFFFFFFFEu;
    for (uint32_t i = 0; i < n; i++) b->bufferAddress[i] = pl[i];
    phscaFsci_Status_t fs = phscaFsci_AssembleFrame(og, mt, (uint16_t)n);
    if (fs == PHSCA_FSCI_STATUS_SUCCESS) fs = phscaFsci_TransceiveFrame();
    rlen = 0;
    if (fs != PHSCA_FSCI_STATUS_SUCCESS) return 0xFFFFFFFFu;
    uint32_t len = phscaFsci_GetApplicationDataLength();
    if (len > MAXP) len = MAXP;
    memcpy(rbuf, b->bufferAddress, len);
    rlen = len;
    return len >= 4 ? (uint32_t)rbuf[0] | ((uint32_t)rbuf[1] << 8) | ((uint32_t)rbuf[2] << 16) | ((uint32_t)rbuf[3] << 24)
                    : 0xFFFFFFFDu;
}
static uint32_t u32(const uint8_t *p) { return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24); }
static void hexout(const uint8_t *p, uint32_t n)
{
    static const char h[] = "0123456789ABCDEF";
    char o[3] = {0, 0, 0};
    for (uint32_t i = 0; i < n; i++) { o[0] = h[p[i] >> 4]; o[1] = h[p[i] & 15]; PRINTF("%s", o); }
}
static void reply(const char *tag, uint32_t st)
{
    PRINTF("%s %s st=%u raw=", st == 0 ? "OK" : "ERR", tag, (unsigned)st);
    hexout(rbuf, rlen);
    PRINTF("\r\n");
}
static int hexin(const char *s, uint8_t *out, int max)
{
    int n = 0;
    while (s && s[0] && s[1] && n < max) {
        char t[3] = {s[0], s[1], 0};
        out[n++] = (uint8_t)strtoul(t, NULL, 16);
        s += 2;
    }
    return n;
}
static void le32(uint8_t *p, uint32_t v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }

/* wait for a notification other than NONE; result in rbuf. Returns notification type or 0 on timeout. */
static uint32_t wait_notif(uint32_t timeout_ms)
{
    for (uint32_t t = 0; t <= timeout_ms; t += 2) {
        if (t % 20 == 0 || GPIO_PinRead(GPIO5, 7) == 0) {   /* IRQ_N (rev B: P5_7) low or every 20 ms */
            uint32_t st = req(0xD0, 0x13, NULL, 0);
            if (st == 0 && rlen >= 8 && u32(&rbuf[4]) != 0) return u32(&rbuf[4]);
        }
        delay_us(2000);
    }
    return 0;
}

static int connected;
static void cmd_connect(void)
{
    phscaRadioModem_Status_t s = phscaRadioModemCommon_Init();
    static const char v1[PHSCA_HRMI_HOST_SOFTWARE_VERSION_LENGTH] = "0001.0000.0000-rel-0000000";
    uint32_t st = req(0xD0, 0x01, (const uint8_t *)v1, PHSCA_HRMI_HOST_SOFTWARE_VERSION_LENGTH);
    connected = (st == 0);
    PRINTF("(init=%u) ", (unsigned)s);
    reply("connect", st);
}

/* request numbers that can change flash, NV settings or power state: never sent from here */
static int blocked(uint8_t og, uint8_t mt)
{
    if (og == 0xDD) return 1;                                     /* flash loader */
    if (og == 0xDE && (mt == 0x08 || mt == 0x09 || mt == 0x0F)) return 1; /* ActivateFlashLoader, SetPowerMode, SetBoardCfg */
    if (og == 0xD0 && mt == 0x11) return 1;                       /* SetTxPowerLimits */
    return 0;
}

static void handle(char *line)
{
    char *argv[8]; int argc = 0;
    for (char *t = strtok(line, " \t"); t && argc < 8; t = strtok(NULL, " \t")) argv[argc++] = t;
    if (!argc) return;
    static uint8_t pl[MAXP];
    uint32_t st;

    if (!strcmp(argv[0], "connect")) { cmd_connect(); return; }
    if (!strcmp(argv[0], "ping")) { PRINTF("OK pong ubxlink v1\r\n"); return; }
    if (!strcmp(argv[0], "reset")) { /* hardware reset of the UBX via RST_N (P1_3), then reconnect */
        phscaRadioModemCommon_Init();
        phscaRadioModem_Status_t r = phscaRadioModemUtils_Reset(PHSCA_RADIOMODEM_RESET_HARD_PHYSICAL);
        delay_us(100000);
        PRINTF("(hwreset=%u) ", (unsigned)r);
        cmd_connect();
        return;
    }
    if (!strcmp(argv[0], "pins")) {
        PRINTF("OK pins IRQ_N(P5_7)=%u RDY_N(P3_19)=%u\r\n", (unsigned)GPIO_PinRead(GPIO5, 7), (unsigned)GPIO_PinRead(GPIO3, 19));
        return;
    }
    if (!connected) { PRINTF("ERR not connected (send: connect)\r\n"); return; }

    if (!strcmp(argv[0], "mode") && argc >= 3) {
        uint32_t m = strtoul(argv[2], NULL, 0);
        le32(pl, m);
        if (!strcmp(argv[1], "wmbus")) st = req(0xD2, 0x01, pl, 4);
        else { pl[4] = argc >= 4 ? (uint8_t)atoi(argv[3]) : 0; st = req(0xD3, 0x01, pl, 5); }
        reply("mode", st);
    } else if (!strcmp(argv[0], "freq") && argc >= 3) {
        le32(pl, strtoul(argv[2], NULL, 0));
        st = req(0xD0, argv[1][0] == 't' ? 0x06 : 0x05, pl, 4);
        reply("freq", st);
    } else if (!strcmp(argv[0], "power") && argc >= 2) {
        pl[0] = (uint8_t)atoi(argv[1]);
        st = req(0xD0, 0x0F, pl, 1);
        reply("power", st);
    } else if (!strcmp(argv[0], "tx") && argc >= 2) {
        int n = hexin(argv[1], pl, MAXP);
        st = req(0xD0, 0x0D, pl, n);
        if (st) { reply("txpayload", st); return; }
        st = req(0xD0, 0x09, NULL, 0);
        if (st) { reply("txtrigger", st); return; }
        uint32_t ty = wait_notif(3000);
        PRINTF("%s tx notif=%u raw=", ty == 2 ? "OK" : "ERR", (unsigned)ty);
        hexout(rbuf, rlen);
        PRINTF("\r\n");
    } else if (!strcmp(argv[0], "rx") && argc >= 2) {
        uint32_t to = strtoul(argv[1], NULL, 0);
        le32(pl, to);
        st = req(0xD0, 0x07, pl, 4);
        if (st) { reply("rxtrigger", st); return; }
        uint32_t ty = wait_notif(to / 1000 + 2000);
        static uint8_t nb[64]; uint32_t nl = rlen < sizeof(nb) ? rlen : sizeof(nb);
        memcpy(nb, rbuf, nl);
        if (ty == 1) {
            st = req(0xD0, 0x0C, NULL, 0);
            PRINTF("OK rx notif=");
            hexout(nb, nl);
            PRINTF(" payload_st=%u payload=", (unsigned)st);
            hexout(rbuf, rlen);
            PRINTF("\r\n");
        } else {
            if (ty == 0) req(0xD0, 0x16, NULL, 0); /* timeout: abort the RX */
            PRINTF("ERR rx notif=%u raw=", (unsigned)ty);
            hexout(nb, nl);
            PRINTF("\r\n");
        }
    } else if (!strcmp(argv[0], "boardcfg-write") && argc >= 5) {
        /* SetBoardCfg (DE 0F): writes the radio's NV memory. Explicit command only, never via raw. */
        pl[0] = (uint8_t)atoi(argv[1]);                         /* component: 0 RX sw, 1 TX sw, 2 PA, 3 LNA, 4 TCXO */
        pl[1] = (uint8_t)atoi(argv[2]);                         /* enable */
        uint32_t ton = strtoul(argv[3], NULL, 0), toff = strtoul(argv[4], NULL, 0);
        if (ton > 32768 || toff > 32768) { PRINTF("ERR boardcfg t_on/t_off > 32768\r\n"); return; }
        pl[2] = ton; pl[3] = ton >> 8; pl[4] = toff; pl[5] = toff >> 8;
        reply("boardcfg-write", req(0xDE, 0x0F, pl, 6));
    } else if (!strcmp(argv[0], "notif")) {
        reply("notif", req(0xD0, 0x13, NULL, 0));
    } else if (!strcmp(argv[0], "state")) {
        reply("state", req(0xD0, 0x17, NULL, 0));
    } else if (!strcmp(argv[0], "abort")) {
        reply("abort", req(0xD0, 0x16, NULL, 0));
    } else if (!strcmp(argv[0], "raw") && argc >= 3) {
        uint8_t og = (uint8_t)strtoul(argv[1], NULL, 16), mt = (uint8_t)strtoul(argv[2], NULL, 16);
        if (blocked(og, mt)) { PRINTF("ERR raw %02X %02X refused (flash/NV/power)\r\n", og, mt); return; }
        int n = argc >= 4 ? hexin(argv[3], pl, MAXP) : 0;
        reply("raw", req(og, mt, pl, n));
    } else {
        PRINTF("ERR unknown command\r\n");
    }
}

int main(void)
{
    BOARD_InitHardware();
    CLOCK_AttachClk(kPLL0_to_PLLCLKDIV);   /* HRML: FLEXCOMM6 SPI clock = PLL0 150 MHz / 6 */
    CLOCK_SetClkDiv(kCLOCK_DivPllClk, 6U);
    PRINTF("\r\nubxlink v1 ready\r\n");
    static char line[1200];
    int n = 0;
    for (;;) {
        int c = GETCHAR();
        if (c == '\r' || c == '\n') {
            line[n] = 0;
            if (n) handle(line);
            n = 0;
        } else if (n < (int)sizeof(line) - 1) {
            line[n++] = (char)c;
        }
    }
}
