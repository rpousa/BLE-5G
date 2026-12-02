"""The 'Sidelink' tab, continued: the layer-3 UE-to-network relay procedure as the live demo runs it (agv_chain.py
--relay l3 --disc-model B --coverage rrc, OAI nrUEs, the boards, free5GC with the Remote UE Report patch).
  1. State diagram: the remote AGV's PC5 side, its own NR link (RRC), and the relay AGV.
  2. Message flow: every message of one relay episode, from the remote's sidelink UE down to the 5G core and the edge.
Values are the code's (agv_chain.py SL_RELAY_CFG, timers, vnf.conf); measured numbers are from run cover_g5 (1 Dec)."""
import json

# ---------------------------------------------------------------- 1. states
# id: (machine, x, y, title, subtitle, LED colour var or None, details [(label, text)])
STATES = {
    # remote AGV, PC5 side (agv_chain.py, CoverL3)
    "own": ("rem", 20, 56, "Own NR link", "green · Uu ≥ −100 dBm", "--ok", [
        ("What", "AGV sends its positions and LiDAR up its own PDU session (DNN internet) through its nrUE."),
        ("Leaves", "Uu RSRP below −100 dBm (threshHighRemote, SIB12-style SL-RemoteUE-Config): it needs a relay."),
        ("Code", "agv_chain.py CoverGw.tick, signal_ok (Q_SWITCH −100 dBm)")]),
    "disc": ("rem", 270, 56, "Relay discovery", "Model B · solicits", "--error", [
        ("What", "Solicitation (0x56) to the discovery Layer-2 ID ff:a6:c1 every beacon period; eligible relays respond (0x52)."),
        ("Selection", "Strongest response above sl-RSRP-Thresh −90 dBm SD-RSRP; another relay must be 2 dB stronger (sl-HystMin). SD-RSRP: path-loss model plus the boards' measured beacon RSSI deviation, filtered (k = 4)."),
        ("Spec", "TS 24.554 (discovery messages, MIC under DUIK), TS 38.304 8.2 (relay selection)")]),
    "link": ("rem", 520, 56, "PC5 link set-up", "PC5-S · security · RRC", "--error", [
        ("What", "Direct Link Establishment Request → Security Mode Command / Complete (128-NIA2, 128-NEA2) → Accept (DHCPv4, accepted QoS flows) → RRCReconfigurationSidelink (an SL-DRB per flow) → DHCPv4 lease."),
        ("Measured", "Request to lease: 747 ms median, 1.02 s p90 (64 links, run cover_g5)."),
        ("Leaves", "Lease: data flows (via the relay). No answer for 5 s or a reject: back to discovery, that relay barred for a while."),
        ("Spec", "TS 24.587 (PC5-S), TS 33.503 / 33.536 (keys), TS 38.331 (PC5-RRC)")]),
    "via": ("rem", 520, 206, "Via the relay", "red · keep-alive 1 s", "--error", [
        ("What", "IP from the leased address (10.40.x.2), ESP AES-GCM-128 over the SL-DRBs, sent in the pool (mode 2: the AGV is out of coverage). The relay NATs it into its relay PDU session."),
        ("Keep-alive", "Direct Link Keepalive Request / Response every 1 s; 3 unanswered: local release, back to discovery."),
        ("Leaves", "Own gNB signal within 3 dB of the relay's SD-RSRP (the weaker of measured and distance-based) for 0.5 s, at once when 3 dB ahead, or above −100 dBm for 2 s: start re-establishing.")]),
    "reest": ("rem", 270, 206, "Re-establishing", "own RRC, still via relay", "--error", [
        ("What", "The nrUE's RRC re-establishment runs (lower machine) while the data still goes via the relay."),
        ("Measured", "Session back 0.60 s median (51 of 51 in run cover_g5)."),
        ("Leaves", "RRCReestablishmentComplete and the RRCReconfiguration that resumes the DRBs.")]),
    "settle": ("rem", 20, 206, "Settling", "1.5 s, still via relay", "--error", [
        ("What", "Waits --reest-settle 1.5 s before sending on its own session: in the first 1.5 s after re-establishment uplinks were lost (93 % in the first 0.5 s)."),
        ("Leaves", "After 1.5 s: sends on its own UE, releases the PC5 link (Direct Link Release); the relay reports it disconnected to the SMF.")]),
    # remote AGV, its own NR link (OAI nrUE RRC)
    "conn": ("rrc", 20, 370, "RRC connected", "N310 counts out-of-sync", None, [
        ("What", "The nrUE is connected; its PDU sessions (own, relay) are up at the UPF."),
        ("Leaves", "N310 = 10 consecutive out-of-sync indications (the board hears no gNB: below −110 dBm): T310 starts.")]),
    "t310": ("rrc", 270, 370, "Out of sync", "T310 1 s", None, [
        ("What", "T310 runs (1 s, from SIB1 / vnf.conf). In sync again before it expires: back to connected."),
        ("Leaves", "T310 expires: radio link failure. T311 starts, the UE searches for the cell.")]),
    "t311": ("rrc", 520, 370, "Cell search", "T311 20 s", None, [
        ("What", "Radio link failure declared; the UE keeps its context and searches. T311 20 s since 1 Dec (10 s was shorter than the cold-store outages)."),
        ("Leaves", "Cell found: random access with an RRCReestablishmentRequest as Msg3. T311 expires: RRC idle, a new RRC Setup and registration.")]),
    "rq": ("rrc", 270, 500, "Re-establishment", "Msg1–4, then reconfig", None, [
        ("What", "PRACH → RAR → RRCReestablishmentRequest (old C-RNTI, PCI, shortMAC-I, cause otherFailure) → RRCReestablishment → Complete → RRCReconfiguration (SRB2, DRBs resume)."),
        ("Core", "No core signalling: the gNB keeps the UE context, the AMF and SMF keep the PDU sessions and the address."),
        ("Fixes", "nrUE: Msg3 is a re-establishment request while T311 runs (rrc_UE.c); gNB: uplink HARQ feedback kept in step afterwards (gNB_scheduler_ulsch.c).")]),
    "setup": ("rrc", 520, 500, "RRC setup", "registration again", "--warn", [
        ("What", "Fallback when T311 expires: RRC Setup, NAS registration and new PDU sessions (seconds). With T311 20 s it did not happen in the 1 Dec runs.")]),
    # relay AGV
    "nro": ("rly", 770, 56, "NR only", "green", "--ok", [
        ("What", "Sends its own data on its own session. Its second PDU session (DNN relay, oaitun_rly) is set up at start."),
        ("Leaves", "Uu RSRP inside [threshLowRelay −95, threshHighRelay −31] dBm (2 dB hysteresis to enter), settled, relay session up, not itself on a relay: it may relay.")]),
    "elig": ("rly", 770, 176, "May relay", "answers solicitations", "--ok", [
        ("What", "Answers discovery solicitations with a response (0x52) in its own mode-1 grant."),
        ("Leaves", "Accepts a Direct Link Establishment Request: serving. Signal outside the range: NR only.")]),
    "serv": ("rly", 770, 296, "Relaying", "blue · NAT, SL-BSR", "--blue", [
        ("What", "DHCPv4 server for the remote; GRE to its nrUE, MASQUERADE into the relay session. Reports the remote to the SMF (Remote UE Report, connected). Its SL-BSR tells the gNB it serves an out-of-coverage UE, so the window keeps a pool."),
        ("Leaves", "Release request, or 3 keep-alives lost: Remote UE Report (disconnected), NR only.")]),
    "wait": ("rly", 770, 416, "Waiting", "stops, ≤ 30 s", "--blue", [
        ("What", "Hold one: the relay stops where it is while the remote's SD-RSRP is within 2 dB of −90 dBm and the remote is not back on its own UE."),
        ("Leaves", "Remote on its own UE, or 30 s (RELAY_WAIT_S).")]),
}
# (from, to, label, offset): offset shifts the arrow sideways (px) for a pair of opposite arrows
TRANS = [   # (from, to, label, offset, label side a/b/l/r, label position along the arrow, explicit route)
    ("own", "disc", "< −100 dBm", 0, "a", .5, None), ("disc", "link", "> −90 dBm", -8, "a", .5, None),
    ("link", "disc", "5 s / reject", -8, "b", .5, None), ("link", "via", "leased", 0, "r", .5, None),
    ("via", "reest", "gNB ≈ relay", 0, "a", .5, None), ("reest", "settle", "DRBs resume", 0, "a", .5, None),
    ("settle", "own", "1.5 s · release", 0, "r", .5, None), ("via", "disc", "3 keep-alives lost", 0, "r", .42, None),
    ("conn", "t310", "N310 = 10", -8, "a", .5, None), ("t310", "conn", "in sync", -8, "b", .5, None),
    ("t310", "t311", "T310 ends", 0, "a", .5, None), ("t311", "rq", "cell found", 0, "r", .5, None),
    ("rq", "conn", "0.60 s median", 0, "l", .45, None), ("t311", "setup", "T311 ends", 0, "r", .5, None),
    ("setup", "conn", "registration", 0, "b", .5, [[600, 556], [600, 574], [100, 574], [100, 426]]),
    ("nro", "elig", "−95…−31 dBm", 10, "l", .5, None), ("elig", "nro", "out of range", 10, "r", .5, None),
    ("elig", "serv", "link request", 10, "l", .5, None), ("serv", "elig", "release · RUR", 10, "r", .5, None),
    ("serv", "wait", "SL edge", 10, "l", .5, None), ("wait", "serv", "home / 30 s", 10, "r", .5, None),
]

