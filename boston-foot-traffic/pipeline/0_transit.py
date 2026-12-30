"""Turn MBTA open data into weekday street-level riders per stop (boardings + alightings).
Usage: python 0_transit.py <bus.zip> <rail.csv> <MBTA_GTFS.zip>  -> writes stops.csv beside this file
  bus.zip  https://www.arcgis.com/sharing/rest/content/items/8daf4a33925a4df59183f860826d29ee/data
  rail.csv https://www.arcgis.com/sharing/rest/content/items/6494749a29c648018820d0e49636205c/data
  GTFS     https://cdn.mbta.com/MBTA_GTFS.zip
"""
import sys, zipfile, os, pandas as pd
z=zipfile.ZipFile(sys.argv[1]); f=max((n for n in z.namelist() if 'Fall' in n and n.endswith('.csv')))
b=pd.read_csv(z.open(f),dtype=str,usecols=['GTFS stop_id','Day Type','Boardings','Alightings'])
b=b[b['Day Type']=='Wkdy']; num=lambda s:pd.to_numeric(s.str.replace(',',''),errors='coerce').fillna(0)
b=(num(b.Boardings)+num(b.Alightings)).groupby(b['GTFS stop_id']).sum()
r=pd.read_csv(sys.argv[2],dtype=str); r=r[(r.day_type_name=='Weekday')&(r['mode']=='Light Rail')]
r=(num(r.average_ons)+num(r.average_offs)).groupby(r.parent_station).sum()
s=pd.read_csv(zipfile.ZipFile(sys.argv[3]).open('stops.txt'),dtype=str).set_index('stop_id')
gated=set(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'gated_ids.txt')).read().split())
rows=[(k,'bus',v) for k,v in b.items()]+[(k,'trolley',v) for k,v in r.items() if k not in gated]
lost=sum(v for k,_,v in rows if k not in s.index or pd.isna(s.stop_lat.get(k))); print(f,'riders at stops no longer in schedule',round(lost),'of',round(sum(v for *_,v in rows)))
o=pd.DataFrame([(k,m,s.stop_name[k],s.stop_lat[k],s.stop_lon[k],round(v)) for k,m,v in rows if k in s.index and pd.notna(s.stop_lat[k]) and v>=1],columns='id mode name lat lon riders'.split())
o.to_csv(os.path.join(os.path.dirname(os.path.abspath(__file__)),'stops.csv'),index=False); print(o.groupby('mode').riders.agg(['size','sum'])); print(o.sort_values('riders',ascending=False).head(12).to_string())
