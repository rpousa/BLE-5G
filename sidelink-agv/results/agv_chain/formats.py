"""The 'nFAPI' tab, continued: the packet on every hop between the gNB's VNF and the nrUEs, and of the sidelink, as the
code builds it: open-nFAPI (nfapi_nr_interface.h, fapi/src/nr_fapi_p7.c), nrlink_proto.h and nrlink_gnb.c (OAI patch),
nrlink.py and the bridges, the board firmware (nrlink.c), nrlink_sl.c and agv_chain.py. Sizes in bytes; 'n' = variable."""
import json

# A field: (name, size in bytes or None for variable, meaning, group). Groups colour the bar: hdr (framing / header),
# id (addressing, slot), len (lengths, counts), body (the payload), chk (checks).
HOPS = [
    dict(id="p7", grp="Downlink", n="01", t="VNF → PNF", w="nFAPI P7 request", tr="UDP · big-endian · one or more per slot",
         src="open-nFAPI nfapi_nr_interface.h, fapi/src/nr_fapi_p7.c",
         d="The VNF's MAC sends each slot's schedule: DL_TTI.request (0x80: PDCCH, PDSCH, SSB PDUs), UL_TTI.request (0x81), UL_DCI.request (0x83) and TX_DATA.request (0x84: the MAC PDUs).",
         blocks=[("P7 header, every message", [("phy_id", 2, "PHY instance", "id"), ("message_id", 2, "0x80 DL_TTI · 0x81 UL_TTI · 0x83 UL_DCI · 0x84 TX_DATA · 0x82 SLOT.indication (PNF → VNF)", "hdr"),
                   ("message_length", 4, "bytes of the body", "len"), ("m_segment_sequence", 2, "M bit, segment number, sequence number (large messages are segmented)", "hdr"),
                   ("checksum", 4, "CRC-32 of the body (0 when not used)", "chk"), ("transmit_timestamp", 4, "sender's time stamp", "hdr")]),
                 ("TX_DATA.request body", [("SFN", 2, "system frame number 0–1023", "id"), ("Slot", 2, "slot 0–19", "id"), ("Number of PDUs", 2, "", "len"),
                   ("PDU length", 4, "per PDU", "len"), ("PDU index", 2, "matches the PDSCH PDU in DL_TTI.request", "id"), ("num TLVs", 4, "", "len"),
                   ("TLV tag", 2, "0: value inline, 1: by reference", "hdr"), ("TLV length", 4, "", "len"), ("MAC PDU", None, "the transport block", "body")]),
                 ("DL_TTI.request body", [("SFN", 2, "", "id"), ("Slot", 2, "", "id"), ("nPDUs", 1, "", "len"), ("nGroup", 1, "UE groups", "len"),
                   ("PDU type", 2, "0 PDCCH · 1 PDSCH · 3 SSB", "hdr"), ("PDU size", 2, "", "len"), ("PDU configuration", None, "per type (SCF 222): BWP, CORESET and DCIs; PDSCH allocation, MCS, RNTI; SSB index, PCI", "body")])]),
    dict(id="nl", grp="Downlink", n="02", t="PNF → gnb_bridge", w="nrlink DL_SLOT", tr="UDP · little-endian · one per slot, lockstep",
         src="nrlink_proto.h, nrlink_gnb.c (OAI patch)",
         d="The PNF's nrlink hook turns the slot's P7 requests into one slot message of items, and waits for the bridge's UL_RESULT before the next slot.",
         blocks=[("Slot message header", [("magic", 1, "0x4E 'N'", "hdr"), ("type", 1, "1 DL_SLOT · 2 UL_SLOT · 3 UL_RESULT · 4 HELLO", "hdr"), ("sfn", 2, "", "id"), ("slot", 1, "", "id"),
                   ("flags", 1, "bit 0 UL_POLL: UL_TTI has PDUs, poll the UEs", "hdr"), ("rnti", 2, "UL_SLOT: the UE's C-RNTI (0 before random access)", "id"), ("n_items", 2, "", "len")]),
                 ("Each item", [("type", 1, "0x01 SSB · 0x02 DCI · 0x03 TB · 0x04 ULGRANT", "hdr"), ("len", 2, "body bytes", "len"), ("body", None, "below", "body")]),
                 ("SSB 0x01 (10 B)", [("mib", 3, "as the UE PHY reports it", "body"), ("xtra_byte", 1, "", "body"), ("ssb_index", 1, "", "id"), ("lmax", 1, "", "body"), ("cell_id", 2, "PCI", "id"), ("ssb_start_subcarrier", 2, "", "body")]),
                 ("DCI 0x02 (5 B + payload)", [("rnti", 2, "", "id"), ("cce_index", 1, "", "body"), ("aggregation_level", 1, "", "body"), ("nbits", 1, "", "len"), ("payload", None, "⌈nbits / 8⌉ B, P7 byte order", "body")]),
                 ("TB 0x03 (4 B + data)", [("rnti", 2, "", "id"), ("tb_len", 2, "", "len"), ("data", None, "the MAC PDU from TX_DATA", "body")]),
                 ("ULGRANT 0x04 (4 B)", [("rnti", 2, "a PUSCH scheduled in this slot", "id"), ("tb_len", 2, "for the gNB board's LED", "len")])]),
    dict(id="slip", grp="Downlink", n="03", t="gnb_bridge → gNB board", w="SLIP frame, TX", tr="USB serial (MCU-Link VCOM) · 1 Mbaud",
         src="nrlink.py Board._send, firmware nrlink.c",
         d="The bridge cuts the slot message into radio packets of at most 255 B (7 B air header + 248 B) and sends each to the board in a SLIP frame; the board answers TXDONE.",
         blocks=[("SLIP frame", [("END", 1, "0xC0", "hdr"), ("msg type", 1, "0x01 TX · 0x09 SLQ (stage a sidelink packet) · 0x02 LED · 0x03 CFG · 0x08 SLCFG", "hdr"),
                   ("radio payload", None, "≤ 255 B; 0xC0 → DB DC, 0xDB → DB DD", "body"), ("END", 1, "0xC0", "hdr")]),
                 ("Radio payload: air header (7 B) + chunk", [("kind", 1, "0x01 DL · 0x02 POLL · 0x03 UL · 0x08 SLWIN · 0x0A beacon · 0x0B sidelink items", "hdr"),
                   ("ue_id / link", 1, "0 for DL (broadcast); the polled UE; the sending AGV", "id"), ("sfn / seq", 2, "", "id"), ("slot", 1, "", "id"),
                   ("frag", 1, "this fragment", "len"), ("nfrag", 1, "fragments of the message", "len"), ("chunk", None, "≤ 248 B of the slot message", "body")])]),
    dict(id="air", grp="Downlink", n="04", t="gNB board → UE boards", w="GenFSK radio packet", tr="2402 MHz · 1 Mbit/s GFSK · no ARQ",
         src="firmware nrlink.c (GENFSK packet, CRC and whitening configuration)",
         d="Every board hears it; each UE board passes it up with its RSSI. 10 B of radio overhead per packet: a full 255 B packet is 2.1 ms on the air.",
         blocks=[("Radio packet", [("preamble", 1, "the radio's minimum", "hdr"), ("sync address", 4, "0x4E525F35 'NR_5' (3 + 1 B on air)", "hdr"),
                   ("H0", 1, "8 bits, unused (0)", "hdr"), ("length", 1, "payload bytes", "len"), ("payload", None, "≤ 255 B: air header + chunk", "body"),
                   ("CRC", 3, "24 bit, polynomial 0x65B, seed 0x555555; whitened from H0 through the CRC", "chk")])]),
    dict(id="rx", grp="Downlink", n="05", t="UE board → controller", w="SLIP frame, RX", tr="USB serial · 1 Mbaud (AGV C: via its Pico)",
         src="firmware nrlink.c, nrlink.py Board._dispatch",
         d="The controller (as each UE board's bridge) reassembles the fragments by (kind, ue_id, sfn, slot) and hands the whole slot message to the nrUE.",
         blocks=[("SLIP frame", [("END", 1, "0xC0", "hdr"), ("msg type", 1, "0x82 RX · 0x81 TXDONE · 0x8A SLDONE", "hdr"), ("rssi", 1, "int8, dBm", "body"),
                   ("timestamp", 4, "board receive time", "id"), ("radio payload", None, "air header + chunk", "body"), ("END", 1, "0xC0", "hdr")])]),
    dict(id="ue", grp="Downlink", n="06", t="controller → nrUE", w="nrlink DL_SLOT", tr="UDP · little-endian",
         src="nrlink_ue.c (OAI patch), agv_chain.py",
         d="The same slot message the PNF sent (hop 02). nrlink_ue.c replaces the nrUE's PHY: SSB → MIB, DCI → DCI indications, TB → DLSCH with CRC ok.",
         blocks=[("Slot message", [("header", 10, "magic, type 1, sfn, slot, flags, rnti, n_items", "hdr"), ("items", None, "SSB, DCI, TB as in hop 02", "body")])]),
    dict(id="poll", grp="Uplink", n="07", t="gNB board ⇄ UE board", w="POLL, then UL", tr="2402 MHz · in each UL slot, per attached UE",
         src="gnb_bridge.py poll, ue_bridge / agv_chain.py",
         d="In a slot with UL PDUs the gNB board polls each attached UE's board; the UE's answer is its UL_SLOT message in air packets of kind 0x03. No answer in time is DTX.",
         blocks=[("POLL: air header only (7 B)", [("kind", 1, "0x02", "hdr"), ("ue_id", 1, "the polled UE", "id"), ("sfn", 2, "", "id"), ("slot", 1, "", "id"), ("frag", 1, "0", "len"), ("nfrag", 1, "1", "len")]),
                 ("UL: air header + UL_SLOT chunk", [("air header", 7, "kind 0x03, ue_id, sfn, slot, frag, nfrag", "hdr"), ("UL_SLOT", None, "header (type 2, rnti = C-RNTI) + items, hop 08", "body")])]),
    dict(id="uls", grp="Uplink", n="08", t="nrUE → controller", w="nrlink UL_SLOT", tr="UDP · little-endian",
         src="nrlink_proto.h, nrlink.py (mode 1 items)",
         d="What the nrUE's MAC transmits in the slot, as items. With mode 1 the controller adds the AGV's SL-BSR; gnb_bridge takes those two out before the PNF.",
         blocks=[("PUSCH 0x11 (5 B + data)", [("rnti", 2, "", "id"), ("harq_pid", 1, "HARQ process", "id"), ("tb_len", 2, "", "len"), ("data", None, "the UL MAC PDU", "body")]),
                 ("UCI 0x12 (19 B)", [("rnti", 2, "", "id"), ("format", 1, "PUCCH format", "hdr"), ("n_harq", 1, "", "len"), ("ack_payload", 4, "HARQ-ACK bits", "body"),
                   ("n_sr", 1, "", "len"), ("sr_payload", 1, "scheduling request", "body"), ("n_bit", 1, "format 2–4: UCI bits", "len"), ("payload", 8, "harq | sr | csi", "body")]),
                 ("PRACH 0x13 (3 B)", [("preamble_index", 1, "", "body"), ("num_ra", 1, "frequency occasion", "id"), ("start_symbol", 1, "", "id")]),
                 ("SL-BSR 0x14 (2 B per destination)", [("Destination Index | LCG", 1, "5 bits | 3 bits", "id"), ("Buffer Size index", 1, "8 bits (TS 38.321 6.1.3.33)", "body")]),
                 ("SL UE information 0x15 (1 B)", [("flags", 1, "bit 0: relays for a UE out of coverage (the window keeps a pool)", "hdr")])]),
    dict(id="ulr", grp="Uplink", n="09", t="gnb_bridge → PNF", w="nrlink UL_RESULT", tr="UDP · little-endian · also the slot's ack",
         src="gnb_bridge.py, nrlink_gnb.c indicate()",
         d="All UEs' UL items for the slot (PUSCH, UCI, PRACH), sent when the polls are done: it releases the PNF to the next slot.",
         blocks=[("Slot message", [("magic", 1, "0x4E", "hdr"), ("type", 1, "3 UL_RESULT", "hdr"), ("sfn", 2, "", "id"), ("slot", 1, "", "id"), ("flags", 1, "0", "hdr"),
                   ("rnti", 2, "0", "id"), ("n_items", 2, "", "len"), ("items", None, "PUSCH 0x11, UCI 0x12, PRACH 0x13 of every polled UE", "body")])]),
    dict(id="ind", grp="Uplink", n="10", t="PNF → VNF", w="nFAPI P7 indications", tr="UDP · big-endian",
         src="nrlink_gnb.c indicate(), fapi/src/nr_fapi_p7.c",
         d="The PNF matches the items to UL_TTI.request and reports what a PHY would: a PUSCH it scheduled but did not get is a CRC error (DTX); a PUCCH with nothing is DTX.",
         blocks=[("CRC.indication (0x86) body", [("SFN", 2, "", "id"), ("Slot", 2, "", "id"), ("NumCRCs", 2, "", "len"), ("Handle", 4, "the UL_TTI PUSCH PDU's", "id"),
                   ("RNTI", 2, "", "id"), ("HarqID", 1, "", "id"), ("TbCrcStatus", 1, "0 ok · 1 error or not received", "chk"), ("NumCb", 2, "", "len"),
                   ("CbCrcStatus", None, "per code block", "chk"), ("UL_CQI", 1, "255 when received", "body"), ("TimingAdvance", 2, "31", "body"), ("RSSI", 2, "", "body")]),
                 ("RX_DATA.indication (0x85) body", [("SFN", 2, "", "id"), ("Slot", 2, "", "id"), ("Number of PDUs", 2, "", "len"), ("Handle", 4, "", "id"), ("RNTI", 2, "", "id"),
                   ("HarqID", 1, "", "id"), ("PDU length", 4, "0 when not received", "len"), ("UL_CQI", 1, "", "body"), ("TimingAdvance", 2, "", "body"), ("RSSI", 2, "", "body"), ("PDU", None, "the UL MAC PDU", "body")]),
                 ("Also", [("UCI.indication (0x87)", None, "HARQ-ACK, SR, CSI from the UCI items", "body"), ("RACH.indication (0x89)", None, "preamble index, symbol, slot, frequency index", "body")])]),
    dict(id="slwin", grp="Sidelink", n="11", t="gNB board → all boards", w="Sidelink window (grants)", tr="2402 MHz · after slot 9 of each TDD period",
         src="gnb_bridge.py, nrlink.py SL_GRANT, firmware nrlink.c",
         d="The gNB's mode-1 scheduling: each reporting AGV gets a slice sized to its SL-BSR, then a pool for an AGV out of coverage. The boards read it themselves and send their staged packets in their grant.",
         blocks=[("Radio payload", [("air header", 7, "kind 0x08, link 0, sfn, slot, 0, 1", "hdr"), ("width", 2, "window, ms", "len"), ("n", 1, "grants", "len"),
                   ("id", 1, "the UE's grant id; 0xFF the pool (mode 2)", "id"), ("offset", 2, "100 µs units: DCI 3_0's time gap", "id"), ("length", 2, "100 µs units: time resource", "len")])]),
    dict(id="slm", grp="Sidelink", n="12", t="sidelink nrUE ⇄ controller", w="SLM RUN / DONE", tr="UDP · little-endian · paced in real time",
         src="nrlink_sl.c (sidelink tree), sl_bridge.py",
         d="nrlink_sl.c replaces the sidelink UE's PHY. The controller runs it slot by slot (RUN) with what the peer sent; the UE answers DONE with what its MAC transmits.",
         blocks=[("Header (9 B)", [("magic", 1, "0x53 'S'", "hdr"), ("type", 1, "1 HELLO · 2 RUN · 3 DONE", "hdr"), ("n_items", 2, "", "len"), ("abs_slot", 4, "slot to reach", "id"),
                   ("flags", 1, "DONE: bit 0 TX slot is sidelink, bit 1 synchronised", "hdr")]),
                 ("Each item (7 B + body)", [("type", 1, "1 PSBCH · 2 PSCCH + PSSCH", "hdr"), ("slot", 4, "target absolute slot", "id"), ("len", 2, "", "len"), ("body", None, "below", "body")]),
                 ("PSBCH 1 (6 B)", [("payload", 4, "", "body"), ("slss_id", 2, "", "id")]),
                 ("PSCCH + PSSCH 2 (23 B + TB)", [("sci1_bits", 1, "", "len"), ("sci1", 8, "SCI 1-A", "body"), ("sci2_bits", 1, "", "len"), ("sci2", 8, "SCI 2-A: source / destination L2 IDs, HARQ", "body"),
                   ("harq_pid", 1, "", "id"), ("tb_size", 4, "", "len"), ("data", None, "SL-SCH transport block without trailing zeros", "body")])]),
    dict(id="slx", grp="Sidelink", n="13", t="AGV board → AGV board", w="Sidelink items, in the grant", tr="2402 MHz · staged on the board (SLQ), sent in its grant",
         src="agv_chain.py AIR_SLX, window_jobs",
         d="One message per board and window with the items of both of its sidelink UEs (one per pair it belongs to); the receiving controller hands each part to the paired UE.",
         blocks=[("Radio payload", [("air header", 7, "kind 0x0B, sending AGV, seq, 0, frag, nfrag", "hdr"), ("n parts", 1, "", "len"),
                   ("link", 1, "0 A–B · 1 B–C · 2 C–A", "id"), ("side", 1, "sync reference 0 / nearby 1", "id"), ("len", 2, "", "len"),
                   ("n_items", 2, "", "len"), ("items", None, "as in hop 12", "body")])]),
]

