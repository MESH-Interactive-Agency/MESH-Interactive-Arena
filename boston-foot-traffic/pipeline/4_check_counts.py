"""Compare the finished map with pedestrians the City of Boston actually counted.
Usage: python 4_check_counts.py <nodes.json> <site dir>
  nodes.json is written by: NODES=nodes.json python 2_model.py <raw> <site>
  city_counts.csv holds pedestrians crossing at each junction, from the city's turning
  movement counts (scerisecm.boston.gov, Traffic Counts, data type TMC).
"""
import csv, json, os, sys, numpy as np
from scipy.stats import spearmanr
rows=list(csv.DictReader(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'city_counts.csv'))))
nodes=json.load(open(sys.argv[1])); streets=json.load(open(f'{sys.argv[2]}/streets.json'))
KX,KY=82300,111132; NX=np.array([n[:2] for n in nodes]); V=np.array([n[2] for n in nodes])
seg=np.array([[*s[3][i:i+4],s[0]] for s in streets for i in range(0,len(s[3])-3,2)])
def tier(x,y):   # busiest block touching the junction
    ax,ay,bx,by=(seg[:,0]-x)*KX,(seg[:,1]-y)*KY,(seg[:,2]-x)*KX,(seg[:,3]-y)*KY; dx,dy=bx-ax,by-ay
    t=np.clip(-(ax*dx+ay*dy)/np.maximum(dx*dx+dy*dy,1e-9),0,1); d=np.hypot(ax+t*dx,ay+t*dy); m=seg[d<20,4]
    return None if not len(m) else 'red' if m.max()>=95 else 'yellow' if m.max()>=82 else 'green'
C,M,T,A=[],[],[],[]
for r in rows:
    x,y=float(r['lon']),float(r['lat']); d=np.hypot((NX[:,0]-x)*KX,(NX[:,1]-y)*KY); k=d<max(35,d.min()+1)
    C.append(float(r['pedestrians'])/float(r['hours'])); M.append(V[k].max()); T.append(tier(x,y)); A.append(r['area'])
C,M,T,A=map(np.array,(C,M,T,A)); say=lambda n,k:print(f'{n:28}{k.sum():4} junctions  rank correlation {spearmanr(C[k],M[k])[0]:.2f}')
say('All',np.ones(len(C),bool))
for a in sorted(set(A)):
    if (A==a).sum()>=8: say(a,A==a)
print('\nPedestrians counted per hour, 7am-7pm, by map colour')
for t in('red','yellow','green'):
    c=C[T==t]
    if len(c): print(f'  {t:7}{len(c):4} junctions  median {np.median(c):6.0f}   middle half {np.percentile(c,25):.0f}-{np.percentile(c,75):.0f}')
i,j=np.triu_indices(len(C),1); far=np.maximum(C[i],C[j])>=2*np.minimum(C[i],C[j])
print(f'\nWhere one junction was counted at least twice as busy as another, the map orders them correctly {np.mean((C[i]>C[j])[far]==(M[i]>M[j])[far]):.0%} of the time')