# ---------------------------------------------------------------- 2. message flow
LANES = [("rue", "Remote nrUE", "AGV C · nrUE3"), ("rsl", "Remote SL UE", "AGV C"),
         ("lsl", "Relay SL UE", "AGV B · DHCP"), ("lue", "Relay nrUE", "AGV B · NAT"),
         ("gnb", "gNB", "VNF + PNF"), ("amf", "AMF", "free5GC"), ("smf", "SMF", "free5GC + RUR"),
         ("upf", "UPF", "free5GC"), ("edge", "edge", "ext-dn")]
U = "Uu over the boards: PDCP · RLC · MAC · nrlink slot items · GenFSK"
P = "PC5 over the boards: UDP over the sidelink IP · SDAP · PDCP · RLC · SL-SCH (SCI 1-A + 2-A) · GenFSK, in the window"
PCS = "PC5-S over UDP 6603: L2 IDs (src 3 B, dst 3 B) · security header 1 B · MAC-I 4 B · COUNT 2 B · type 1 B · seq 2 B · IEs (tag 1 B, len 1 B, value)"
# (phase, from, to, name, kind, carried by, fields, spec / measured); kind: pc5, uu, core, host, note
FLOW = [
    ("Before: the relay's own PDU session for remotes", None),
    ("lue", "gnb", "ULInformationTransfer [PDU Session Establishment Request]", "uu", U + " · RRC SRB2 · NAS 5GMM UL NAS Transport",
     ["PDU session ID 2, DNN relay, S-NSSAI 1/010203", "5GSM PDU Session Establishment Request inside UL NAS Transport"], "TS 24.501 · TS 23.304 5.4.4"),
    ("gnb", "amf", "Uplink NAS Transport", "core", "N2: NGAP over SCTP", ["the NAS PDU, unchanged", "RAN UE NGAP ID, AMF UE NGAP ID"], "TS 38.413"),
    ("amf", "smf", "Nsmf_PDUSession_CreateSMContext", "core", "SBI: HTTP/2, JSON + the N1 SM container", ["SUPI, DNN relay, PDU session ID 2"], "TS 29.502"),
    ("smf", "upf", "PFCP Session Establishment", "core", "N4: PFCP over UDP 8805", ["PDRs and FARs for the session", "UE address from the relay pool (12.1.2.x)"], "TS 29.244"),
    ("amf", "gnb", "PDU Session Resource Setup Request", "core", "N2: NGAP", ["UPF's N3 tunnel (TEID), QoS flow", "N1: PDU Session Establishment Accept"], "TS 38.413"),
    ("gnb", "lue", "RRCReconfiguration [DRB, Establishment Accept]", "uu", U + " · RRC SRB1",
     ["a DRB for the session", "address 12.1.2.x on oaitun_rly: AGV B may relay from now on"], "measured: relay sessions up at start"),
    ("AGV C drives into the cold store", None),
    ("rue", None, "Uu below −100 dBm: C needs a relay (threshHighRemote). Below −110 dBm its board loses the gNB: N310, T310 1 s, radio link failure; T311 20 s runs.", "note", "", [], ""),
    ("Discovery, Model B", None),
    ("rsl", "lsl", "Discovery Solicitation (0x56)", "pc5", P + " · UDP 6602 · in the pool (mode 2)",
     ["destination Layer-2 ID ff:a6:c1 (relay discovery)", "PCD 15 B: type 1 · relay service code 0x0A6C01 (3 B) · discoverer User Info ID (6 B) · MIC (4 B, under DUIK) · UTC counter LSB (1 B)"], "TS 24.554"),
    ("lsl", "rsl", "Discovery Response (0x52)", "pc5", P + " · UDP 6602 · in B's mode-1 grant",
     ["to C's Layer-2 ID", "discoveree User Info ID, MIC", "C measures it: SD-RSRP above −90 dBm to select"], "TS 24.554, TS 38.304 8.2"),
    ("PC5 unicast link", None),
    ("rsl", "lsl", "Direct Link Establishment Request (0x01)", "pc5", PCS + " · plain",
     ["source and target User Info ID, relay service code", "UE PC5 security capabilities (NEA0–2, NIA0–2), Nonce_1", "PC5 QoS flows: PFI 1 PQI 58 (positioning), PFI 2 PQI 59 (LiDAR)"], "TS 24.587"),
    ("lsl", "rsl", "Direct Link Security Mode Command (0x0D)", "pc5", PCS + " · integrity, new context",
     ["chosen algorithms 128-NEA2 / 128-NIA2", "Nonce_2, KNRP ID", "the capabilities C sent, replayed"], "TS 24.587, TS 33.503"),
    ("rsl", "lsl", "Direct Link Security Mode Complete (0x0E)", "pc5", PCS + " · ciphered and integrity protected from here",
     ["UE PC5 security capabilities", "KNRP-sess from Nonce_1, Nonce_2 → NRPIK, NRPEK, ESP keys"], "TS 33.503"),
    ("lsl", "rsl", "Direct Link Establishment Accept (0x02)", "pc5", PCS + " · ciphered",
     ["IP address configuration: DHCPv4 server", "accepted PC5 QoS flows"], "TS 24.587"),
    ("lsl", "rsl", "RRCReconfigurationSidelink", "pc5", "PC5-RRC over UDP 6604, sealed as PC5-S · " + P,
     ["an SL-DRB per accepted flow: index, PFI, LCID 4 / 5, priority, RLC UM (positioning) / AM (LiDAR)"], "TS 38.331"),
    ("rsl", "lsl", "RRCReconfigurationCompleteSidelink", "pc5", "PC5-RRC over UDP 6604", ["transaction ID"], "TS 38.331"),
    ("Address", None),
    ("rsl", "lsl", "DHCPDISCOVER, DHCPREQUEST", "pc5", "DHCPv4 over UDP 68 → 67 · " + P, ["B's slfwd runs a DHCPv4 server with its own /28 (10.40.x.0/28)"], "RFC 2131"),
    ("lsl", "rsl", "DHCPOFFER, DHCPACK 10.40.x.2", "pc5", "DHCPv4 · " + P,
     ["C puts the address on its sidelink tun and binds its app socket to it", "measured: request → lease 747 ms median, 1.02 s p90"], "RFC 2131 · run cover_g5"),
    ("Report to the core", None),
    ("lsl", "lue", "lease event → the nrUE's NAS hook", "host", "inside AGV B: controller → fwd sidecar → nrUE NAS hook (UDP 6620)",
     ["relay, remote, User Info ID, address, event connect"], "agv_chain.py rur_5gsm"),
    ("lue", "gnb", "UL NAS Transport [Remote UE Report (218)]", "uu", U + " · RRC SRB2",
     ["5GSM: EPD 0x2E · PSI 2 (relay session) · PTI · type 218", "IE 0x76 Remote UE context connected: User Info ID (type 1, 6 B), address type IPv4, 10.40.x.2"], "TS 24.501 8.3.19, 9.11.4.29 · TS 23.304 6.5.1.2"),
    ("gnb", "amf", "Uplink NAS Transport", "core", "N2: NGAP", ["the NAS PDU"], "TS 38.413"),
    ("amf", "smf", "Nsmf_PDUSession_UpdateSMContext", "core", "SBI: HTTP/2 + N1 SM container", ["the SMF keeps the remote UEs per session and logs each change (deploy/smf-rur)"], "TS 29.502"),
    ("smf", "lue", "Remote UE Report Response (219)", "core", "N1N2MessageTransfer → NGAP Downlink NAS Transport → RRC DLInformationTransfer",
     ["PTI echoed", "measured: report → response 97 ms median, 173 ms p90 (121 reports)"], "TS 24.501 8.3.20 · run cover_g5"),
    ("The gNB schedules the sidelink (mode 1)", None),
    ("lue", "gnb", "PUSCH: SL-BSR MAC CE + SidelinkUEInformation flag", "uu", "items 0x14 and 0x15 in B's UL slot message (taken out by gnb_bridge before the PNF)",
     ["SL-BSR per destination: Destination Index 5 b · LCG 3 b · Buffer Size index 8 b", "flag bit 0: relays for a UE out of coverage (keep a pool)"], "TS 38.321 6.1.3.33"),
    ("gnb", "lsl", "Sidelink window: grants + pool", "uu", "AIR_SLWIN broadcast by the gNB board after slot 9",
     ["width (ms), then per grant: id · offset · length (100 µs units): DCI 3_0's addressee, time gap, time resource", "id 0xFF: the pool for UEs out of coverage (C)"], "TS 38.212 7.3.1.4.1"),
    ("Data: C's positions up, commands down", None),
    ("rsl", "lsl", "IP in ESP, on the SL-DRB", "pc5", "ESP AES-GCM-128 · " + P + " · in the pool",
     ["src 10.40.x.2 → edge 192.168.70.132", "DSCP 34 positioning / 10 LiDAR (strict priority queues)"], "TS 33.503 (user plane)"),
    ("lsl", "lue", "GRE over AGV B's LAN", "host", "agvc-lan, 10.30.x.0/24", ["MASQUERADE into oaitun_rly: source becomes 12.1.2.x"], ""),
    ("lue", "gnb", "PUSCH, relay session's DRB", "uu", U + " · in a polled UL slot", ["QoS flow of the relay session"], ""),
    ("gnb", "upf", "GTP-U", "core", "N3: GTP-U over UDP 2152", ["TEID of B's relay session"], "TS 29.281"),
    ("upf", "edge", "IP from 12.1.2.x", "core", "N6", ["the edge logs the arrival; commands go back to this address and port"], ""),
    ("edge", "upf", "command, every 0.5 s", "core", "N6", ["to 12.1.2.x: B's NAT knows it is C's"], ""),
    ("upf", "gnb", "GTP-U", "core", "N3", ["TEID towards the gNB"], ""),
    ("gnb", "lue", "PDSCH, relay session", "uu", U, [""], ""),
    ("lue", "lsl", "NAT back, GRE", "host", "agvc-lan", ["destination 10.40.x.2"], ""),
    ("lsl", "rsl", "IP in ESP, in B's grant", "pc5", P + " · B's mode-1 grant", ["the command"], ""),
    ("rsl", "lsl", "Direct Link Keepalive Request / Response (0x12 / 0x13)", "pc5", PCS, ["every 1 s; 3 unanswered: local release"], "TS 24.587"),
    ("Back in coverage: RRC re-establishment", None),
    ("rue", None, "C's gNB signal is within 3 dB of B's SD-RSRP for 0.5 s (at once when 3 dB ahead): the board syncs, T311 still runs.", "note", "", [], ""),
    ("rue", "gnb", "PRACH preamble (Msg1)", "uu", "nrlink PRACH item in the UE's UL slot message", ["preamble index, RACH occasion"], "TS 38.321 5.1"),
    ("gnb", "rue", "Random access response (Msg2)", "uu", U, ["timing advance, UL grant, TC-RNTI"], ""),
    ("rue", "gnb", "RRCReestablishmentRequest (Msg3)", "uu", U + " · CCCH",
     ["old C-RNTI, PCI, shortMAC-I", "cause otherFailure"], "TS 38.331 5.3.7"),
    ("gnb", "rue", "RRCReestablishment (Msg4)", "uu", U + " · SRB1", ["nextHopChainingCount: new keys"], "TS 38.331 5.3.7"),
    ("rue", "gnb", "RRCReestablishmentComplete", "uu", U + " · SRB1", ["measured: 0.60 s median from the request"], "run cover_g5"),
    ("gnb", "rue", "RRCReconfiguration: SRB2, DRBs resume", "uu", U + " · SRB1", ["the PDU sessions continue: same address, no core signalling", "C then waits 1.5 s before it sends on them"], "TS 38.331"),
    ("Release", None),
    ("rsl", "lsl", "Direct Link Release Request (0x07)", "pc5", PCS, ["cause"], "TS 24.587"),
    ("lsl", "rsl", "Direct Link Release Accept (0x08)", "pc5", PCS, [], "TS 24.587"),
    ("lue", "gnb", "UL NAS Transport [Remote UE Report: disconnected]", "uu", U, ["IE 0x70 Remote UE context disconnected"], "TS 24.501 8.3.19"),
    ("gnb", "smf", "→ AMF → SMF: UpdateSMContext", "core", "N2 NGAP, then SBI", ["the SMF drops C from B's relay session"], ""),
    ("smf", "lue", "Remote UE Report Response", "core", "SBI, N2, RRC", [], "TS 24.501 8.3.20"),
]


