import math, json
L=[l.rstrip('\n').split('|') for l in open('n3iwf.txt')]
t0,t1=1796048309.1398,1796048309.3600
UE,N3='192.168.70.160','192.168.70.139'
rows=[]
for i,(t,s,d,ln,pr,info) in enumerate(L):
    t=float(t)
    if not(t0<=t<=t1) or {s,d}!={UE,N3}: continue
    inner=''
    if pr=='ESP' and i+1<len(L): inner=L[i+1][5]
    rows.append(dict(t=t,dir='UL' if s==UE else 'DL',ip=int(ln),proto=pr,info=info,inner=inner))
# Bluetooth carriage (measured link setup, ble_ip_link.py): one IP packet per L2CAP SDU: 2 B SDU length + 4 B basic
# header, split into LE 1M link-layer PDUs of at most 27 B payload, each 10 B of framing (preamble 1, AA 4, header 2,
# CRC 3), and each answered by the peer's empty PDU (10 B) when it has nothing to send
tot=dict(ip=0,l2cap=0,ll_pdus=0,ll_frame=0,empty=0)
for r in rows:
    sdu=r['ip']+6; k=math.ceil(sdu/27); r['ll']=k
    tot['ip']+=r['ip']; tot['l2cap']+=6; tot['ll_pdus']+=k; tot['ll_frame']+=10*k; tot['empty']+=10*k
for r in rows: print("%.4f %s %4d B %2d LL  %s %s"%(r['t']-t0,r['dir'],r['ip'],r['ll'],r['info'][:50],('| '+r['inner'][:60]) if r['inner'] else ''))
print(len(rows),"IP packets",tot, "air", sum(tot.values())-tot['ll_pdus'])
json.dump(dict(rows=rows,tot=tot,dur=rows[-1]['t']-t0),open('n3_summary.json','w'),indent=1)
