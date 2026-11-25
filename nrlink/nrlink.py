"""Host side of the nrlink board protocol (SLIP framed over the MCU-Link VCOM). See nrlink.c on the board."""
import glob
import json
import socket
import os
import bisect
import struct
import threading
import time
import queue

import serial

SLIP_END, SLIP_ESC, SLIP_ESC_END, SLIP_ESC_ESC = 0xC0, 0xDB, 0xDC, 0xDD
MSG_TX, MSG_LED, MSG_CFG, MSG_PING, MSG_STATS = 0x01, 0x02, 0x03, 0x04, 0x05
MSG_REPEAT, MSG_REPEATOK = 0x07, 0x87       # nrlink v5
MSG_SLCFG, MSG_SLQ, MSG_SLFLUSH = 0x08, 0x09, 0x0A    # nrlink v7: sidelink mode 1 (the gNB's grants gate the board)
MSG_SLCFGOK, MSG_SLDONE = 0x88, 0x8A
SL_OFF, SL_MODE1, SL_MODE2 = 0, 1, 2
SL_POOL_ID = 0xFF
MSG_TXDONE, MSG_RX, MSG_CFGOK, MSG_PONG, MSG_STATSR = 0x81, 0x82, 0x83, 0x84, 0x85
OFF, RED, GREEN, BLUE = 0, 1, 2, 3


PICO_PORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pico_ports.json")


def pico_of(serial_no):
    """Pico USB bridge wired to this board's LPUART0 (nrlink v6), from pico_ports.json {board serial: Pico id}."""
    try:
        pid = json.load(open(PICO_PORTS)).get(serial_no)
    except (OSError, ValueError):
        return None
    if not pid:
        return None
    hits = glob.glob(f"/dev/serial/by-id/*Pico_{pid.upper()}-if00")
    return os.path.realpath(hits[0]) if hits else None


def port_of(serial_no, vcom=False):
    """The board's host serial port: its Pico bridge when pico_ports.json names one that is plugged in, else the
    MCU-Link VCOM (vcom=True always gives the VCOM, e.g. for ISP)."""
    if not vcom:
        p = pico_of(serial_no)
        if p:
            return p
    hits = glob.glob(f"/dev/serial/by-id/*{serial_no}-if02")
    if not hits:
        raise FileNotFoundError(f"board {serial_no} not connected")
    return os.path.realpath(hits[0])


