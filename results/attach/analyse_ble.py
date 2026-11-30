import json, collections
B=[l.rstrip('\n').split('|') for l in open('ble_ue_f.txt')]
I=[l.rstrip('\n').split('|') for l in open('ble_ip.txt')]
# IP packets on the core's ble2 tun: each appears up to 3x on -i any (tun, bridge, veth) -> keep the first of a burst
ip=[]; 
for t,s,d,ln,pr,info in I:
    t=float(t)
    if ip and abs(t-ip[-1]['t'])<0.002 and ip[-1]['len']==int(ln) and ip[-1]['info']==info: continue
    ip.append(dict(t=t,dir='UL' if s=='10.70.0.12' else 'DL',len=int(ln),info=info))
tip0=ip[0]['t']
# end: the PDU Session Establishment Accept is the last DL ESP before the n3iwue's router solicitation; take the UE's t1
t1=float(open('ble_t1').read()) if False else None
for r in ip: print("%7.1f %s %4d %s"%((r['t']-tip0)*1e3,r['dir'],r['len'],r['info'][:60]))