FMT_CSS = """
.fm-grid { display: grid; grid-template-columns: minmax(220px, 300px) minmax(0, 1fr); gap: 24px; padding: 24px; align-items: start; }
@media (max-width: 900px) { .fm-grid { grid-template-columns: minmax(0, 1fr); padding: 16px; } }
.fm-main { min-width: 0; } .fm-tw { overflow-x: auto; }
.fm-hops { display: grid; gap: 6px; }
.fm-hops h4 { margin: 10px 0 2px; font: 600 12px var(--display); letter-spacing: .12em; text-transform: uppercase; color: var(--text-muted); }
.fm-hops button { display: grid; grid-template-columns: 30px 1fr; gap: 2px 8px; text-align: left; min-height: 48px; padding: 6px 10px;
                  border: 1px solid var(--border); border-radius: 4px; background: #fff; color: var(--navy); cursor: pointer; font: inherit; }
.fm-hops button:hover { background: var(--bg-alt); }
.fm-hops button[aria-pressed="true"] { border-color: var(--navy); box-shadow: inset 3px 0 0 var(--magenta); background: var(--bg-alt); }
.fm-hops .nn { grid-row: span 2; font: 600 13px var(--mono); color: var(--magenta); align-self: center; }
.fm-hops .tt { font: 600 14px var(--head); } .fm-hops .ww { font: 500 12.5px var(--display); color: var(--text-muted); }
.fm-main h3 { margin: 0; font: 600 22px/1.2 var(--head); color: var(--navy); }
.fm-main .tr { font: 500 13px var(--mono); color: var(--text-muted); margin: 4px 0 8px; }
.fm-main p { margin: 0 0 16px; font-size: 15.5px; line-height: 1.5; color: var(--navy); max-width: 80ch; }
.fm-blk { margin: 0 0 20px; }
.fm-blk h5 { margin: 0 0 6px; font: 600 14px var(--display); color: var(--navy); }
.fm-bar { display: flex; flex-wrap: wrap; gap: 2px; margin: 0 0 8px; }
.fm-bar span { display: flex; flex-direction: column; justify-content: center; min-width: 44px; height: 44px; padding: 0 6px; border-radius: 2px; color: #fff;
               font: 500 11px/1.15 var(--display); overflow: hidden; white-space: nowrap; }
.fm-bar span b { font: 600 11px var(--mono); opacity: .9; }
.g-hdr { background: var(--navy); } .g-id { background: var(--blue-deep); } .g-len { background: var(--blue); } .g-body { background: var(--blue-light); }
.fm-bar span.g-body { color: var(--navy); }
.g-chk { background: var(--magenta); }
.fm-tbl { width: 100%; border-collapse: collapse; font-size: 14px; table-layout: fixed; min-width: 520px; }
.fm-tbl th { text-align: left; font: 600 11.5px var(--display); letter-spacing: .1em; text-transform: uppercase; color: var(--text-muted); padding: 6px 8px; border-bottom: 1px solid var(--border); }
.fm-tbl td { padding: 7px 8px; border-bottom: 1px solid var(--border); color: var(--navy); vertical-align: top; }
.fm-tbl td.o, .fm-tbl td.z { font: 500 13px var(--mono); text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.fm-tbl td.f { font: 600 13px var(--mono); overflow-wrap: anywhere; }
.fm-key { display: flex; flex-wrap: wrap; gap: 8px 16px; font-size: 13px; color: var(--text-muted); margin: 0 0 16px; }
.fm-key span { display: inline-flex; align-items: center; gap: 6px; } .fm-key i { width: 14px; height: 14px; border-radius: 2px; display: inline-block; }
.fm-src { font: 500 12.5px var(--mono); color: var(--text-muted); }
.fm-wrap { padding: 0 24px 24px; }
.fm-wrap .ctl { display: flex; flex-wrap: wrap; gap: 12px 20px; align-items: center; margin: 0 0 16px; }
.fm-wrap label { font: 600 12px var(--display); letter-spacing: .12em; text-transform: uppercase; color: var(--text-muted); }
.fm-wrap input[type=range] { width: min(420px, 100%); accent-color: var(--navy); height: 44px; }
.fm-wrap output { font: 600 22px var(--head); color: var(--navy); font-variant-numeric: tabular-nums; }
.fm-row { display: grid; grid-template-columns: minmax(140px, 220px) minmax(0, 1fr) 120px; gap: 12px; align-items: center; padding: 6px 0; border-bottom: 1px solid var(--border); }
.fm-row .nm { font: 600 13.5px var(--display); color: var(--navy); } .fm-row .nm small { display: block; font: 500 12px var(--display); color: var(--text-muted); }
.fm-row .bx { display: flex; height: 22px; } .fm-row .bx span { height: 100%; min-width: 2px; border-right: 1px solid #fff; }
.fm-row .v { font: 500 13px var(--mono); text-align: right; color: var(--navy); font-variant-numeric: tabular-nums; }
@media (max-width: 600px) { .fm-row { grid-template-columns: 1fr 90px; } .fm-row .bx { grid-column: 1 / -1; grid-row: 2; } }
"""