def _flow():
    out, phase = [], None
    for f in FLOW:
        if f[1] is None and isinstance(f[0], str) and len(f) == 2:
            phase = f[0]
            out.append({"ph": phase})
            continue
        a, b, name, kind, via, fields, spec = f
        out.append({"a": a, "b": b, "n": name, "k": kind, "v": via, "f": fields, "s": spec, "p": phase})
    return out


PROC_CSS = """
.pr-grid { display: grid; grid-template-columns: minmax(0, 1.65fr) minmax(280px, 1fr); gap: 24px; padding: 24px; align-items: start; }
@media (max-width: 900px) { .pr-grid { grid-template-columns: 1fr; padding: 16px; } }
.pr-grid svg { width: 100%; height: auto; display: block; }
.pr-st rect { fill: #fff; stroke: var(--navy); stroke-width: 1.5; cursor: pointer; transition: fill .15s ease-out, stroke .15s ease-out; }
.pr-st .bar { stroke: none; cursor: pointer; }
.pr-st:hover rect.box, .pr-st:focus rect.box { fill: var(--bg-alt); }
.pr-st.sel rect.box { fill: var(--bg-alt); stroke: var(--magenta); stroke-width: 2.5; }
.pr-st:focus { outline: none; }
.pr-st text { pointer-events: none; }
.pr-st .t { fill: var(--navy); font: 600 14px var(--head); }
.pr-st .s { fill: var(--text-muted); font: 500 11.5px var(--display); }
.pr-tr { fill: none; stroke: var(--text-muted); stroke-width: 1.4; }
.pr-trl { fill: var(--blue-deep); font: 500 12px var(--display); paint-order: stroke; stroke: #fff; stroke-width: 4px; stroke-linejoin: round; }
.pr-wide { overflow-x: auto; } @media (max-width: 900px) { .pr-wide svg { min-width: 680px; } }
.pr-mach { fill: var(--navy); font: 600 12px var(--display); letter-spacing: .12em; }
.pr-sep { stroke: var(--border); stroke-width: 1; }
.pr-side { display: grid; gap: 12px; align-content: start; position: sticky; top: 96px; }
.pr-side h3 { margin: 0; font: 600 22px/1.2 var(--head); color: var(--navy); }
.pr-side .sub { font: 500 14px var(--mono); color: var(--text-muted); }
.pr-side dl { margin: 0; display: grid; gap: 10px; }
.pr-side dt { font: 600 12px var(--display); letter-spacing: .12em; text-transform: uppercase; color: var(--text-muted); }
.pr-side dd { margin: 2px 0 0; font-size: 15px; line-height: 1.5; color: var(--navy); }
.pr-side ul { margin: 4px 0 0; padding-left: 18px; font-size: 14.5px; line-height: 1.5; color: var(--navy); }
.pr-side .k { display: inline-flex; align-items: center; gap: 8px; padding: 4px 10px; border-radius: 999px; background: var(--tag-bg);
              font: 600 12.5px var(--display); color: var(--blue-deep); width: fit-content; }
.pr-side .k i { width: 18px; height: 0; border-top: 3px solid; display: inline-block; }
.pr-key { display: flex; flex-wrap: wrap; gap: 8px 20px; padding: 0 24px 16px; font-size: 13px; color: var(--text-muted); }
.pr-key span { display: inline-flex; align-items: center; gap: 8px; }
.pr-key i { width: 22px; height: 0; border-top: 3px solid; display: inline-block; }
.pr-ph { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 24px 12px; }
.pr-ph button { height: 36px; padding: 0 12px; border: 1px solid var(--border); background: #fff; color: var(--navy); border-radius: 3px;
                font: 500 13px var(--display); cursor: pointer; }
.pr-ph button:hover { background: var(--bg-alt); }
.pr-ph button[aria-current="true"] { border-color: var(--navy); box-shadow: inset 0 -2px 0 var(--magenta); font-weight: 600; }
.pr-seq { border: 1px solid var(--border); border-radius: 4px; }
.pr-seqh { background: #fff; border-bottom: 1px solid var(--border); }
.pr-seqb { max-height: min(70vh, 760px); overflow-y: auto; overscroll-behavior: contain; }
.pr-ln { fill: var(--navy); font: 600 15px var(--head); }
.pr-lns { fill: var(--text-muted); font: 500 12px var(--display); }
.pr-life { stroke: var(--border); stroke-width: 1.5; stroke-dasharray: 4 4; }
.pr-msg { cursor: pointer; }
.pr-msg .hit { fill: transparent; }
.pr-msg:hover .hit, .pr-msg:focus .hit { fill: var(--bg-alt); }
.pr-msg.sel .hit { fill: rgba(226, 0, 115, .08); }
.pr-msg:focus { outline: none; }
.pr-msg line { stroke-width: 2; }
.pr-msg text.n { font: 600 12.5px var(--mono); fill: var(--text-muted); }
.pr-msg text.m { font: 500 13.5px var(--display); fill: var(--navy); paint-order: stroke; stroke: #fff; stroke-width: 4px; stroke-linejoin: round; }
.pr-msg.sel text.m, .pr-msg:hover text.m { stroke: var(--bg-alt); }
.pr-msg.sel text.m { font-weight: 600; stroke: #fbe6f0; }
.pr-phase rect { fill: var(--bg-alt); } .pr-phase text { fill: var(--navy); font: 600 13px var(--display); letter-spacing: .08em; text-transform: uppercase; }
.pr-note rect { fill: #fff; stroke: var(--idle); stroke-dasharray: 3 3; } .pr-note text { fill: var(--text-muted); font: 500 13px var(--display); }
.pr-seq { overflow-x: auto; } @media (max-width: 900px) { .pr-seqi { min-width: 860px; } .pr-ph { flex-wrap: nowrap; overflow-x: auto; } .pr-ph button { flex: none; } }
.k-pc5 { stroke: var(--magenta); } .k-uu { stroke: var(--blue); } .k-core { stroke: var(--navy); } .k-host { stroke: var(--idle); stroke-dasharray: 5 4; }
.f-pc5 { fill: var(--magenta); } .f-uu { fill: var(--blue); } .f-core { fill: var(--navy); } .f-host { fill: var(--idle); }
.pr-ctl { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 0 24px 24px; }
.pr-ctl button { height: 44px; min-width: 44px; padding: 0 16px; border: 1px solid var(--border); background: #fff; color: var(--navy);
                 font: 600 14px var(--display); border-radius: 3px; cursor: pointer; }
.pr-ctl button.primary { background: var(--navy); border-color: var(--navy); color: #fff; min-width: 96px; }
.pr-ctl button:hover:not(.primary) { background: var(--bg-alt); }
.pr-ctl .pos { font: 500 13px var(--mono); color: var(--text-muted); margin-left: 8px; }
@media (prefers-reduced-motion: reduce) { .pr-st rect { transition: none; } }
"""

