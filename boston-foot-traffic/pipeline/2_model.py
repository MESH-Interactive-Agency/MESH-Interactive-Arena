"""Estimate relative foot traffic for every Boston street.

People come from: subway gates, commuter rail, bus/trolley stops, homes, workplaces and
shops. Each origin sends walking trips to nearby destinations (gravity model with distance
decay) along the shortest walk, and each street adds up the trips that pass over it.
Usage: python 2_model.py <raw parquet dir> <site dir>
"""
import sys, json, csv, collections, re, math, time
import shapely.ops
import numpy as np, shapely, pyarrow.parquet as pq, os
from shapely.strtree import STRtree
from numba import njit, prange, get_num_threads
RAW,OUT=sys.argv[1:3]; HERE=os.path.dirname(os.path.abspath(__file__)); t0=time.time()
LAT0,LON0=42.32,-71.08; KX=111320*math.cos(math.radians(LAT0)); KY=111132
_e=lambda k,d:float(os.environ.get(k,d))   # overrides used only by 3_sensitivity.sh
DECAY,LIMIT=_e('DECAY',350),1200.  # metres: typical errand walk and longest walk modelled
W_TRANSIT,W_SHOPS,W_HOMES,W_JOBS=(_e(k,1) for k in('W_TRANSIT','W_SHOPS','W_HOMES','W_JOBS'))
HEAVY,MODERATE=95,82              # percentile cut-offs for red / yellow
WALK=dict(at_station=.5, home_trips=1.2, work_trips=.8, visit_chain=.5)
log=lambda *a:print(f'[{time.time()-t0:4.0f}s]',*a,flush=True)
def xy(g): return shapely.transform(g,lambda c:np.column_stack([(c[:,0]-LON0)*KX,(c[:,1]-LAT0)*KY]))
def ll(g): return shapely.transform(g,lambda c:np.column_stack([c[:,0]/KX+LON0,c[:,1]/KY+LAT0]))
def load(t,cols): return pq.read_table(f'{RAW}/{t}.parquet',columns=cols).to_pylist()
def geo(rows): return xy(shapely.from_wkb([r['geometry'] for r in rows]))
nm=lambda r:(r.get('names') or {}).get('primary') or ''

# ---------------------------------------------------------------- areas
div=load('division_area',['geometry','names','subtype','class']); dg=geo(div)
BOS=[g for d,g in zip(div,dg) if nm(d)=='Boston' and d['subtype']=='locality' and d['class']=='land'][0]
shapely.prepare(BOS); ZONE=BOS.simplify(20).buffer(LIMIT); shapely.prepare(ZONE)
hoods=[(nm(d),g) for d,g in zip(div,dg) if d['subtype']=='macrohood' and nm(d)!='Harbor Islands' and BOS.contains(g.representative_point())]

# ---------------------------------------------------------------- walk network
COST=dict(primary=.95,secondary=.95,tertiary=.97,residential=1,unclassified=1.05,living_street=.95,pedestrian=.85,
          footway=1.15,path=1.2,steps=1.25,trunk=1.3,service=1.4,cycleway=1.5)
seg=[s for s in load('segment',['geometry','names','subtype','class','subclass','connectors','road_flags']) if s['class'] in COST
     and s['subclass'] not in('sidewalk','crosswalk','cycle_crossing','driveway','parking_aisle','link')]
def tunnel(s): return any('is_tunnel' in (f['values'] or []) for f in s['road_flags'] or [])
CARS=re.compile(r'Storrow|Soldiers Field Road$|Expressway|Turnpike|Tunnel|Sumner T|Callahan')
seg=[s for s in seg if not CARS.search(nm(s)) and not(tunnel(s) and s['class'] not in('footway','steps','path'))]
sg=geo(seg); keep=shapely.intersects(ZONE,sg); seg=[s for s,k in zip(seg,keep) if k]; sg=sg[keep]
# unlabelled pavements that just run alongside a street would steal its trips, so drop them
FOOT={'footway','path','cycleway'}
road=np.array([s['class'] not in FOOT|{'steps','service'} for s in seg]); tr=STRtree(sg[road]); rg=sg[road]
def bearing(g):
    a,b=g.coords[0],g.coords[-1]; return math.atan2(b[1]-a[1],b[0]-a[0])
