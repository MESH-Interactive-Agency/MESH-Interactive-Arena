#!/bin/bash
# Re-run the model with very different assumptions and see how much the picture moves.
# Usage: ./3_sensitivity.sh <raw dir> <site dir> <scratch dir>
cd "$(dirname "$0")"; export NUMBA_NUM_THREADS=1
run(){ n=$1; shift; mkdir -p "$O/$n"; env "$@" python 2_model.py "$R" "$O/$n" >"$O/$n/log" 2>&1 || echo "$n failed"; }
R=$1; O=$3
run short_walks DECAY=200 & run long_walks DECAY=600 & run half_transit W_TRANSIT=.5 & run double_transit W_TRANSIT=2 & wait
run half_shops W_SHOPS=.5 & run double_shops W_SHOPS=2 & run half_homes W_HOMES=.5 & run half_jobs W_JOBS=.5 & wait
python - "$2" "$O" <<'P'
import json,sys,os
from scipy.stats import spearmanr
tier=lambda t:2 if t>=95 else 1 if t>=82 else 0
L=lambda d,f:json.load(open(f'{d}/{f}.json'))
s0=[r[0] for r in L(sys.argv[1],'streets')]; b0=[(r['n'],r['a'],r['t']) for r in L(sys.argv[1],'businesses')]
print(f"{'scenario':16}{'rank corr':>10}{'red kept':>10}{'shops same tier':>17}{'jumped 2 tiers':>16}")
for n in sorted(os.listdir(sys.argv[2])):
    s=[r[0] for r in L(f'{sys.argv[2]}/{n}','streets')]; b={(r['n'],r['a']):r['t'] for r in L(f'{sys.argv[2]}/{n}','businesses')}
    red=[i for i,v in enumerate(s0) if v>=95]; d=[abs(tier(b[x[:2]])-tier(x[2])) for x in b0]
    print(f"{n:16}{spearmanr(s0,s)[0]:10.3f}{sum(s[i]>=95 for i in red)/len(red):10.0%}{d.count(0)/len(d):17.0%}{d.count(2):16}")
P