PROC_HTML = """
  <section class="card" aria-label="Relay procedure: state diagram" id="prstates" data-tab="sidelink">
    <div class="hd"><h2>The relay procedure: states</h2><span class="meta"><span class="chip"><span class="dot idle"></span>From the code · measured numbers</span></span></div>
    <div class="pr-grid">
      <div class="pr-wide"><svg viewBox="0 0 960 600" role="img" aria-label="State diagram of the remote AGV (PC5 side and its own RRC) and of the relay AGV" id="pr-ssvg">
        <defs><marker id="pr-ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="#587590"/></marker></defs>
        <text class="pr-mach" x="20" y="30">REMOTE AGV · PC5 SIDE</text>
        <text class="pr-mach" x="20" y="342">REMOTE AGV · ITS OWN NR LINK (RRC)</text>
        <text class="pr-mach" x="770" y="30">RELAY AGV</text>
        <line class="pr-sep" x1="20" x2="690" y1="306" y2="306"/><line class="pr-sep" x1="725" x2="725" y1="16" y2="590"/>
        <g id="pr-tr"></g><g id="pr-st"></g>
      </svg></div>
      <div class="pr-side" aria-live="polite" id="pr-sd"></div>
    </div>
    <div class="pr-key"><span><i style="border-color:var(--ok)"></i>LED green: own NR link</span><span><i style="border-color:var(--error)"></i>red: via a relay</span><span><i style="border-color:var(--blue)"></i>blue: relaying</span><span><i style="border-color:var(--navy)"></i>RRC state, no LED</span><span>Select a state for its triggers, timers and specs.</span></div>
  </section>
  <section class="card" aria-label="Relay procedure: message flow down to the 5G core" id="prflow" data-tab="sidelink">
    <div class="hd"><h2>The relay procedure: every message, down to the 5G core</h2><span class="meta"><span class="chip"><span class="dot idle"></span>One relay episode · AGV C via AGV B</span></span></div>
    <div class="pr-key" style="padding-top:16px"><span><i style="border-color:var(--magenta)"></i>PC5: sidelink, over the boards in the window</span><span><i style="border-color:var(--blue)"></i>Uu: NR slots, over the boards</span><span><i style="border-color:var(--navy)"></i>5G core: N2, N3, N4, N6, SBI</span><span><i style="border-color:var(--idle);border-top-style:dashed"></i>inside an AGV (host)</span></div>
    <div class="pr-ph" id="pr-ph" role="toolbar" aria-label="Jump to a phase"></div>
    <div class="pr-grid" style="padding-top:0">
      <div class="pr-seq"><div class="pr-seqi">
        <div class="pr-seqh"><svg viewBox="0 0 1000 52" aria-hidden="true" id="pr-head"></svg></div>
        <div class="pr-seqb" id="pr-body" tabindex="0" aria-label="Messages, use the arrow keys"><svg viewBox="0 0 1000 100" role="list" id="pr-fsvg"></svg></div>
      </div></div>
      <div class="pr-side" aria-live="polite" id="pr-fd"></div>
    </div>
    <div class="pr-ctl">
      <button type="button" id="pr-prev" aria-label="Previous message">‹</button>
      <button type="button" class="primary" id="pr-play">Play</button>
      <button type="button" id="pr-next" aria-label="Next message">›</button>
      <span class="pos" id="pr-pos"></span>
    </div>
  </section>
"""

