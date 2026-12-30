"""Pull Boston-area rows of Overture layers straight from the public S3 bucket (no catalog service)."""
import sys, time
from concurrent.futures import ThreadPoolExecutor
import pyarrow as pa, pyarrow.parquet as pq, pyarrow.compute as pc, pyarrow.fs as fs
REL='2026-12-16.0'; BB=(-71.195,42.225,-70.98,42.405)
t,theme,out=sys.argv[1:4]; t0=time.time()
s3=fs.S3FileSystem(anonymous=True,region='us-west-2',connect_timeout=20,request_timeout=60)
files=[f.path for f in s3.get_file_info(fs.FileSelector(f'overturemaps-us-west-2/release/{REL}/theme={theme}/type={t}')) if f.path.endswith('.parquet')]
def one(p):
    f=pq.ParquetFile(s3.open_input_file(p)); m=f.metadata; res=[]
    ix={m.row_group(0).column(i).path_in_schema:i for i in range(m.num_columns)}
    keep=[]
    for g in range(m.num_row_groups):
        r=m.row_group(g); s=lambda c:r.column(ix['bbox.'+c]).statistics
        a=[s(c) for c in('xmin','xmax','ymin','ymax')]
        if None in a or (a[0].min<=BB[2] and a[1].max>=BB[0] and a[2].min<=BB[3] and a[3].max>=BB[1]): keep.append(g)
    for g in keep:
        tb=f.read_row_group(g); b=tb['bbox'].combine_chunks()
        q=lambda c:pc.struct_field(b,c)
        k=pc.and_(pc.and_(pc.less_equal(q('xmin'),BB[2]),pc.greater_equal(q('xmax'),BB[0])),pc.and_(pc.less_equal(q('ymin'),BB[3]),pc.greater_equal(q('ymax'),BB[1])))
        res.append(tb.filter(k))
    return res
with ThreadPoolExecutor(24) as ex: parts=[x for r in ex.map(one,files) for x in r if x.num_rows]
tb=pa.concat_tables(parts,promote_options='permissive'); pq.write_table(tb,out)
print(t,len(files),'files',tb.num_rows,'rows',round(time.time()-t0),'s')