class Board:
    def __init__(self, serial_no, baud=1_000_000):
        self.serial_no = serial_no
        self.ser = serial.Serial(port_of(serial_no), baud, timeout=0.05)
        self.rx = queue.Queue()        # (rssi, ts, payload)
        self.on_sldone = None          # v7: called with (sent, left, dropped, mode, granted_ms, used_ms) after each grant
        self.events = queue.Queue()    # (type, body) for non-RX messages
        self._stop = False
        self._t = threading.Thread(target=self._reader, daemon=True)
        self._t.start()

    def close(self):
        self._stop = True
        self._t.join(timeout=1)
        self.ser.close()

    def _send(self, msg_type, body=b""):
        out = bytearray([SLIP_END])
        for b in bytes([msg_type]) + body:
            if b == SLIP_END:
                out += bytes([SLIP_ESC, SLIP_ESC_END])
            elif b == SLIP_ESC:
                out += bytes([SLIP_ESC, SLIP_ESC_ESC])
            else:
                out.append(b)
        out.append(SLIP_END)
        self.ser.write(out)

    def _reader(self):
        frame, in_frame, esc = bytearray(), False, False
        while not self._stop:
            data = self.ser.read(self.ser.in_waiting or 1)
            for b in data:
                if b == SLIP_END:
                    if in_frame and frame:
                        self._dispatch(bytes(frame))
                    frame, in_frame, esc = bytearray(), True, False
                elif not in_frame:
                    continue  # boot banner / text output
                elif esc:
                    frame.append(SLIP_END if b == SLIP_ESC_END else SLIP_ESC if b == SLIP_ESC_ESC else b)
                    esc = False
                elif b == SLIP_ESC:
                    esc = True
                else:
                    frame.append(b)

    def _dispatch(self, f):
        if f[0] == MSG_RX and len(f) >= 6:
            rssi = struct.unpack("b", f[1:2])[0]
            ts = struct.unpack("<I", f[2:6])[0]
            self.rx.put((rssi, ts, f[6:]))
        elif f[0] == MSG_SLDONE and len(f) >= 9:
            if self.on_sldone:
                sent, left, dropped, mode, g, u = struct.unpack_from("<BBBBHH", f, 1)
                self.on_sldone(sent, left, dropped, mode, g / 10, u / 10)
        else:
            self.events.put((f[0], f[1:]))

    def _wait(self, msg_type, timeout=1.0):
        while True:
            t, body = self.events.get(timeout=timeout)
            if t == msg_type:
                return body

    def ping(self, timeout=1.0):
        self._send(MSG_PING)
        return self._wait(MSG_PONG, timeout).decode()

    def tx(self, payload, wait=True, timeout=0.5):
        assert len(payload) <= 255
        self._send(MSG_TX, bytes(payload))
        if wait:
            return self._wait(MSG_TXDONE, timeout)[0]

    def led_solid(self, color, ul=False, dur_ms=0):
        self._send(MSG_LED, bytes([0, color, 1 if ul else 0]) + struct.pack("<H", dur_ms))

    def led_blink(self, color, count):
        self._send(MSG_LED, bytes([1, color, count, 0, 0]))

    def configure(self, channel, power):
        self._send(MSG_CFG, bytes([channel, power]))
        self._wait(MSG_CFGOK)

    def stats(self):
        self._send(MSG_STATS)
        b = self._wait(MSG_STATSR)
        return struct.unpack("<%dI" % (len(b) // 4), b)

    # ---- nrlink v7: sidelink mode 1
    def sl_config(self, sl_id, mode, gap_us=300):
        """Grant id this board answers to (its UE id), and the mode: SL_MODE1 = the gNB's grant for sl_id, SL_MODE2 =
        the pool for UEs out of coverage (grant id 0xFF), SL_OFF = v6 behaviour. Returns (id, mode, queue size)."""
        self._send(MSG_SLCFG, bytes([sl_id, mode, min(255, gap_us // 50)]))
        return tuple(self._wait(MSG_SLCFGOK)[:3])

    def sl_stage(self, payload):
        """Stage one sidelink packet on the board: it goes out in this board's next grant (no reply)."""
        assert len(payload) <= 255
        self._send(MSG_SLQ, bytes(payload))

    def sl_flush(self):
        self._send(MSG_SLFLUSH)

    def repeat(self, rules, to_host=False, gap_us=0):
        """nrlink v5: repeat packets whose (kind, link) match a rule (kind, from_link, to_link), with the link byte
        set to to_link; rules=[] turns the repeater off. gap_us: before and between repeated packets (200 us steps,
        up to 3000; 0 = 800). Returns the number of rules set."""
        flags = (1 if to_host else 0) | (min(15, (gap_us + 100) // 200) << 4)
        body = bytes([flags, len(rules)]) + b"".join(bytes(r) for r in rules)
        self._send(MSG_REPEAT, body)
        return self._wait(MSG_REPEATOK)[0]


# ---- air framing shared by the bridges ----------------------------------------------------------
# Every radio packet: kind, ue_id, sfn (le16), slot, frag, nfrag, then a chunk of a slot message.
AIR_DL, AIR_POLL, AIR_UL = 0x01, 0x02, 0x03
AIR_SLWIN, AIR_CH, AIR_BEACON = 0x08, 0x09, 0x0A   # AGV relay chain: sidelink window (gNB), chain data, beacon
# AIR_SLWIN body: <width ms:u16>, and with mode 1 <n>{<id><offset:u16><length:u16>}*n, 100 us units (SL_GRANT): of DCI
# format 3_0 (TS 38.212 7.3.1.4.1) the board gets the addressee, time gap and time resource; it sends unacknowledged (no PSFCH)
SL_GRANT = struct.Struct("<BHH")
# Mode 1 items in a UE's UL_SLOT, taken out by gnb_bridge before the PNF:
IT_SLBSR = 0x14     # SL-BSR MAC CE (TS 38.321 6.1.3.33): per destination <Destination Index:5|LCG ID:3><Buffer Size index:8>
IT_SLUEI = 0x15     # stand-in for SidelinkUEInformationNR: <flags>, bit 0 = it relays for a UE out of coverage (keep a pool)
BS_LEVELS = [0, 10]  # 8-bit Buffer Size levels (B), index = the smallest level >= the buffer: a geometric approximation
while len(BS_LEVELS) < 255:   # of TS 38.321 Table 6.1.3.1-2 (+8 % a step), not its values
    BS_LEVELS.append(max(BS_LEVELS[-1] + 1, int(BS_LEVELS[-1] * 1.08)))


def sl_bsr_ce(entries):
    """[(destination index, LCG, bytes)] -> SL-BSR MAC CE."""
    return b"".join(bytes([d << 3 | g, min(254, bisect.bisect_left(BS_LEVELS, n))]) for d, g, n in entries)


def sl_bsr_parse(ce):
    """SL-BSR MAC CE -> [(destination index, LCG, bytes, the level's upper bound)]."""
    return [(ce[i] >> 3, ce[i] & 7, BS_LEVELS[ce[i + 1]]) for i in range(0, len(ce) - 1, 2)]
AIR_HDR = struct.Struct("<BBHBBB")
AIR_CHUNK = 255 - AIR_HDR.size

# slot message (see nfapi/oai_integration/nrlink_proto.h)
MSG_HDR = struct.Struct("<BBHBBHH")  # magic, type, sfn, slot, flags, rnti, n_items
ITEM_HDR = struct.Struct("<BH")
NRLINK_MAGIC = 0x4E
NRLINK_DL_SLOT, NRLINK_UL_SLOT, NRLINK_UL_RESULT, NRLINK_HELLO = 1, 2, 3, 4
IT_SSB, IT_DCI, IT_TB, IT_ULGRANT, IT_PUSCH, IT_UCI, IT_PRACH = 0x01, 0x02, 0x03, 0x04, 0x11, 0x12, 0x13


def fragments(kind, ue_id, sfn, slot, data):
    chunks = [data[i:i + AIR_CHUNK] for i in range(0, len(data), AIR_CHUNK)] or [b""]
    return [AIR_HDR.pack(kind, ue_id, sfn, slot, i, len(chunks)) + c for i, c in enumerate(chunks)]


class Reassembler:
    """Collects the fragments of one (kind, ue_id, sfn, slot) message."""

    def __init__(self):
        self.parts = {}

    def add(self, pkt):
        if len(pkt) < AIR_HDR.size:
            return None
        kind, ue_id, sfn, slot, frag, nfrag = AIR_HDR.unpack_from(pkt)
        key = (kind, ue_id, sfn, slot)
        if nfrag == 1:
            return key, pkt[AIR_HDR.size:]
        if frag >= nfrag:
            return None
        n, got = self.parts.get(key, (nfrag, {}))
        if n != nfrag or frag in got:  # leftover of an older message with the same key (SFN wrap): start over
            got = {}
        got[frag] = pkt[AIR_HDR.size:]
        self.parts[key] = (nfrag, got)
        if len(self.parts) > 32:  # forget incomplete messages
            for k in list(self.parts)[:-16]:
                del self.parts[k]
        if len(got) == nfrag:
            del self.parts[key]
            return key, b"".join(got[i] for i in range(nfrag))
        return None


def items(msg):
    """Yields (type, body) of a slot message."""
    if len(msg) < MSG_HDR.size:
        return
    n = MSG_HDR.unpack_from(msg)[6]
    off = MSG_HDR.size
    for _ in range(n):
        if off + ITEM_HDR.size > len(msg):
            return
        t, ln = ITEM_HDR.unpack_from(msg, off)
        off += ITEM_HDR.size
        yield t, msg[off:off + ln]
        off += ln


# ---- telemetry for the dashboard server (fire and forget, JSON over UDP; localhost unless
# NRLINK_TELEMETRY=host:port points it at a dashboard on another PC)
_tele_env = os.environ.get("NRLINK_TELEMETRY", "").strip()
TELEMETRY_ADDR = ((_tele_env.rsplit(":", 1)[0], int(_tele_env.rsplit(":", 1)[1])) if ":" in _tele_env
                  else ("127.0.0.1", 8091))
_tele_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def telemetry(**kw):
    kw.setdefault("t", time.time())
    try:
        _tele_sock.sendto(json.dumps(kw, separators=(",", ":")).encode(), TELEMETRY_ADDR)
    except OSError:
        pass