FMT_HTML = """
  <section class="card" aria-label="Packet formats, hop by hop" id="formats" data-tab="nfapi">
    <div class="hd"><h2>Packet formats, hop by hop</h2><span class="meta"><span class="chip"><span class="dot idle"></span>From the code</span></span></div>
    <div class="fm-grid">
      <nav class="fm-hops" id="fm-hops" aria-label="Hops"></nav>
      <div class="fm-main" id="fm-main" aria-live="polite"></div>
    </div>
  </section>
  <section class="card" aria-label="One transport block, wrapped hop by hop" id="fmwrap" data-tab="nfapi">
    <div class="hd"><h2>One downlink transport block, wrapped hop by hop</h2><span class="meta">bytes per hop · air time at 1 Mbit/s</span></div>
    <div class="fm-wrap">
      <div class="ctl"><label for="fm-n">MAC PDU size</label><input type="range" id="fm-n" min="20" max="2000" step="10" value="120"><output id="fm-nv" for="fm-n">120 B</output>
        <span class="fm-key"><span><i class="g-body"></i>the MAC PDU</span><span><i class="g-hdr"></i>headers and framing added on that hop</span></span></div>
      <div id="fm-rows"></div>
      <p class="hint" style="margin:12px 0 0;max-width:110ch">One TB item and its DCI in the slot message; SLIP escapes and the DL_TTI.request that travels beside TX_DATA are left out. Air time counts the radio packets only, not the gaps between them or the polls.</p>
    </div>
  </section>
"""