drop=np.zeros(len(seg),bool)
for i in np.flatnonzero([s['class'] in FOOT for s in seg]):
    m=sg[i].interpolate(.5,normalized=True); j=tr.query_nearest(m,max_distance=17)
    if len(j):
        r=rg[j[0]]; d=r.project(m); q,p=r.interpolate(max(d-8,0)),r.interpolate(min(d+8,r.length))
        drop[i]=abs(math.sin(bearing(sg[i])-math.atan2(p.y-q.y,p.x-q.x)))<.35
seg=[s for s,d in zip(seg,drop) if not d]; sg=sg[~drop]; log(len(seg),'walkable segments')
node={}; E=[]
for si,(s,g) in enumerate(zip(seg,sg)):
    cs=sorted({(c['at'],c['connector_id']) for c in s['connectors'] or []})
    for (a,u),(b,v) in zip(cs,cs[1:]):
        if u==v or b-a<1e-9: continue
        pc=shapely.ops.substring(g,a,b,normalized=True) if (a>0 or b<1) else g
        if pc.length<.05: continue
        for k,p in((u,pc.coords[0]),(v,pc.coords[-1])): node.setdefault(k,(len(node),p[0],p[1]))
        E.append((node[u][0],node[v][0],pc.length,si,pc))
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
N=len(node); eu=np.array([e[0] for e in E]); ev=np.array([e[1] for e in E])
_,lab=connected_components(coo_matrix((np.ones(len(E)),(eu,ev)),(N,N)),directed=False); big=np.bincount(lab).argmax()
E=[e for e in E if lab[e[0]]==big]; eu=np.array([e[0] for e in E]); ev=np.array([e[1] for e in E]); el=np.array([e[2] for e in E])
ec=np.array([e[2]*COST[seg[e[3]]['class']]*(1.1 if seg[e[3]]['subclass']=='alley' else 1) for e in E])
P=np.zeros((N,2)); 
for i,x,y in node.values(): P[i]=x,y
P[lab!=big]=1e9
from scipy.spatial import cKDTree
# only street nodes receive homes, shops and offices (not back alleys or park paths)
front=np.zeros(N,bool)
for e in E:
    if seg[e[3]]['class'] not in FOOT|{'steps','service'}: front[[e[0],e[1]]]=1
fi=np.flatnonzero(front); KD=cKDTree(P[fi]); log(N,'nodes',len(E),'edges')
prod,attr=np.zeros(N),np.zeros(N)
def put(pts,w,arr,k=2,r=160):
    d,i=KD.query(pts,k=k,distance_upper_bound=r); ok=np.isfinite(d); s=np.where(ok,1/(d+15),0); t=s.sum(1); g=t>0
    for c in range(k): np.add.at(arr,fi[i[g&ok[:,c],c]],(w*s[:,c]/np.where(g,t,1))[g&ok[:,c]])

# ---------------------------------------------------------------- shops and venues
VIS=dict(coffee_shop=350,cafe=250,bakery=250,fast_food_restaurant=350,grocery_store=900,supermarket=1500,convenience_store=350,pharmacy=400,
  department_store=1500,shopping_mall=5000,museum=1000,art_museum=1500,library=400,hotel=250,gym=200,movie_theater=500,stadium_arena=1500,
  college_university=300,hospital=300,theatre=300,music_venue=300,bank_or_credit_union=120,post_office=200,farmers_market=400)
GRP=dict(food_and_drink=180,shopping=110,lifestyle_services=40,arts_and_entertainment=120,cultural_and_historic=60,lodging=150,
  sports_and_recreation=40,education=40,health_care=20,community_and_government=30,travel_and_transportation=15,services_and_business=3)
pl=[r for r in load('place',['id','geometry','names','taxonomy','confidence','operating_status','sources','addresses','phones','websites','brand'])]
pg=geo(pl); inz=shapely.contains(ZONE,pg)
def visits(r):
    if r['operating_status']=='permanently_closed' or r['confidence']<.5 or not r['taxonomy']: return 0
    t=r['taxonomy']; w=VIS.get(t['primary'],GRP.get((t['hierarchy'] or [''])[0],0))
    src={s['dataset'] for s in r['sources']}-{'Overture','Overture-signals'}
    return w*(.3 if src=={'BrightQuery'} else 1)   # company-registry-only rows are often just a mailing address
