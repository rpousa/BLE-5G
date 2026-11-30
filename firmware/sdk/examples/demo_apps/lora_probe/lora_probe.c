/*
 * lora_probe: find out which LoRa radio (if any) sits on the FRDM-MCXN947 Arduino header.
 *
 * Bit-banged SPI on D11 (MOSI, P0_24), D12 (MISO, P0_26), D13 (SCK, P0_25). Every plausible
 * chip-select pin is tried with the identification reads of each Semtech family:
 *   SX127x/RFM9x : read RegVersion 0x42           -> 0x12 (SX1276/77/78/79), 0x22 (SX1272)
 *   SX126x       : ReadRegister 0x0740/0x0741      -> 0x14 0x24 (private LoRa sync word at reset),
 *                  ReadRegister 0x0320 (16 bytes)  -> version string on most parts
 *   SX128x       : ReadRegister 0x0153/0x0154      -> firmware version (e.g. 0xA9 0xB5)
 *   LR11xx       : GetVersion 0x0101               -> hw, type (1=LR1110 2=LR1120 3=LR1121), fw
 * Semtech shields use BUSY on D3. A0/A1 (RESET, band select) have no GPIO in the Zephyr map, so
 * the radio is not reset: it runs from its own power-on reset. Output: debug UART, 115200 8N1.
 * Read-only towards the radio: nothing is written to its registers or sent over the air.
 */
#include "fsl_debug_console.h"
#include "fsl_gpio.h"
#include "fsl_port.h"
#include "fsl_clock.h"
#include "app.h"
#include "board.h"

typedef struct { const char *name; PORT_Type *port; GPIO_Type *gpio; uint8_t pin; } pin_t;

static const pin_t P[] = {
    {"D2", PORT0, GPIO0, 29}, {"D3", PORT1, GPIO1, 23}, {"D4", PORT0, GPIO0, 30},
    {"D5", PORT1, GPIO1, 21}, {"D6", PORT1, GPIO1, 2},  {"D7", PORT0, GPIO0, 31},
    {"D8", PORT0, GPIO0, 28}, {"D9", PORT0, GPIO0, 10}, {"D10", PORT0, GPIO0, 27},
    {"D11", PORT0, GPIO0, 24}, {"D12", PORT0, GPIO0, 26}, {"D13", PORT0, GPIO0, 25},
    {"A2", PORT0, GPIO0, 14}, {"A3", PORT0, GPIO0, 22}, {"A4", PORT0, GPIO0, 15},
    {"A5", PORT0, GPIO0, 23},
    /* mikroBUS socket */
    {"mbRST", PORT1, GPIO1, 3}, {"mbCS", PORT3, GPIO3, 23}, {"mbSCK", PORT3, GPIO3, 21},
    {"mbMISO", PORT3, GPIO3, 22}, {"mbMOSI", PORT3, GPIO3, 20}, {"mbPWM", PORT3, GPIO3, 19},
    {"mbRX", PORT1, GPIO1, 16}, {"mbTX", PORT1, GPIO1, 17}, {"mbSCL", PORT1, GPIO1, 1},
    {"mbSDA", PORT1, GPIO1, 0},
    {"D14", PORT4, GPIO4, 0}, {"D15", PORT4, GPIO4, 1}, {"D0", PORT4, GPIO4, 3}, {"D1", PORT4, GPIO4, 2},
};
enum { D2, D3, D4, D5, D6, D7, D8, D9, D10, D11, D12, D13, A2, A3, A4, A5,
       MB_RST, MB_CS, MB_SCK, MB_MISO, MB_MOSI, MB_PWM, MB_RX, MB_TX, MB_SCL, MB_SDA, D14, D15, D0, D1, NPINS };
static int MOSI = D11, MISO = D12, SCK = D13, BUSY = D3;

static void delay_us(uint32_t us) { SDK_DelayAtLeastUs(us, SystemCoreClock); }

