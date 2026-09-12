from pathlib import Path
from collections import Counter
import pyarrow.parquet as pq,json
base=Path('var/mlb-platform/milb/snapshots'); old=base/'milb-2025-2025-7739fa586423c8a2'; new=base/'milb-2025-2025-bd9cb1795fc2cec1'
def read(b,n):return pq.read_table(b/f'{n}.parquet').to_pylist()
def idx(rs):return {(r['person_id'],r['team_id'],r['season']):r for r in rs}
games=read(old,'game'); no_play_raw={r['raw_artifact']:r['game_id'] for r in games if r['is_no_play']}; played_raw={r['raw_artifact']:r['game_id'] for r in games if r['is_complete']}
o=idx(read(old,'population'));n=idx(read(new,'population')); remkeys=o.keys()-n.keys(); addkeys=n.keys()-o.keys(); common=o.keys()&n.keys()
def canon(x):return json.dumps(x,sort_keys=True,separators=(',',':'),default=str)
removed_obs=[];added_obs=[];removed_lin=[];added_lin=[];scalar=Counter(); changed=0
for k in common:
 if o[k]==n[k]:continue
 changed+=1
 for f in o[k].keys()|n[k].keys():
  if o[k].get(f)==n[k].get(f):continue
  a,b=o[k].get(f),n[k].get(f)
  if f in {'observations','source_lineages','status_evidence','eligibility_evidence'}:
   aa={canon(x):x for x in a};bb={canon(x):x for x in b}
   if f=='observations':removed_obs += [aa[x] for x in aa.keys()-bb.keys()]; added_obs += [bb[x] for x in bb.keys()-aa.keys()]
   elif f=='source_lineages':removed_lin += [aa[x] for x in aa.keys()-bb.keys()];added_lin += [bb[x] for x in bb.keys()-aa.keys()]
   else:scalar[f+'_removed']+=len(aa.keys()-bb.keys());scalar[f+'_added']+=len(bb.keys()-aa.keys())
  else:scalar[f]+=1
removed_rows=[o[k] for k in remkeys]
all_removed_row_obs=[x for r in removed_rows for x in r['observations']]
all_removed_row_lin=[x for r in removed_rows for x in r['source_lineages']]
all_obs=removed_obs+all_removed_row_obs; all_lin=removed_lin+all_removed_row_lin
print(json.dumps({
 'old_rows':len(o),'new_rows':len(n),'removed_rows':len(remkeys),'added_rows':len(addkeys),'changed_rows':changed,
 'scalar_changes':dict(scalar),'removed_observations':len(all_obs),'added_observations':len(added_obs),
 'removed_lineages':len(all_lin),'added_lineages':len(added_lin),
 'removed_obs_sources':dict(Counter(x.get('population_source') for x in all_obs)),
 'removed_obs_no_play':sum(x.get('raw_artifact') in no_play_raw for x in all_obs),
 'removed_obs_played':sum(x.get('raw_artifact') in played_raw for x in all_obs),
 'removed_lin_no_play':sum(x in no_play_raw for x in all_lin),'removed_lin_played':sum(x in played_raw for x in all_lin),
 'unique_removed_raw':len(set(all_lin)),'unique_no_play_raw':len(no_play_raw),'no_play_raw_exact':set(all_lin)==set(no_play_raw),
 'new_no_play_lineages':sum(any(x in no_play_raw for x in r['source_lineages']) for r in n.values()),
 'new_no_play_observations':sum(sum(x.get('raw_artifact') in no_play_raw for x in r['observations']) for r in n.values()),
 'removed_row_summary':[{'key':k,'population_sources':o[k]['population_sources'],'observations':len(o[k]['observations']),'all_no_play':all(x.get('raw_artifact') in no_play_raw for x in o[k]['observations']),'raw_games':[no_play_raw.get(x) for x in o[k]['source_lineages']]} for k in sorted(remkeys)]
},indent=2,sort_keys=True))
