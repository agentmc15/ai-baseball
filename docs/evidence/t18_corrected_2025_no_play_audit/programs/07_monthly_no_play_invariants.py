import json
from pathlib import Path
from collections import Counter,defaultdict
import pyarrow.parquet as pq
root=Path('var/mlb-platform');w=json.loads((root/'training/annual/milb/2025/manifest.json').read_bytes())
def check(c,m):
 if not c:raise AssertionError(m)
out=[]
for b in w['monthly_source_manifests']:
 m=json.loads((root/b['manifest_path']).read_bytes()); arts={x.get('table'):root/x['path'] for x in m['artifacts'] if x.get('table')}
 def rows(name):
  t=pq.read_table(arts[name]);return [] if t.column_names==['_empty'] else t.to_pylist()
 g=rows('game');tg=rows('team_game');bat=rows('player_game_batting');pit=rows('player_game_pitching');pop=rows('population');nids={x['game_id'] for x in g if x['is_no_play']};nraw={x['raw_artifact'] for x in g if x['is_no_play']};by=defaultdict(list)
 for x in tg:
  if x['game_id'] in nids:by[x['game_id']].append(x)
 check(all(len(v)==2 and all(x['outcome_complete'] is False for x in v) for v in by.values()),f'month {b["month"]} no-play team')
 check(not any(x['game_id'] in nids for x in bat+pit),f'month {b["month"]} player no-play')
 popn=sum(x.get('raw_artifact') in nraw for r in pop for x in r.get('observations',[]) if x.get('population_source')=='game_result');check(popn==0,f'month {b["month"]} population no-play')
 out.append({'month':b['month'],'games':len(g),'no_play':len(nids),'player_no_play':0,'population_no_play':popn})
print(json.dumps({'result':'PASS','months':out,'totals':{'games':sum(x['games'] for x in out),'no_play':sum(x['no_play'] for x in out)}},indent=2))