static void pin_mode(int i, int output, int pull)
{
    port_pin_config_t c = {
        .pullSelect = (uint8_t)pull, .pullValueSelect = kPORT_LowPullResistor, .slewRate = kPORT_SlowSlewRate,
        .passiveFilterEnable = kPORT_PassiveFilterDisable, .openDrainEnable = kPORT_OpenDrainDisable,
        .driveStrength = kPORT_LowDriveStrength, .mux = kPORT_MuxAlt0,
        .inputBuffer = kPORT_InputBufferEnable, .invertInput = kPORT_InputNormal,
        .lockRegister = kPORT_UnlockRegister};
    PORT_SetPinConfig(P[i].port, P[i].pin, &c);
    gpio_pin_config_t g = {output ? kGPIO_DigitalOutput : kGPIO_DigitalInput, 1};
    GPIO_PinInit(P[i].gpio, P[i].pin, &g);
}
static void put(int i, int v) { GPIO_PinWrite(P[i].gpio, P[i].pin, v ? 1U : 0U); }
static int get(int i) { return (int)GPIO_PinRead(P[i].gpio, P[i].pin); }

static int CPOL = 0, CPHA = 0;
static uint8_t xfer(uint8_t out)
{
    uint8_t in = 0;
    for (int b = 7; b >= 0; b--) {
        if (!CPHA) {
            put(MOSI, (out >> b) & 1); delay_us(5);
            put(SCK, !CPOL); in = (uint8_t)((in << 1) | (get(MISO) & 1)); delay_us(5);
            put(SCK, CPOL);
        } else {
            put(SCK, !CPOL); put(MOSI, (out >> b) & 1); delay_us(5);
            put(SCK, CPOL); in = (uint8_t)((in << 1) | (get(MISO) & 1)); delay_us(5);
        }
    }
    return in;
}

static int cs_pin = -1;
static void cs(int active)
{
    if (active) { pin_mode(cs_pin, 1, kPORT_PullDisable); put(cs_pin, 0); delay_us(20); }
    else { put(cs_pin, 1); delay_us(20); }
}
/* full transaction: tx[n] out, rx[n] in */
static void txn(const uint8_t *tx, uint8_t *rx, int n)
{
    cs(1);
    for (int i = 0; i < n; i++) rx[i] = xfer(tx ? tx[i] : 0);
    cs(0);
}
/* BUSY (D3 on Semtech mbed shields, PWM on mikroBUS). Returns 1 if it went low within ms milliseconds. */
static int wait_busy(int ms)
{
    if (BUSY < 0 || cs_pin == BUSY) { delay_us(10000); return 1; }
    for (int t = 0; t < ms * 10; t++) { if (!get(BUSY)) return 1; delay_us(100); }
    return 0;
}
static void hex(const uint8_t *b, int n) { for (int i = 0; i < n; i++) PRINTF("%02X ", b[i]); }

static void scan_pins(void)
{
    PRINTF("pins (pull-down / pull-up reads; equal = driven by something on the header):\r\n ");
    for (int i = 0; i < NPINS; i++) {
        pin_mode(i, 0, kPORT_PullDown); delay_us(200); int lo = get(i);
        pin_mode(i, 0, kPORT_PullUp);   delay_us(200); int hi = get(i);
        PRINTF(" %s=%d%d%s", P[i].name, lo, hi, lo == hi ? "*" : "");
    }
    PRINTF("\r\n");
}

static const int CS_CAND[] = {D7, D10, D8, D9, D6, D4, D2, D5, A2, A3, A4, A5};
static const int MB_CAND[] = {MB_CS};

