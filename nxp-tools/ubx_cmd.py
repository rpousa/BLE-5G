#!/usr/bin/env python3
"""ubx_cmd.py <serial> "cmd1" "cmd2" ... : send ubxlink commands over the board's VCOM, print each reply line."""
import glob, serial, sys, time
port = glob.glob('/dev/serial/by-id/*' + sys.argv[1] + '-if02')[0]
s = serial.Serial(port, 115200, timeout=0.2)
time.sleep(0.1); s.reset_input_buffer()
for c in sys.argv[2:]:
    if c.startswith('sleep '): time.sleep(float(c.split()[1])); continue
    t0 = time.time(); s.write((c + '\r').encode())
    wait = 3.0
    if c.startswith('rx '): wait = int(c.split()[1]) / 1e6 + 3
    buf = b''
    while time.time() - t0 < wait:
        buf += s.read(4096)
        if buf.endswith(b'\n') and (b'OK' in buf or b'ERR' in buf): break
    print(f'{time.time():.3f} > {c}\n   {buf.decode(errors="replace").strip()}', flush=True)
