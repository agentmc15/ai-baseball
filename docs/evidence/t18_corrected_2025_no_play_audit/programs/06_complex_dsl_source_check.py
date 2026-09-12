from pathlib import Path
from collections import Counter,defaultdict
from datetime import date
import json
import pyarrow.parquet as pq
from baseball_core.storage import ImmutableRawStore
from milb_engine.statsapi_milb import schedule_games,resolve_schedule_lifecycles
root=Path('var/mlb-platform');snap=root/'milb/snapshots/milb-2025-2025-bd9cb1795fc2cec1';m=json.loads((snap/'manifest.json').read_bytes());store=ImmutableRawStore(root)
def check(c,x):
 if not c:raise AssertionError(x)
teams=pq.read_table(snap/'team.parquet').to_pylist();games=pq.read_table(snap/'game.parquet').to_pylist();tg=pq.read_table(snap/'team_game.parquet').to_pylist();aff=json.loads((root/'identity/snapshots/identity-2025-a6bccf719013bad6/affiliations.json').read_bytes());coverage=json.loads((snap/'coverage.json').read_bytes())
ref=next(x for x in m['source_lineages'] if x['kind']=='teams' and x['request_scope']['sport_id']==16);raw=json.loads(store.read(store.load(ref['metadata_path'])));rawteams=raw['teams'];stored={int(x['source_team_id']):x for x in teams if x['sport_id']==16};check(set(stored)=={x['id'] for x in rawteams} and len(stored)==82,'sport16 team set')
affby=defaultdict(list)
for x in aff:affby[x['team_id']].append(x)
source_counts=Counter()
for x in rawteams:
 text=' '.join(str(v).lower() for v in (x.get('classification'),(x.get('league') or {}).get('name'),x.get('name')) if isinstance(v,str));level='DSL' if ('dominican' in text or ' dsl' in f' {text}' or text.startswith('dsl')) else 'Complex' if any(t in text for t in ('complex','arizona league','gulf coast league',' acl',' fcl')) else 'Rookie';s=stored[x['id']];check(level in {'Complex','DSL'} and s['canonical_level']==level,'subtype mapping');a=[a for a in affby[s['team_id']] if a['valid_from']<='2025-12-31' and a['valid_through']>='2025-01-01'];check(len(a)==1 and a[0]['level_id']=='Rookie' and a[0]['organization_id']==s['organization_id'],'sport16 affiliation');source_counts[level]+=1
check(source_counts==Counter({'DSL':52,'Complex':30}),'sport16 counts');check({x['organization_id'] for x in teams if x['canonical_level']=='Complex'}=={x['organization_id'] for x in teams if x['canonical_level']=='DSL'} and len({x['organization_id'] for x in teams if x['canonical_level']=='Complex'})==30,'sport16 org coverage')
variants=[]
for x in m['source_lineages']:
 if x['kind']=='schedule':
  s=x['request_scope'];payload=store.read(store.load(x['metadata_path']));variants.extend((g,x) for g in schedule_games(payload,expected_start=date.fromisoformat(s['start_date']),expected_end=date.fromisoformat(s['end_date']),sport_id=s['sport_id']))
sel={x.game['gamePk']:x for x in resolve_schedule_lifecycles(variants,requested_end=date(2025,12,31),outcome_cutoff=date(2025,12,31)).selected};gby={x['game_id']:x for x in games};tgby=defaultdict(list)
for x in tg:tgby[x['game_id']].append(x)
lineage={x['metadata_path']:x for x in m['source_lineages']};examples={}
for level in ('Complex','DSL'):
 candidates=[]
 for gid,rs in tgby.items():
  g=gby[gid]
  if g['is_complete'] and g['game_type']=='R' and {x['level_id'] for x in rs}=={level}:candidates.append((int(g['source_game_id']),g,rs))
 pk,g,rs=min(candidates);choice=sel[pk];examples[level]={'game_pk':pk,'official_date':g['official_date'],'source_status':g['source_status'],'schedule_payload_sha256s':sorted({x['payload_sha256'] for x in choice.source_refs}),'boxscore_payload_sha256':lineage[g['raw_artifact']]['payload_sha256'],'teams':[{'source_team_id':next(t['source_team_id'] for t in teams if t['team_id']==r['team_id']),'team_name':next(t['team_name'] for t in teams if t['team_id']==r['team_id']),'organization_id':r['organization_id'],'level_id':r['level_id'],'identity_affiliation_level':next(a['level_id'] for a in affby[r['team_id']] if a['valid_from']<=g['official_date']<=a['valid_through'])} for r in sorted(rs,key=lambda z:z['side'])]}
ann={k:pq.read_table(snap/f'player_season_{k}.parquet').to_pylist() for k in ('batting','pitching')}
print(json.dumps({'result':'PASS','sport16_teams_source_binding':{'payload_sha256':ref['payload_sha256'],'metadata_path':ref['metadata_path'],'request_url':ref['request_url'],'source_team_rows':len(rawteams),'canonical_counts':dict(source_counts),'organizations_per_level':{'Complex':len({x['organization_id'] for x in teams if x['canonical_level']=='Complex'}),'DSL':len({x['organization_id'] for x in teams if x['canonical_level']=='DSL'})}},'coverage_cells':{l:sum(x['level_id']==l for x in coverage) for l in ('Complex','DSL')},'team_game_rows':{l:sum(x['level_id']==l for x in tg) for l in ('Complex','DSL')},'annual_rows':{k:{l:sum(x['level_id']==l for x in v) for l in ('Complex','DSL')} for k,v in ann.items()},'annual_incomplete':{k:{l:sum(x['level_id']==l and (not x['observed_games_complete'] or not x['season_outcome_complete']) for x in v) for l in ('Complex','DSL')} for k,v in ann.items()},'examples':examples},indent=2,sort_keys=True))