PROC_JS = r"""
// ---------------------------------------------------------------- Sidelink tab: the relay procedure (states, message flow)
(function relayProcedure() {
  const $p = id => document.getElementById(id), NS = "http://www.w3.org/2000/svg";
  if (!$p("pr-ssvg")) return;
  const el = (tag, at, parent) => { const e = document.createElementNS(NS, tag); for (const k in at) e.setAttribute(k, at[k]); if (parent) parent.appendChild(e); return e; };
  const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
  const ST = __STATES__, TR = __TRANS__, LANES = __LANES__, FLOW = __FLOW__;
  const W = 160, H = 56;
  // ---- states
  const G = {};
  for (const [id, [m, x, y, t, s, led, det]] of Object.entries(ST)) {
    const g = el("g", { class: "pr-st", tabindex: 0, role: "button", "aria-label": `${t}: ${s}` }, $p("pr-st"));
    el("rect", { class: "box", x, y, width: W, height: H, rx: 6 }, g);
    if (led) el("rect", { class: "bar", x, y, width: 6, height: H, rx: 2, style: `fill:var(${led})` }, g);
    el("text", { class: "t", x: x + 16, y: y + 23 }, g).textContent = t;
    el("text", { class: "s", x: x + 16, y: y + 42 }, g).textContent = s;
    g.onclick = () => pickState(id); g.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pickState(id); } };
    G[id] = g;
  }
  const edge = (r, tx, ty) => {                            // where the line from the box centre towards (tx, ty) leaves the box
    const cx = r[1] + W / 2, cy = r[2] + H / 2, dx = tx - cx, dy = ty - cy;
    const k = Math.min(Math.abs((W / 2) / (dx || 1e-9)), Math.abs((H / 2) / (dy || 1e-9)));
    return [cx + dx * k, cy + dy * k];
  };
  const lab = (x, y, side, text) => {
    const o = { a: [0, -7, "middle"], b: [0, 15, "middle"], l: [-8, 4, "end"], r: [8, 4, "start"] }[side];
    el("text", { class: "pr-trl", x: x + o[0], y: y + o[1], "text-anchor": o[2] }, $p("pr-tr")).textContent = text;
  };
  for (const [a, b, text, off, side, at, route] of TR) {
    if (route) {
      el("polyline", { class: "pr-tr", points: route.map(p => p.join(",")).join(" "), "marker-end": "url(#pr-ar)" }, $p("pr-tr"));
      lab((route[1][0] + route[2][0]) / 2, route[1][1], side, text); continue;
    }
    const A = ST[a], B = ST[b];
    const ac = [A[1] + W / 2, A[2] + H / 2], bc = [B[1] + W / 2, B[2] + H / 2];
    const len = Math.hypot(bc[0] - ac[0], bc[1] - ac[1]), nx = -(bc[1] - ac[1]) / len * off, ny = (bc[0] - ac[0]) / len * off;
    const p1 = edge(A, bc[0] + nx, bc[1] + ny), p2 = edge(B, ac[0] + nx, ac[1] + ny);
    const q1 = [p1[0] + nx, p1[1] + ny], q2 = [p2[0] + nx, p2[1] + ny];
    el("line", { class: "pr-tr", x1: q1[0], y1: q1[1], x2: q2[0], y2: q2[1], "marker-end": "url(#pr-ar)" }, $p("pr-tr"));
    lab(q1[0] + (q2[0] - q1[0]) * at, q1[1] + (q2[1] - q1[1]) * at, side, text);
  }
  function pickState(id) {
    for (const k in G) G[k].classList.toggle("sel", k === id);
    const [m, , , t, s, led, det] = ST[id];
    const mach = { rem: "Remote AGV · PC5 side", rrc: "Remote AGV · own NR link (RRC)", rly: "Relay AGV" }[m];
    const outs = TR.filter(x => x[0] === id).map(x => `${ST[x[1]][3]} <span style="color:var(--text-muted)">(${esc(x[2])})</span>`);
    $p("pr-sd").innerHTML = `<span class="k">${mach}</span><h3>${esc(t)}</h3><div class="sub">${esc(s)}</div><dl>` +
      det.map(([l, v]) => `<div><dt>${esc(l)}</dt><dd>${esc(v)}</dd></div>`).join("") +
      (outs.length ? `<div><dt>Next</dt><dd>${outs.join("<br>")}</dd></div>` : "") + "</dl>";
  }
  pickState("via");
  // ---- message flow
  const X = i => 70 + i * 107.5, LI = Object.fromEntries(LANES.map((l, i) => [l[0], i]));
  for (const [i, [id, t, s]] of LANES.entries()) {
    el("text", { class: "pr-ln", x: X(i), y: 23, "text-anchor": "middle" }, $p("pr-head")).textContent = t;
    el("text", { class: "pr-lns", x: X(i), y: 42, "text-anchor": "middle" }, $p("pr-head")).textContent = s;
  }
  const svg = $p("pr-fsvg"), RH = 34, PH = 32;
  let y = 8, n = 0; const rows = [], phases = [];
  const lifeG = el("g", {}, svg), bodyG = el("g", {}, svg);
  for (const f of FLOW) {
    if (f.ph) { const g = el("g", { class: "pr-phase" }, bodyG); el("rect", { x: 0, y, width: 1000, height: PH - 6 }, g); el("text", { x: 12, y: y + 18 }, g).textContent = f.ph; phases.push([f.ph, y, rows.length]); y += PH; continue; }
    if (f.k === "note") {
      const g = el("g", { class: "pr-note" }, bodyG), x0 = X(LI[f.a]) - 40;
      el("rect", { x: x0, y: y + 2, width: 1000 - x0 - 12, height: 40, rx: 3 }, g);
      const words = f.n.split(" "); let l1 = "", l2 = ""; for (const w of words) (l1.length + w.length < (1000 - x0 - 30) / 7 && !l2 ? (l1 += (l1 ? " " : "") + w) : (l2 += (l2 ? " " : "") + w));
      el("text", { x: x0 + 10, y: y + 18 }, g).textContent = l1; el("text", { x: x0 + 10, y: y + 35 }, g).textContent = l2;
      y += 48; continue;
    }
    n++;
    const a = X(LI[f.a]), b = X(LI[f.b]), g = el("g", { class: "pr-msg", tabindex: -1, role: "listitem", "aria-label": `${n}. ${f.n}` }, bodyG);
    el("rect", { class: "hit", x: 0, y, width: 1000, height: RH }, g);
    el("text", { class: "n", x: 6, y: y + 22 }, g).textContent = String(n).padStart(2, "0");
    const yl = y + RH - 9, dir = b > a ? 1 : -1;
    el("line", { class: "k-" + f.k, x1: a, y1: yl, x2: b - dir * 7, y2: yl }, g);
    el("path", { class: "f-" + f.k, d: `M${b} ${yl} l${-dir * 9} -5 v10 z` }, g);
    el("circle", { class: "f-" + f.k, cx: a, cy: yl, r: 3 }, g);
    const lx = (a + b) / 2, t = el("text", { class: "m", x: Math.min(Math.max(lx, 150), 860), y: yl - 6, "text-anchor": "middle" }, g);
    t.textContent = f.n;
    f.i = rows.length; f.no = n; f.y = y; rows.push([g, f]);
    g.onclick = () => pick(f.i, false);
    y += RH;
  }
  y += 8;
  svg.setAttribute("viewBox", `0 0 1000 ${y}`);
  for (let i = 0; i < LANES.length; i++) el("line", { class: "pr-life", x1: X(i), x2: X(i), y1: 0, y2: y }, lifeG);
  for (const [name, py, ri] of phases) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = name;
    b.onclick = () => pick(ri, true); $p("pr-ph").appendChild(b); b._ri = ri;
  }
  const KN = { pc5: ["PC5 · over the boards", "--magenta"], uu: ["Uu · over the boards", "--blue"], core: ["5G core", "--navy"], host: ["inside the AGV", "--idle"] };
  let cur = 0, playing = false, timer = null;
  function pick(i, scroll) {
    cur = Math.max(0, Math.min(rows.length - 1, i));
    rows.forEach(([g], k) => g.classList.toggle("sel", k === cur));
    const f = rows[cur][1], [kn, kc] = KN[f.k];
    const from = LANES[LI[f.a]][1], to = LANES[LI[f.b]][1];
    $p("pr-fd").innerHTML = `<span class="k"><i style="border-color:var(${kc})"></i>${kn}</span>` +
      `<h3>${String(f.no).padStart(2, "0")} · ${esc(f.n)}</h3><div class="sub">${esc(from)} → ${esc(to)}</div><dl>` +
      (f.v ? `<div><dt>Carried by</dt><dd>${esc(f.v)}</dd></div>` : "") +
      (f.f.filter(Boolean).length ? `<div><dt>Contents</dt><dd><ul>${f.f.filter(Boolean).map(x => `<li>${esc(x)}</li>`).join("")}</ul></dd></div>` : "") +
      (f.s ? `<div><dt>Spec · source</dt><dd>${esc(f.s)}</dd></div>` : "") + `<div><dt>Phase</dt><dd>${esc(f.p)}</dd></div></dl>`;
    $p("pr-pos").textContent = `${cur + 1} / ${rows.length}`;
    let ph = null; for (const b of $p("pr-ph").children) if (b._ri <= cur) ph = b;
    for (const b of $p("pr-ph").children) b.setAttribute("aria-current", b === ph ? "true" : "false");
    if (scroll) {                                            // keep the selected row in view inside the scroller
      const body = $p("pr-body"), sc = body.clientWidth / 1000, top = f.y * sc, bot = (f.y + RH) * sc;
      if (top < body.scrollTop + 40 || bot > body.scrollTop + body.clientHeight - 20) body.scrollTo({ top: Math.max(0, top - 80), behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    }
  }
  const step = d => pick(cur + d, true);
  const setPlay = on => { playing = on; $p("pr-play").textContent = on ? "Pause" : "Play"; clearInterval(timer); if (on) timer = setInterval(() => { if ($p("prflow").hidden) return; if (cur >= rows.length - 1) setPlay(false); else step(1); }, 2600); };
  $p("pr-play").onclick = () => setPlay(!playing);
  $p("pr-prev").onclick = () => step(-1); $p("pr-next").onclick = () => step(1);
  $p("pr-body").addEventListener("keydown", e => {
    if (e.key === "ArrowDown" || e.key === "ArrowRight") { e.preventDefault(); step(1); }
    if (e.key === "ArrowUp" || e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
  });
  pick(0, false);
})();
"""

PROC_JS = (PROC_JS.replace("__STATES__", json.dumps(STATES, ensure_ascii=False))
           .replace("__TRANS__", json.dumps(TRANS, ensure_ascii=False))
           .replace("__LANES__", json.dumps(LANES, ensure_ascii=False))
           .replace("__FLOW__", json.dumps(_flow(), ensure_ascii=False)))