pv=np.array([visits(r) if k else 0 for r,k in zip(pl,inz)]); pp=np.column_stack([shapely.get_x(pg),shapely.get_y(pg)])
pv=pv*W_SHOPS; put(pp[pv>0],pv[pv>0],attr); put(pp[pv>0],pv[pv>0]*WALK['visit_chain'],prod); log('visits/day',int(pv.sum()))

# ---------------------------------------------------------------- homes and workplaces from building volume
lu=[r for r in load('land_use',['geometry','subtype','class']) if r['class'] in('commercial','retail','industrial','university','college','hospital','school','residential','airport')]
lg=geo(lu); ok=[g.geom_type in('Polygon','MultiPolygon') for g in lg]; lu=[r for r,k in zip(lu,ok) if k]; lg=lg[ok]; LT=STRtree(lg)
bd=load('building',['geometry','height','num_floors','subtype','class']); bg=geo(bd); bc=shapely.centroid(bg); area=shapely.area(bg)
sel=(area>45)&shapely.contains(ZONE,bc); ix=np.flatnonzero(sel)
zone={}
for a,b in LT.query(bc[ix],predicate='within').T:
    c=lu[b]['class']
    if c!='residential' or a not in zone: zone[a]=c
biz=collections.Counter(STRtree(bg[ix]).query(pg[inz],predicate='within')[1])
HOME={'apartments','house','detached','semidetached_house','residential','dormitory','terrace','bungalow'}
NONE={'garage','garages','shed','roof','parking','shelter','greenhouse','storage_tank','service','church','boathouse','warehouse','hangar'}
res,job=np.zeros(len(ix)),np.zeros(len(ix))
for n,i in enumerate(ix):
    b=bd[i]; c=b['class']; h=b['height'] or 0; fl=b['num_floors'] or max(1,round(h/3.4)) if h or b['num_floors'] else 2
    fa=area[i]*fl*.8
    if c in NONE: continue
    z=zone.get(n)
    if c in HOME: res[n]=fa/50
    elif c in('retail','commercial','office','hotel','government','civic','public'): job[n]=fa/30
    elif c in('university','college','school','hospital') or z in('university','college','hospital','school'): job[n]=fa/40
    elif z=='industrial' or z=='airport': job[n]=fa/150
    elif z in('commercial','retail') or biz[n]>=8 and h>16: job[n]=fa/30
    elif biz[n]>=2: res[n]=fa*.7/50; job[n]=fa*.3/40
    else: res[n]=fa/50
bp=np.column_stack([shapely.get_x(bc[ix]),shapely.get_y(bc[ix])])
inb=shapely.contains(BOS,bc[ix]); log('residents in Boston ~',int(res[inb].sum()),' workers/students ~',int(job[inb].sum()))
RES_SCALE=675000/res[inb].sum(); res*=RES_SCALE; log('resident scale to census total',round(RES_SCALE,2))
res*=W_HOMES; job*=W_JOBS; put(bp,res*WALK['home_trips'],prod); put(bp,job*WALK['work_trips'],prod); put(bp,res*.7+job,attr)

# ---------------------------------------------------------------- transit
inf=[r for r in load('infrastructure',['geometry','names','subtype','class']) if r['class'] in('subway_station','railway_station','railway_halt')]
rid={r['station']:r for r in csv.DictReader(open(f'{HERE}/stations.csv'))}; st={}; lt={}
CR={'Newmarket','Uphams Corner','Four Corners/Geneva','Talbot Avenue','Morton Street','Blue Hill Avenue','Fairmount','Readville','Hyde Park','Roslindale Village','Bellevue','Highland','West Roxbury','Lansdowne','Boston Landing','Endicott','Dedham Corporate Center','Belmont','Waverley','Chelsea'}
for r,g in zip(inf,shapely.centroid(geo(inf))):
    if ZONE.contains(g): (st if nm(r) in rid or nm(r) in CR else lt).setdefault(nm(r),(g.x,g.y))
sr=list(csv.DictReader(open(f'{HERE}/stops.csv'))); sp=np.array([((float(r['lon'])-LON0)*KX,(float(r['lat'])-LAT0)*KY) for r in sr]); sw=np.array([float(r['riders']) for r in sr])
k=shapely.contains(ZONE,shapely.points(sp)); sp,sw=sp[k],sw[k]
# riders changing between bus and train at a station mostly never reach the street
sw[cKDTree(np.array([st[n] for n in st if n in rid])).query(sp)[0]<150]*=WALK['at_station']
missing=[k for k in rid if k not in st]; log('stations placed',len(st),'bus and trolley stops',len(sp),'riders',int(sw.sum()),'| outside area:',missing)
def station(p,w):
    i=fi[KD.query_ball_point(p,130)] if len(KD.query_ball_point(p,130)) else fi[[KD.query(p)[1]]]   # spread over street exits
    prod[i]+=W_TRANSIT*w/len(i)
