from pathlib import Path
from dataclasses import asdict
from collections import Counter
from calendar import monthrange
import hashlib, json
import pyarrow.parquet as pq
from baseball_core.storage import ImmutableRawStore

repo=Path('.').resolve(); root=repo/'var/mlb-platform'
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()
def enc(v): return (json.dumps(v,sort_keys=True,separators=(',',':'),default=str)+'\n').encode()
def check(c,msg):
    if not c: raise AssertionError(msg)
def load_bound(rel, expected):
    p=root/rel; check(p.is_file(),f'missing {rel}'); check(sha(p)==expected,f'hash {rel}'); return json.loads(p.read_bytes())
def check_artifacts(m,label):
    counts={}
    for a in m.get('artifacts',[]):
        p=root/a['path']; check(p.is_file(),f'{label}: missing artifact {a["path"]}')
        check(sha(p)==a['sha256'],f'{label}: artifact hash {a["path"]}')
        if p.suffix=='.parquet': n=pq.ParquetFile(p).metadata.num_rows
        else:
            v=json.loads(p.read_bytes()); n=len(v) if isinstance(v,(list,dict)) else None
        if a.get('row_count') is not None: check(n==a['row_count'],f'{label}: rows {a["path"]} {n} != {a["row_count"]}')
        counts[a.get('table') or p.name]=n
    return counts
def check_ingest_digests(m,label):
    lineages=m.get('source_lineages',[])
    check(lineages==sorted(lineages,key=lambda r:r['metadata_path']),f'{label}: unsorted lineages')
    check(len({r['metadata_path'] for r in lineages})==len(lineages),f'{label}: duplicate lineage path')
    check(hashlib.sha256(enc(lineages)).hexdigest()==m['source_lineage_sha256'],f'{label}: lineage digest')
    scope={**m['request_scope'],'identity_inputs':[{k:v for k,v in r.items() if k!='path'} for r in m['request_scope']['identity_inputs']]}
    check(hashlib.sha256(enc(scope)).hexdigest()==m['scope_sha256'],f'{label}: scope digest')

wrapper_path=root/'training/annual/milb/2025/manifest.json'; wrapper=json.loads(wrapper_path.read_bytes())
check(sha(wrapper_path)=='a9a071ed088bdc65b9da7409d673da4cb6dd7f28ab76774bab3fe3c9f84264a1','wrapper pin')
check(wrapper['state']=='observed' and wrapper['gaps']==[],'wrapper state/gaps')
full=load_bound(wrapper['full_season_snapshot']['manifest_path'],wrapper['full_season_snapshot']['manifest_sha256'])
check(wrapper['full_season_snapshot']['snapshot_id']==full['snapshot_id']=='milb-2025-2025-bd9cb1795fc2cec1','full id')
check(sha(root/wrapper['full_season_snapshot']['acquisition_record_path'])==wrapper['full_season_snapshot']['acquisition_record_sha256'],'annual record hash')
annual=json.loads((root/wrapper['full_season_snapshot']['acquisition_record_path']).read_bytes())
check(annual['manifest_path']==wrapper['full_season_snapshot']['manifest_path'] and annual['manifest_sha256']==wrapper['full_season_snapshot']['manifest_sha256'] and annual['snapshot_id']==full['snapshot_id'],'annual record binding')
check(annual['exit_code']==0 and annual['outcome']=='acquired' and annual['source_complete'] is True and '--offline' in annual['command'],'annual record state')
check(wrapper['artifacts']==full['artifacts'],'wrapper artifact binding')
full_counts=check_artifacts(full,'full'); check_ingest_digests(full,'full')
for b in wrapper['producing_code']: check(sha(repo/b['path'])==b['sha256'],f'code binding {b["path"]}')
check(sha(repo/wrapper['identity_mapping']['path'])==wrapper['identity_mapping']['sha256'],'identity mapping')
idb=wrapper['identity_manifests'][0]; identity=load_bound(idb['manifest_path'],idb['sha256']); id_counts=check_artifacts(identity,'identity')
check(identity['provenance']=='real' and identity['target_season']==2025 and identity['observed_mlb_organizations']==30,'identity state')
check(len(wrapper['monthly_acquisition_records'])==len(wrapper['monthly_source_manifests'])==len(wrapper['monthly_snapshot_ids'])==len(wrapper['monthly_manifest_sha256s'])==12,'monthly cardinality')
lineage_union={}
def add_lineages(rows,label):
    for x in rows:
        p=x['metadata_path']; prior=lineage_union.get(p); check(prior is None or prior==x,f'conflicting lineage {p} via {label}'); lineage_union[p]=x
