# Experiment 2: three AGVs over NR sidelink (11 Nov – 1 Dec 2026)

This folder holds the second experiment on the nrlink testbed. The first experiment is described in the top-level
[README](../README.md) and [docs/](../docs): two NR UEs over nFAPI and two Bluetooth LE non-3GPP UEs on two PCs.

Here three AGVs are simulated. Each AGV is one FRDM-MCXW72 board on nrlink firmware: the UE1, UE2 and BLE1 boards
(BLE1 is reflashed from `hci_bb` to nrlink; board C, GLNAOWUSDREB4, is reached through its Pico). Each AGV has its own
OAI nrUE on the Uu link. The hops between AGVs use OAI's NR sidelink (PC5, release `sl-release-2025w49`). This sidelink
shares the boards' 2.4 GHz air with the gNB and runs inside sidelink windows that the gNB grants. When an AGV loses
coverage (by position: path loss plus a shielded cold store on its route), a layer-3 UE-to-network relay carries its
traffic through an AGV that is still in coverage.

## Steps

| When | Step | Where |
|---|---|---|
| 11 Nov | **A**: OAI NR sidelink mode 2 over rfsim, unchanged (7.8 Mbit/s, 8 ms RTT) | `results/sidelink/STEP_A.md` |
| 11 Nov | **B**: the same two sidelink UEs over two boards on 2450 MHz (`nrlink_sl.c` L1 emulation + `sl_bridge.py`): 0 % loss, 28 / 49 / 89 ms ping at 56 / 500 / 1400 B, about 280 kbit/s TCP each way | `results/sidelink/stepB/` |
| 11–12 Nov | Daisy chain: two radio hops (host relay, or nrlink v5 firmware repeater) | `results/sidelink/daisy/` |
| 11–12 Nov | **C**: sidelink mode 1 and an OAI U2N relay (remote UE without Uu) over the boards | `results/sidelink/stepC/` |
| 12 Nov | AGV relay chain (pivot / relay / remote) and the dual gateway, hops over OAI sidelink in gNB windows | `results/agv_chain/` (`L*`, `dual_*` runs), `OPTION3_REUSE.md` |
| 13–19 Nov | Coverage by position, platoon holds, then a layer-3 relay after TS 23.304 / 24.554: discovery, PC5-S, DHCPv4, relay PDU session, PC5 security, measured SD-RSRP, QoS, Remote UE Report over NAS | `results/agv_chain/` (`cover_*` runs), `deploy/` |
| 20 Nov | Sidelink mode 1: the gNB schedules from the SL-BSRs (nrlink v7 firmware) | run `cover_m1_L1_w25` |
| 23 Nov | Mode-2 memory leaks in OAI's sidelink UE fixed (650 MB/h per UE before) | `results/sidelink/memleak/` |
| 24–26 Nov | 3GPP alignment: PC5-S with 128-NIA2/NEA2, keep-alives, Model A/B discovery, PC5-RRC, SL-BSR MAC CE / DCI 3_0, RLF and RRC re-establishment (RRC timers in wall time) | run `cover_g3_m1_L1_w25` |
| 1 Dec | Re-establishment that holds: T311 20 s (with the RRC timers in wall time, 10 s was shorter than the cold-store outages at 1.8 m/s), the nrUE's Msg3 race during re-establishment fixed, live demo watchdog; 30 of 30 radio link failures re-established | run `cover_g4_m1_L1_w25` |
| 1 Dec | Twice the speed: AGVs at 3.6 m/s; a remote prefers the gNB over a relay that is farther away (re-establishment starts within 3 dB, 1.5 s settle), a relay waits for the AGV it carries; gNB ignores uplink CRCs for HARQ processes not awaiting feedback (one AGV's uplink stalled ~70 s after some re-establishments); watchdog restarts a gNB bridge that lost its board; 51 of 51 radio link failures re-established | run `cover_g5_m1_L1_w25` |

The full detail of each step is in the commit messages on the `sidelink` branch (`git log main..sidelink`).

## What is in this folder

| Path | What |
|---|---|
| `results/sidelink/` | steps A, B and C, the daisy chain and the memory leak: notes, logs, run scripts, `nrlink_sl.c` and the patches against the OAI sidelink tree (`sl-tree-*.patch`) |
| `results/agv_chain/` | AGV runs: per-run traces (`trace_*.json`), raw logs (`raw_logs.tar.xz` up to 19 Nov, `raw_logs_m1.tar.xz` for the mode-1 runs of 20 and 25 Nov, `raw_logs_g4.tar.xz` and `raw_logs_g5.tar.xz` for 1 Dec), the page generator `make_dual_page.py` with its parts (`story.py`, `nfapi.py`, `deck_tab.py`, `annex_tool.py`, `runs_routes.py`), the findings, the 8-slide deck and the logos |
| `deploy/smf-rur/` | free5GC SMF patch for the Remote UE Report (TS 24.501 8.3.19/20), image `free5gc/smf:v4.3.0-rur` |
| `deploy/oai-ue-rur/` | OAI nrUE patch that sends the Remote UE Report over NAS |

Rebuild the AGV page with `python3 sidelink-agv/results/agv_chain/make_dual_page.py`. It writes
`docs/pages/agv-dual-gateway.html` and `agv-dual-runs.json`. To run it from the raw logs, first unpack the archives
next to it.

## What stays in the shared trees

The two experiments run on the same boards, PCs, OAI build and core. The files below are used by both, or are installed
into a shared directory, so they stay where they are:

| Path | Sidelink / AGV part |
|---|---|
| `nrlink/sl_bridge.py`, `nrlink/repeater.py` | the sidelink air bridge and the v5 repeater set-up (installed in `~/oai/nrlink/`) |
| `nrlink/apps/agv_chain.py`, `agv_chain_live.py`, `agv_chain_report.py`, `make_chain_live.py`, `agv_{chain,dual,cover}_live.html` | AGV controller, the core PC's live server and pages, run reports |
| `nrlink/deploy/agvc-relay/` | the image for the layer-3 relay sidecars |
| `nrlink/nrlink.sh` | `live start --scenario chain|dual|cover` and the `--sl-window`, `--pc5`, `--relay`, `--disc-model`, `--coverage`, `--sl-sched` options |
| `nrlink/gnb_bridge.py`, `nrlink/nrlink.py` | `--sl-window` (gNB-granted sidelink windows), mode-1 grants from SL-BSRs, sidelink air frames |
| `firmware/sdk/.../genfsk/nrlink/nrlink.c`, `firmware/images/nrlink_v5..v7.bin` | repeater (v5), host link on LPUART0 for the Pico (v6), mode-1 staging (v7) |
| `firmware/pico_bridge/` | Pico C bridge for board C |
| `oai/nrlink-oai.patch` | nrUE hook: out-of-coverage self-clocking, RRC timers, Service Reject handling, RRCReestablishmentRequest as Msg3 while T311 runs (`rrc_UE.c`), uplink HARQ feedback kept in step (`gNB_scheduler_ulsch.c`) |
| `deploy/free5gc/`, `deploy/nrlink/` | the relay DNN, SMF image tag, `vnf.conf` RLF timers (T310, N310, T311), `ue*.conf` second PDU session |
| `docs/pages/agv-relay-chain.html`, `agv-dual-gateway.html`, `agv-*-runs.json` | the published pages, served with the others from `docs/pages/` (landing page `index.html`) |