for n,p in st.items():
    r=rid.get(n); station(p,2*float(r['weekday_entries'])+1.2*float(r['commuter_rail_boardings']) if r else 700)
put(sp,sw*W_TRANSIT,prod)
log('daily walking trips modelled',int(prod.sum()))

# ---------------------------------------------------------------- send trips along shortest walks
deg=np.bincount(np.r_[eu,ev],minlength=N); ptr=np.r_[0,np.cumsum(deg)]; o=np.argsort(np.r_[eu,ev],kind='stable')
nb=np.r_[ev,eu][o]; ne=np.tile(np.arange(len(E)),2)[o]; nc=np.r_[ec,ec][o]
@njit(parallel=True,cache=False)
def assign(src,ptr,nb,ne,nc,prod,attr,M,limit,decay):
    T=get_num_threads(); N=len(ptr)-1; F=np.zeros((T,M))
    for t in prange(T):
        dist=np.full(N,np.inf); par=np.full(N,-1); pe=np.full(N,-1); acc=np.zeros(N); done=np.zeros(N,np.bool_); order=np.empty(N,np.int64)
        for q in range(t,len(src),T):
            s=src[q]; n=0; dist[s]=0.; heap=[(0.,s)]; tot=0.; touched=[s]
            while heap:
                d,u=heapq.heappop(heap)
                if done[u]: continue
                done[u]=True; order[n]=u; n+=1
                if u!=s: acc[u]=attr[u]*math.exp(-d/decay); tot+=acc[u]
                for k in range(ptr[u],ptr[u+1]):
                    v=nb[k]; nd=d+nc[k]
                    if nd<limit and nd<dist[v]:
                        if dist[v]==np.inf: touched.append(v)
                        dist[v]=nd; par[v]=u; pe[v]=ne[k]; heapq.heappush(heap,(nd,v))
            if tot>0:
                sc=prod[s]/tot
                for a in range(n-1,0,-1):
                    u=order[a]; F[t,pe[u]]+=acc[u]*sc; acc[par[u]]+=acc[u]
            for v in touched: dist[v]=np.inf; par[v]=-1; pe[v]=-1; acc[v]=0.; done[v]=False
    return F
import heapq
F=assign(np.flatnonzero(prod>0),ptr,nb,ne,nc,prod,attr,len(E),LIMIT,DECAY).sum(0); log('trips assigned')

# ---------------------------------------------------------------- join pieces into blocks for display
name=[nm(seg[e[3]]) for e in E]; cls=[seg[e[3]]['class'] for e in E]
inc=collections.defaultdict(list)
for i in range(len(E)): inc[eu[i]].append(i); inc[ev[i]].append(i)
key=[(name[i],cls[i]) for i in range(len(E))]
thru=lambda n:len(inc[n])==2 and key[inc[n][0]]==key[inc[n][1]] and inc[n][0]!=inc[n][1]
used=np.zeros(len(E),bool); blocks=[]
for i in range(len(E)):
    if used[i]: continue
    used[i]=1; ch=[i]; ends=[eu[i],ev[i]]
    for side in(0,1):
        while thru(ends[side]):
            j=[k for k in inc[ends[side]] if k!=(ch[0] if side==0 else ch[-1])][0]
            if used[j]: break
            used[j]=1; ends[side]=ev[j] if eu[j]==ends[side] else eu[j]
            ch.insert(0,j) if side==0 else ch.append(j)
    blocks.append((ch,ends))
B=[]
for ch,ends in blocks:
    L=el[ch].sum(); g=shapely.line_merge(shapely.MultiLineString([E[i][4] for i in ch])) if len(ch)>1 else E[ch[0]][4]
    if g.geom_type!='LineString': 
        for i in ch: B.append(dict(g=E[i][4],n=name[i],c=cls[i],f=F[i],L=el[i],e=(eu[i],ev[i])))
        continue
    B.append(dict(g=g,n=name[ch[0]],c=cls[ch[0]],f=float((F[ch]*el[ch]).sum()/L),L=L,e=tuple(ends)))
