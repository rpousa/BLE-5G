import json, math, sys, collections
R=[json.loads(l) for l in open('attach_trace.jsonl')]
OFF=1796048170.0266-256785.330977       # epoch - VNF monotonic, from the PRACH slot (945.19) = RA start in vnf.log
import os
t0=1796048170.0266; t1=float(os.environ.get("T1MONO","256785.962370"))+OFF+0.002
UE=0xc7e1; RAR=0x0113; SI=0xFFFF
win=[r for r in R if t0-1e-6<=r['t']<=t1]
idle=[r for r in R if r['t']<t0-0.5]
RAD=9
def acc(rs):
    c=collections.Counter(); n=collections.Counter()
    for r in rs:
        dfr=math.ceil(r['dlen']/248) if r['dl'] or r['ul'] else 0
        # the DL broadcast is sent unless skipped (skip-empty: no items and no UL); tx = DL fragments, then polls (7 B)
        sent_dl = len(r['tx'])>0 and (r['tx'][0]!=7 or r['dl'])
        dfr=math.ceil(r['dlen']/248) if sent_dl else 0
        polls=r['tx'][dfr:]
        n['slots']+=1; n['ul_slots']+=r['ul']; n['dl_frames']+=dfr; n['polls']+=len(polls); n['ul_frames']+=len(r['rx'])
        if dfr:
            c['radio']+=RAD*dfr; c['airhdr']+=7*dfr; c['msghdr']+=10
            for t,l,rn in r['dl']:
                c['itemhdr']+=3
                if t==1: c['ssb']+=l; n['ssb']+=1
                elif t==2:
                    if rn==SI: c['sib']+=l
                    elif rn==UE or rn==RAR: c['dci']+=l; n['dci_ue']+=1
                    else: c['dci_other']+=l
                elif t==3:
                    if rn==SI: c['sib']+=l; n['sib1']+=1
                    elif rn in (UE,RAR): c['tbhdr']+=4; c['dl_data']+=l-4; n['dl_tb']+=1
                    else: c['tb_other']+=l
                elif t==4: c['ulgrant']+=l
                else: c['other']+=l
        for p in polls: c['radio']+=RAD; c['poll']+=p
        for (uid,rn,ln,its) in r['ue']:
            c['radio']+=RAD; c['airhdr']+=7; c['msghdr']+=10
            if not its: n['empty_reply']+=1
            for t,l,_ in its:
                c['itemhdr']+=3
                if t==0x11: c['tbhdr']+=5; c['ul_data']+=l-5; n['pusch']+=1
                elif t==0x12: c['uci']+=l; n['uci']+=1
                elif t==0x13: c['prach']+=l; n['prach']+=1
                else: c['other']+=l
        # extra rx fragments beyond one per reply
        extra=len(r['rx'])-len(r['ue'])
        if extra>0: c['radio']+=RAD*extra; c['airhdr']+=7*extra
    return c,n
c,n=acc(win); ci,ni=acc(idle)
dur=t1-t0; idur=idle[-1]['t']-idle[0]['t']
print("window %.3f s"%dur, dict(n)); print({k:v for k,v in c.items()}, "total", sum(c.values()))
print("idle %.2f s"%idur, dict(ni), "bytes/s %.0f"%(sum(ci.values())/idur))
json.dump(dict(dur=dur,c=c,n=n,idle_bps=sum(ci.values())/idur,idle_c={k:v/idur for k,v in ci.items()}),open('nr_summary.json','w'),indent=1)
