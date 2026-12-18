"""Round 88: paired timing driver. For each hour, PAIRS pairs of fresh processes (main, new), the order alternating from pair to
pair; appends one JSON line per sample to OUT. Usage: drive.py PAIRS OUT [HOURS...]"""
import sys, subprocess, json, os
VER = dict(main='/tmp/lp_main', new='/home/claude/wt/block-refs')
HOURS = sys.argv[3:] or ['cb_ETH_09', 'cb_ETH_21', 'cb_BTC_09', 'cb_BTC_21', 'by_BTC_09', 'by_BTC_21', 'by_ETH_10', 'by_ETH_21']
out = open(sys.argv[2], 'a')
for p in range(int(sys.argv[1])):
    for n in HOURS:
        order = ['main', 'new'] if (p + HOURS.index(n)) % 2 == 0 else ['new', 'main']
        for tag in order:
            r = json.loads(subprocess.run([sys.executable, '/home/claude/bench/proto/r88/paired.py', VER[tag], tag, n], capture_output=True, text=True, check=True, cwd='/tmp').stdout)
            r.update(pair=p, hour=n, ver=tag, load=os.getloadavg()[0]); out.write(json.dumps(r) + '\n'); out.flush()