mid=np.array([b['g'].interpolate(.5,normalized=True) for b in B]); bosin=shapely.contains(BOS,mid)
# both sides of a divided avenue, and short pieces of one block, share the busier side's level
T=STRtree([b['g'] for b in B]); f0=np.array([b['f'] for b in B]); f=f0.copy()
for a,b in T.query(mid,predicate='dwithin',distance=38).T:
    if B[a]['n'] and B[a]['n']==B[b]['n'] and B[b]['L']>=20: f[a]=max(f[a],f0[b])
show=np.flatnonzero(bosin&np.array([not(b['c'] in('service','cycleway','steps') and not b['n']) and not(b['c'] in FOOT and not b['n'] and b['L']<25) for b in B]))
L=np.array([b['L'] for b in B]); o=show[np.argsort(f[show])]; pct=np.zeros(len(B)); pct[o]=100*(np.cumsum(L[o])-L[o]/2)/L[o].sum()
log(len(show),'Boston blocks; red',(pct[show]>=HEAVY).sum(),'yellow',((pct[show]>=MODERATE)&(pct[show]<HEAVY)).sum())
hoodof=lambda p:next((n for n,g in hoods if g.contains(p)),'') or (min(hoods,key=lambda h:h[1].distance(p))[0])

# ---------------------------------------------------------------- intersections
if os.environ.get('NODES'):   # people passing every junction, for 4_check_counts.py
    thr=np.bincount(np.r_[eu,ev],np.r_[F,F],N)/2; at=collections.defaultdict(set)
    for i in range(len(E)):
        if name[i]: at[eu[i]].add(name[i]); at[ev[i]].add(name[i])
    json.dump([[round(P[n][0]/KX+LON0,6),round(P[n][1]/KY+LAT0,6),round(thr[n],1),sorted(v)] for n,v in at.items() if len(inc[n])>2],open(os.environ['NODES'],'w'))
nd=collections.defaultdict(list)
for i in show:
    for n in set(B[i]['e']): nd[n].append(i)
X=[]
for n,bs in nd.items():
    names=collections.defaultdict(float)
    for i in bs:
        if B[i]['n'] and B[i]['c'] not in FOOT|{'steps','service'}: names[B[i]['n']]=max(names[B[i]['n']],f[i])
    if len(names)<2: continue
    top=sorted(names,key=names.get,reverse=True)[:2]; X.append((sum(names[k] for k in top)/2,n,tuple(top)))
X.sort(reverse=True); picks=[]; per=collections.Counter()   # the 40 busiest citywide, and at least 3 in every neighborhood
for v,n,s in X:
    h=hoodof(shapely.Point(P[n]))
    if len(picks)>=40 and per[h]>=3: continue
    if all(np.hypot(*(P[n]-P[m]))>70 and set(s)!=set(q) for _,m,q in picks): picks.append((v,n,s)); per[h]+=1
c2=lambda x,y:[round(x/KX+LON0,5),round(y/KY+LAT0,5)]
inter=[dict(r=i+1,s=list(s),h=hoodof(shapely.Point(P[n])),p=c2(*P[n])) for i,(v,n,s) in enumerate(picks)]

# ---------------------------------------------------------------- businesses
SUF=dict(st='street',ave='avenue',av='avenue',rd='road',blvd='boulevard',pkwy='parkway',hwy='highway',sq='square',pl='place',dr='drive',ter='terrace',e='east',w='west',n='north',s='south',ln='lane',pk='park',mt='mount',saint='st.')
def norm(s):
    s=re.split(r'\b(ste|suite|fl|floor|unit|apt|pmb|#)\b|#|,',s.lower())[0]
    w=[SUF.get(x,x) for x in re.sub(r"[^a-z0-9 ]",'',s).split()]
    return ' '.join(w[1:] if w and re.match(r'\d',w[0]) else w)