add_lineages(full['source_lineages'],'full')
monthly_summary=[]; monthly_schedule={}; pending_total=0
for month in range(1,13):
    rb=wrapper['monthly_acquisition_records'][month-1]; sb=wrapper['monthly_source_manifests'][month-1]
    check(rb['month']==sb['month']==month,'month order')
    rp=root/rb['record_path']; check(sha(rp)==rb['record_sha256'],f'month {month} record hash')
    rec=json.loads(rp.read_bytes()); check(rec['manifest_path']==sb['manifest_path'] and rec['manifest_sha256']==sb['manifest_sha256'],'monthly source/record binding')
    check(rec['snapshot_id']==wrapper['monthly_snapshot_ids'][month-1] and rec['manifest_sha256']==wrapper['monthly_manifest_sha256s'][month-1],'monthly arrays binding')
    mm=load_bound(sb['manifest_path'],sb['manifest_sha256']); check(mm['snapshot_id']==rec['snapshot_id'],'monthly manifest id')
    check_artifacts(mm,f'month-{month:02d}'); check_ingest_digests(mm,f'month-{month:02d}')
    start=f'2025-{month:02d}-01'; end=f'2025-{month:02d}-{monthrange(2025,month)[1]:02d}'
    sc=mm['request_scope']; check(sc['seasons']==[2025] and sc['start_date']==start and sc['end_date']==end and sc['cutoff']=='2025-12-31' and sc['sport_ids']==[11,12,13,14,16],'monthly scope')
    windows={(x['start_date'],x['end_date'],x['sport_id']) for x in mm['schedule_windows']}; check(windows=={(start,end,s) for s in [11,12,13,14,16]},f'monthly windows {month}')
    pend=mm['lifecycle_pending']; pending_total+=len(pend)
    check(len(pend)==mm['lifecycle_pending_count']==rb['lifecycle_pending_count']==len(sb['lifecycle_pending']) and pend==sb['lifecycle_pending'] and pend==rec['lifecycle_pending'],'monthly pending')
    if pend: check(mm['completeness_status']=='incomplete' and rec['outcome']=='acquired_pending_lifecycle' and rec['source_complete'] is False,'pending labels')
    else: check(mm['completeness_status']=='complete' and rec['outcome']=='acquired' and rec['source_complete'] is True,'complete labels')
    add_lineages(mm['source_lineages'],f'month-{month:02d}')
    for x in mm['source_lineages']:
        if x['kind']=='schedule': monthly_schedule[x['metadata_path']]=x
    monthly_summary.append({'month':month,'snapshot_id':mm['snapshot_id'],'lineages':len(mm['source_lineages']),'pending':len(pend),'state':mm['completeness_status']})
full_schedule={x['metadata_path']:x for x in full['source_lineages'] if x['kind']=='schedule'}
check(monthly_schedule==full_schedule,'full schedule lineage does not exactly bind monthly schedule union')
check({(x['start_date'],x['end_date'],x['sport_id']) for x in full['schedule_windows']}=={(f'2025-{m:02d}-01',f'2025-{m:02d}-{monthrange(2025,m)[1]:02d}',s) for m in range(1,13) for s in [11,12,13,14,16]},'full windows')
add_lineages(identity['raw_artifacts'],'identity')
store=ImmutableRawStore(root); raw_kind=Counter(); raw_bytes=0
fields=('source_id','payload_sha256','payload_path','metadata_path','retrieved_at','source_revision','byte_count','content_type','request_url')
for i,(path,decl) in enumerate(sorted(lineage_union.items()),1):
    art=store.load(path); actual=asdict(art)
    for k in fields: check(actual[k]==decl[k],f'raw field {k} {path}')
    raw_kind[decl.get('kind','identity')]+=1; raw_bytes+=art.byte_count
    if i%1000==0: print(f'raw_verified={i}',flush=True)
print(json.dumps({'result':'PASS','wrapper_sha256':sha(wrapper_path),'full_manifest_sha256':sha(root/wrapper['full_season_snapshot']['manifest_path']),'full_counts':full['counts'],'full_artifacts':full_counts,'identity_manifest_sha256':sha(root/idb['manifest_path']),'identity_artifacts':id_counts,'monthly':monthly_summary,'monthly_schedule_lineages':len(monthly_schedule),'monthly_pending_total':pending_total,'raw_unique':len(lineage_union),'raw_kinds':dict(raw_kind),'raw_uncompressed_bytes':raw_bytes,'full_source_lineages':len(full['source_lineages']),'full_source_kinds':dict(Counter(x['kind'] for x in full['source_lineages']))},indent=2,sort_keys=True))
