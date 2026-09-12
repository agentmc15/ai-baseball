from pathlib import Path
from collections import Counter
from datetime import date
import hashlib,json
import pyarrow.parquet as pq
from baseball_core.storage import ImmutableRawStore
from milb_engine.statsapi_milb import schedule_games,resolve_schedule_lifecycles,normalize_game
root=Path('var/mlb-platform');snap=root/'milb/snapshots/milb-2025-2025-bd9cb1795fc2cec1';m=json.loads((snap/'manifest.json').read_bytes());store=ImmutableRawStore(root)
def check(c,x):
 if not c:raise AssertionError(x)
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
variants=[]
for ref in m['source_lineages']:
 if ref['kind']!='schedule':continue
 s=ref['request_scope'];payload=store.read(store.load(ref['metadata_path']))
 for row in schedule_games(payload,expected_start=date.fromisoformat(s['start_date']),expected_end=date.fromisoformat(s['end_date']),sport_id=s['sport_id']):variants.append((row,ref))
resolution=resolve_schedule_lifecycles(variants,requested_end=date(2025,12,31),outcome_cutoff=date(2025,12,31));stored_lifecycle=json.loads((snap/'lifecycle.json').read_bytes());check(list(resolution.evidence)==stored_lifecycle,'lifecycle evidence replay differs');check(resolution.pending==(),'annual lifecycle still pending')
games=pq.read_table(snap/'game.parquet').to_pylist();gby={int(x['source_game_id']):x for x in games};check({x.game['gamePk'] for x in resolution.selected}==set(gby),'selected schedule/game set mismatch')
wrapper=json.loads((root/'training/annual/milb/2025/manifest.json').read_bytes());monthly=[]
for b in wrapper['monthly_source_manifests']:monthly.extend({'month':b['month'],**x} for x in b['lifecycle_pending'])
expected=[{**x,'resolution':{'state':'annual_final','game_id':f"game:mlb_statsapi:{x['game_pk']}"}} for x in sorted(monthly,key=lambda r:(r['game_pk'],r['month']))];check(wrapper['pending_resolution']==expected,'wrapper pending reconciliation');check(len(monthly)==len({x['game_pk'] for x in monthly})==81,'monthly pending cardinality');check(all(gby[x['game_pk']]['is_complete'] or gby[x['game_pk']]['is_no_play'] for x in monthly),'monthly pending did not resolve terminally')
selected={x.game['gamePk']:x for x in resolution.selected};teams=pq.read_table(snap/'team.parquet').to_pylist();team_index={x['source_team_id']:x for x in teams};stored_tg=pq.read_table(snap/'team_game.parquet').to_pylist();tgby={}
for x in stored_tg:tgby.setdefault(x['game_id'],[]).append(x)
lineage={x['metadata_path']:x for x in m['source_lineages']};no_play=[x for x in games if x['is_no_play']];shells=Counter();player_objects=0;source_ref_counts=Counter();matched_variants=Counter()
for g in no_play:
 pk=int(g['source_game_id']);choice=selected[pk];ref=lineage[g['raw_artifact']];check(ref['kind']=='boxscore' and ref['request_scope']=={'kind':'boxscore','game_pk':pk},f'box lineage {pk}')
 box=json.loads(store.read(store.load(g['raw_artifact'])));bt=box.get('teams',{});player_objects+=sum(len(bt.get(side,{}).get('players',{})) for side in ('away','home') if isinstance(bt.get(side,{}).get('players',{}),dict))
 for kind in ('batting','pitching'):
  shells[kind]+=sum(isinstance(p.get('stats',{}).get(kind),dict) and bool(p['stats'][kind]) for side in ('away','home') for p in (bt.get(side,{}).get('players',{}).values() if isinstance(bt.get(side,{}).get('players',{}),dict) else []))
 replay=normalize_game(choice.game,box,team_index=team_index,artifact={'metadata_path':g['raw_artifact']});check(replay['game']==[g],f'game replay {pk}');check(sorted(replay['team_game'],key=lambda x:x['side'])==sorted(tgby[g['game_id']],key=lambda x:x['side']),f'team replay {pk}');check(replay['player_game_batting']==replay['player_game_pitching']==replay['population']==replay['quarantine']==[],f'no-play leakage/conflict {pk}');source_ref_counts[len(choice.source_refs)]+=1;matched_variants[len([r for r,_ in variants if r.get('gamePk')==pk])]+=1
g=gby[786622];choice=selected[786622];box_ref=lineage[g['raw_artifact']];schedule_refs=[x for x in choice.source_refs if x['request_scope']['sport_id']==14 and x['request_scope']['start_date']=='2025-08-01'];check(len(schedule_refs)==1,'786622 schedule ref');sref=schedule_refs[0]
def bind(ref):
 art=store.load(ref['metadata_path']);return {'metadata_path':ref['metadata_path'],'metadata_sha256':sha(root/ref['metadata_path']),'payload_path':art.payload_path,'payload_sha256':art.payload_sha256,'compressed_payload_sha256':sha(root/art.payload_path),'retrieved_at':art.retrieved_at,'request_url':art.request_url,'request_scope':ref['request_scope']}
print(json.dumps({'result':'PASS','schedule_variants':len(variants),'selected_games':len(resolution.selected),'lifecycle_evidence':len(resolution.evidence),'lifecycle_kinds':dict(Counter(x['resolution_kind'] for x in resolution.evidence)),'monthly_pending_resolved':len(monthly),'monthly_pending_outcomes':dict(Counter('played' if gby[x['game_pk']]['is_complete'] else 'no_play' for x in monthly)),'monthly_pending_statuses':dict(Counter(gby[x['game_pk']]['source_status'] for x in monthly)),'no_play_games_replayed':len(no_play),'no_play_player_objects_suppressed':player_objects,'nonempty_no_play_shells':dict(shells),'no_play_source_statuses':dict(Counter(x['source_status'] for x in no_play)),'no_play_schedule_variant_counts':dict(matched_variants),'no_play_selected_source_ref_counts':dict(source_ref_counts),'game_786622':{'status':choice.game['status'],'teams':{side:choice.game['teams'][side]['team']['id'] for side in ('away','home')},'game_row':g,'schedule_binding':bind(sref),'boxscore_binding':bind(box_ref)}},indent=2,sort_keys=True))