cur=json.load(open(f'{HERE}/curated_businesses.json')); byid={r['id']:(r,g) for r,g in zip(pl,pg) if r['id'] in cur}
stre=np.array([i for i in show if B[i]['n'] and B[i]['c'] not in FOOT|{'steps'}]); ST=STRtree([B[i]['g'] for i in stre]); biz=[]; far=[]; SG=collections.defaultdict(list)
for i in stre: SG[norm(B[i]['n'])].append(B[i]['g'])
SG={k:shapely.MultiLineString(v) for k,v in SG.items()}
CHAIN=re.compile(r"ups store|fedex|staples|postnet|sir speedy|minuteman|alphagraphics|allegra|dhl|abc imaging|arc document|anton's|lapels|dependable|sarni",re.I)
for k,m in cur.items():
    if k not in byid: print('gone from release:',m['name']); continue
    r,g=byid[k]; g=xy(shapely.Point(m['at'])) if 'at' in m else g   # 'at': hand-corrected position
    a=(r['addresses'] or [{}])[0]; ad=a.get('freeform') or ''; want=norm(ad)
    near=stre[ST.query(g,predicate='dwithin',distance=160)]; same=[i for i in near if want and norm(B[i]['n'])==want]
    if same: i=min(same,key=lambda i:B[i]['g'].distance(g))
    elif len(near): i=min(near,key=lambda i:B[i]['g'].distance(g))
    else: far.append(m['name']); continue
    # the address names a street that exists, but well away from the pin: don't trust the position
    off=not same and want in SG and SG[want].distance(g)>300
    if off: print('pin far from its address:',m['name'],'|',ad)
    src={s['dataset'] for s in r['sources']}-{'Overture','Overture-signals'}
    ad=re.sub(r'\s+',' ',ad.title() if ad.isupper() else ad).strip(); ad=re.sub(r"(\d)(St|Nd|Rd|Th)\b",lambda z:z[1]+z[2].lower(),ad)
    biz.append(dict(n=m['name'],c=m['cats'],a=ad,h=hoodof(g),p=c2(g.x,g.y),t=round(float(pct[i]),1),s=B[i]['n'],ph=(r['phones'] or [''])[0],w=(r['websites'] or [''])[0],
      ch=int(bool(CHAIN.search(m['name']))),v=int(off or r['operating_status']!='open' and r['confidence']<.8 or src=={'BrightQuery'} or r['confidence']<.6 or not ad),m=int(bool(same))))
log(len(biz),'businesses; street matched by address',sum(b['m'] for b in biz),'| dropped, no street nearby:',far)
for b in biz: b.pop('m')

# ---------------------------------------------------------------- write
def enc(g,tol): return [[round(x,5),round(y,5)] for x,y in ll(shapely.simplify(g,tol)).coords]
def dump(fn,rows):
    with open(f'{OUT}/{fn}','w') as fh: fh.write('[\n'+',\n'.join(json.dumps(r,separators=(',',':'),ensure_ascii=False) for r in rows)+'\n]\n')
RANK=dict(trunk=1,primary=1,secondary=2,tertiary=3,pedestrian=3)
dump('streets.json',[[round(float(pct[i]),1),RANK.get(B[i]['c'],5 if B[i]['c'] in FOOT|{'steps','service'} else 4),B[i]['n'],[v for p in enc(B[i]['g'],2) for v in p]] for i in show])
dump('intersections.json',inter); dump('businesses.json',sorted(biz,key=lambda b:-b['t']))
box=shapely.box(*BOS.bounds).buffer(2500); base=[]
wr=load('water',['geometry','subtype','class']); 
for kind,rows in(('w',wr),('g',[r for r in load('land_use',['geometry','subtype','class']) if r['class'] in('park','cemetery','golf_course','nature_reserve')])):
    gs=geo(rows); gs=[g for g in gs if g.geom_type in('Polygon','MultiPolygon') and g.intersects(box)]
    u=shapely.simplify(shapely.intersection(shapely.union_all(shapely.make_valid(gs)),box),7 if kind=='w' else 9)
    for p in shapely.get_parts(u):
        if p.geom_type=='Polygon' and p.area>4000: base.append([kind,[[v for q in enc(r,0) for v in q] for r in [p.exterior,*[h for h in p.interiors if shapely.Polygon(h).area>4000]]]])
base+= [['b',[[v for q in enc(r,0) for v in q] for r in [p.simplify(12).exterior]]] for p in shapely.get_parts(BOS) if p.area>2e4]
dump('basemap.json',base)
lab=[['h',n,*c2(*g.representative_point().coords[0])] for n,g in hoods]+[['t',n.replace(' Station','') if n not in('South Station','North Station') else n,*c2(*p)] for n,p in {**st,**lt}.items() if n and BOS.contains(shapely.Point(p))]
dump('labels.json',lab); log('done')