static void probe_bus(const int *cand, unsigned ncand)
{
    uint8_t tx[24], rx[24];
    /* every candidate CS idles high through its pull-up; bus pins as outputs, MISO pulled up */
    for (unsigned k = 0; k < ncand; k++) pin_mode(cand[k], 0, kPORT_PullUp);
    if (BUSY >= 0) pin_mode(BUSY, 0, kPORT_PullUp);
    pin_mode(MOSI, 1, kPORT_PullDisable); put(MOSI, 0);
    pin_mode(SCK, 1, kPORT_PullDisable);  put(SCK, 0);
    pin_mode(MISO, 0, kPORT_PullUp);

    for (unsigned k = 0; k < ncand; k++) {
        cs_pin = cand[k];
        pin_mode(cs_pin, 1, kPORT_PullDisable); put(cs_pin, 1); delay_us(100);
        if (BUSY >= 0) PRINTF("CS=%s BUSY(%s)=%d\r\n", P[cs_pin].name, P[BUSY].name, get(BUSY));
        else PRINTF("CS=%s (no BUSY pin, fixed waits)\r\n", P[cs_pin].name);

        /* wake a sleeping SX126x/SX128x/LR11xx: CS pulse, then BUSY should drop */
        cs(1); delay_us(100); cs(0);
        int busy_ok = wait_busy(20);

        tx[0] = 0x42; tx[1] = 0; txn(tx, rx, 2);
        uint8_t v127 = rx[1];
        tx[0] = 0x01; tx[1] = 0; txn(tx, rx, 2);
        PRINTF("  sx127x  RegVersion=%02X RegOpMode=%02X%s\r\n", v127, rx[1],
               v127 == 0x12 ? "  <== SX1276/77/78/79 (RFM95/96/98)" : v127 == 0x22 ? "  <== SX1272" : "");

        wait_busy(20);
        tx[0] = 0x1D; tx[1] = 0x07; tx[2] = 0x40; tx[3] = 0; tx[4] = 0; tx[5] = 0; txn(tx, rx, 6);
        uint8_t s0 = rx[4], s1 = rx[5];
        wait_busy(20);
        tx[0] = 0x1D; tx[1] = 0x03; tx[2] = 0x20; for (int i = 3; i < 20; i++) tx[i] = 0; txn(tx, rx, 20);
        PRINTF("  sx126x  busy_ok=%d sync=%02X %02X%s  0x0320: ", busy_ok, s0, s1,
               (s0 == 0x14 && s1 == 0x24) || (s0 == 0x34 && s1 == 0x44) ? "  <== SX126x LoRa sync word" : "");
        for (int i = 4; i < 20; i++) PRINTF("%c", rx[i] >= 32 && rx[i] < 127 ? rx[i] : '.');
        PRINTF("\r\n");

        wait_busy(20);
        tx[0] = 0x19; tx[1] = 0x01; tx[2] = 0x53; tx[3] = 0; tx[4] = 0; tx[5] = 0; txn(tx, rx, 6);
        PRINTF("  sx128x  fw=%02X %02X\r\n", rx[4], rx[5]);

        wait_busy(20);
        tx[0] = 0x01; tx[1] = 0x01; txn(tx, rx, 2);
        int lr_busy = wait_busy(20);
        txn(NULL, rx, 5);
        PRINTF("  lr11xx  busy_ok=%d stat/hw/type/fw = ", lr_busy); hex(rx, 5);
        if (rx[2] >= 1 && rx[2] <= 3 && rx[1] != 0xFF && rx[1] != 0x00)
            PRINTF(" <== LR11%s0", rx[2] == 1 ? "1" : rx[2] == 2 ? "2" : "2 (LR1121)");
        PRINTF("\r\n");

        pin_mode(cs_pin, 0, kPORT_PullUp);
    }
}