FMT_JS = r"""
// ---------------------------------------------------------------- nFAPI tab: packet formats per hop, and the wrapping of one TB
(function formats() {
  const $f = id => document.getElementById(id);
  if (!$f("fm-hops")) return;
  const HOPS = __HOPS__;
  const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
  let grp = null;
  for (const h of HOPS) {
    if (h.grp !== grp) { grp = h.grp; const t = document.createElement("h4"); t.textContent = grp; $f("fm-hops").appendChild(t); }
    const b = document.createElement("button"); b.type = "button"; b.dataset.id = h.id; b.setAttribute("aria-pressed", "false");
    b.innerHTML = `<span class="nn">${h.n}</span><span class="tt">${esc(h.t)}</span><span class="ww">${esc(h.w)}</span>`;
    b.onclick = () => show(h.id); $f("fm-hops").appendChild(b);
  }
  const KEY = '<div class="fm-key"><span><i class="g-hdr"></i>header, type</span><span><i class="g-id"></i>address, slot, id</span><span><i class="g-len"></i>length, count</span><span><i class="g-body"></i>payload</span><span><i class="g-chk"></i>check, status</span></div>';
  function show(id) {
    const h = HOPS.find(x => x.id === id);
    for (const b of $f("fm-hops").querySelectorAll("button")) b.setAttribute("aria-pressed", b.dataset.id === id ? "true" : "false");
    let o = `<h3>${h.n} · ${esc(h.t)}: ${esc(h.w)}</h3><div class="tr">${esc(h.tr)}</div><p>${esc(h.d)}</p>${KEY}`;
    for (const [title, fields] of h.blocks) {
      const fixed = fields.every(f => f[1] !== null), tot = fields.reduce((a, f) => a + (f[1] || 0), 0);
      o += `<div class="fm-blk"><h5>${esc(title)}${fixed && fields.length > 1 && !title.includes("(") ? ` · ${tot} B` : ""}</h5><div class="fm-bar" role="img" aria-label="${esc(title)} layout">`;
      for (const [nm, sz, , g] of fields) o += `<span class="g-${g}" style="flex:${sz === null ? 6 : Math.max(1, Math.min(sz, 10))} 1 0" title="${esc(nm)}">${esc(nm)}<b>${sz === null ? "n" : sz} B</b></span>`;
      o += `</div><div class="fm-tw"><table class="fm-tbl"><colgroup><col style="width:72px"><col style="width:64px"><col style="width:200px"><col></colgroup><thead><tr><th style="text-align:right">Offset</th><th style="text-align:right">Bytes</th><th>Field</th><th>Meaning</th></tr></thead><tbody>`;
      let off = 0, var_ = false;
      for (const [nm, sz, mean] of fields) {
        o += `<tr><td class="o">${var_ ? "–" : off}</td><td class="z">${sz === null ? "n" : sz}</td><td class="f">${esc(nm)}</td><td>${esc(mean)}</td></tr>`;
        if (sz === null) var_ = true; else off += sz;
      }
      o += "</tbody></table></div></div>";
    }
    $f("fm-main").innerHTML = o + `<div class="fm-src">Source: ${esc(h.src)}</div>`;
  }
  show("p7");
  // ---- one TB through the hops (downlink)
  function rows(n) {
    const dci = 3 + 5 + 5;                                   // DCI item: header, fields, a 1_1 payload of ~37 bits
    const p7 = 18 + 6 + 4 + 2 + 4 + 2 + 4;                   // P7 header, TX_DATA body and one PDU with one TLV
    const nl = 10 + dci + 3 + 4;                             // slot message header, DCI item, TB item header + fields
    const msg = n + nl, k = Math.ceil(msg / 248), air = msg + 7 * k;
    return [["MAC PDU", "what the MAC scheduled", n, 0, `${n} B`],
            ["01 nFAPI P7", "TX_DATA.request", n, p7, `${n + p7} B`],
            ["02 nrlink slot message", "DL_SLOT, DCI + TB items", n, nl, `${msg} B`],
            ["03 radio payloads", `${k} packet${k > 1 ? "s" : ""}, 7 B air header each`, n, nl + 7 * k, `${air} B`],
            ["03 SLIP to the board", `${k} frame${k > 1 ? "s" : ""}, END + type + END`, n, nl + 10 * k, `${air + 3 * k} B`],
            ["04 on the air", "10 B radio overhead a packet", n, nl + 17 * k, `${((air + 10 * k) * 8 / 1000).toFixed(2)} ms`]];
  }
  function draw() {
    const n = +$f("fm-n").value; $f("fm-nv").textContent = `${n} B`;
    const R = rows(n), max = Math.max(...R.map(r => r[2] + r[3]));
    $f("fm-rows").innerHTML = R.map(([nm, sub, body, hdr, v]) => `<div class="fm-row"><div class="nm">${nm}<small>${sub}</small></div>` +
      `<div class="bx"><span class="g-body" style="width:${100 * body / max}%"></span>${hdr ? `<span class="g-hdr" style="width:${100 * hdr / max}%"></span>` : ""}</div><div class="v">${v}</div></div>`).join("");
  }
  $f("fm-n").addEventListener("input", draw); draw();
})();
"""

FMT_JS = FMT_JS.replace("__HOPS__", json.dumps(HOPS, ensure_ascii=False))