/* bit-banged I2C, open drain via direction (low = output 0, high = input with pull-up) */
static int SDA_, SCL_;
static void od(int i, int v) { if (v) pin_mode(i, 0, kPORT_PullUp); else { pin_mode(i, 1, kPORT_PullDisable); put(i, 0); } }
static void i2c_start(void) { od(SDA_, 1); od(SCL_, 1); delay_us(10); od(SDA_, 0); delay_us(10); od(SCL_, 0); delay_us(10); }
static void i2c_stop(void) { od(SDA_, 0); delay_us(10); od(SCL_, 1); delay_us(10); od(SDA_, 1); delay_us(10); }
static int i2c_byte(uint8_t b) /* returns 1 on ACK */
{
    for (int i = 7; i >= 0; i--) { od(SDA_, (b >> i) & 1); delay_us(10); od(SCL_, 1); delay_us(10); od(SCL_, 0); }
    od(SDA_, 1); delay_us(10); od(SCL_, 1); delay_us(5); int ack = !get(SDA_); delay_us(5); od(SCL_, 0); delay_us(10);
    return ack;
}
static void i2c_scan(int sda, int scl, const char *name)
{
    SDA_ = sda; SCL_ = scl;
    od(SDA_, 1); od(SCL_, 1); delay_us(100);
    PRINTF("--- I2C scan %s (SDA=%s SCL=%s, idle SDA=%d SCL=%d):", name, P[sda].name, P[scl].name, get(sda), get(scl));
    int n = 0;
    for (int a = 0x03; a < 0x78; a++) {
        i2c_start(); int ack = i2c_byte((uint8_t)(a << 1)); i2c_stop();
        if (ack) { PRINTF(" 0x%02X", a); n++; }
    }
    PRINTF(n ? "\r\n" : " none\r\n");
}

static void probe(void)
{
    scan_pins();
    i2c_scan(D14, D15, "Arduino D14/D15");
    i2c_scan(MB_SDA, MB_SCL, "mikroBUS");
    i2c_scan(MB_RX, MB_TX, "P1_16/P1_17 (on-board sensor, scanner self-test)");
    PRINTF("--- Arduino header SPI (D11/D12/D13, BUSY D3)\r\n");
    MOSI = D11; MISO = D12; SCK = D13; BUSY = D3;
    probe_bus(CS_CAND, sizeof(CS_CAND) / sizeof(CS_CAND[0]));
    PRINTF("--- mikroBUS SPI (P3_20/22/21, CS P3_23, BUSY on PWM P3_19, RST P1_3 left alone)\r\n");
    MOSI = MB_MOSI; MISO = MB_MISO; SCK = MB_SCK; BUSY = MB_PWM;
    probe_bus(MB_CAND, 1);
    /* mikroBUS without BUSY: fixed 10 ms waits, every SPI mode */
    /* (no reset pulse: driving P1_3 low raised an NMI on this board) */
    BUSY = -1;
    for (int m = 0; m < 4; m++) {
        CPOL = m >> 1; CPHA = m & 1;
        PRINTF("--- mikroBUS SPI mode %d, no BUSY\r\n", m);
        pin_mode(SCK, 1, kPORT_PullDisable); put(SCK, CPOL);
        probe_bus(MB_CAND, 1);
        uint8_t tx[4] = {0xC0, 0, 0, 0}, rx[4];
        txn(tx, rx, 3); PRINTF("  GetStatus(C0) -> "); hex(rx, 3); PRINTF("\r\n");
    }
    CPOL = CPHA = 0; pin_mode(SCK, 1, kPORT_PullDisable); put(SCK, 0);
    PRINTF("A2 (Semtech DEVICE_SEL: 1=SX1261 0=SX1262) = %d\r\n", (pin_mode(A2, 0, kPORT_PullDisable), get(A2)));
}

int main(void)
{
    BOARD_InitHardware();
    CLOCK_EnableClock(kCLOCK_Port0); CLOCK_EnableClock(kCLOCK_Port1); CLOCK_EnableClock(kCLOCK_Port3); CLOCK_EnableClock(kCLOCK_Port4);
    CLOCK_EnableClock(kCLOCK_Gpio0); CLOCK_EnableClock(kCLOCK_Gpio1); CLOCK_EnableClock(kCLOCK_Gpio3); CLOCK_EnableClock(kCLOCK_Gpio4);
    for (int n = 0;; n++) {
        PRINTF("\r\n=== lora_probe run %d (core %u Hz) ===\r\n", n, (unsigned)SystemCoreClock);
        probe();
        PRINTF("=== end ===\r\n");
        delay_us(5000000);
    }
}
