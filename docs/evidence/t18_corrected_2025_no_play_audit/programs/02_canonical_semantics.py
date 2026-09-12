from pathlib import Path
from collections import Counter,defaultdict
from datetime import date
import json
import pyarrow.parquet as pq
from milb_engine.statsapi_milb import canonical_level_with_affiliation
root=Path('var/mlb-platform'); snap=root/'milb/snapshots/milb-2025-2025-bd9cb1795fc2cec1'
def readp(n):return pq.read_table(snap/f'{n}.parquet').to_pylist()
def check(c,m):
 if not c: raise AssertionError(m)
def unique(rows,fields,label):
 keys=[tuple(r.get(x) for x in fields) for r in rows];check(len(keys)==len(set(keys)),f'{label} duplicate key');return dict(zip(keys,rows))
T={n:readp(n) for n in ('team','game','team_game','player_game_batting','player_game_pitching','player_season_batting','player_season_pitching','population')};coverage=json.loads((snap/'coverage.json').read_bytes());manifest=json.loads((snap/'manifest.json').read_bytes());wrapper=json.loads((root/'training/annual/milb/2025/manifest.json').read_bytes())
team=unique(T['team'],('team_id','season'),'team');game=unique(T['game'],('game_id',),'game');tg=unique(T['team_game'],('game_id','team_id'),'team_game')
for k in ('batting','pitching'):unique(T[f'player_game_{k}'],('game_id','person_id','team_id'),f'player_game_{k}');unique(T[f'player_season_{k}'],('person_id','team_id','organization_id','season','level_id'),f'player_season_{k}')
unique(T['population'],('person_id','team_id','season'),'population');check(manifest['counts']=={n:len(T[n]) for n in T},'manifest counts')
tg_groups=defaultdict(list)
for r in T['team_game']:tg_groups[r['game_id']].append(r)
check(set(tg_groups)=={k[0] for k in game},'team_game game set')
for (gid,),g in game.items():
 rs=tg_groups[gid];check(len(rs)==2,f'{gid} team count');by={r['side']:r for r in rs};check(set(by)=={'away','home'},f'{gid} sides');check(by['away']['team_id']==g['away_team_id'] and by['home']['team_id']==g['home_team_id'],f'{gid} side identity');check(all(r['raw_artifact']==g['raw_artifact'] for r in rs),f'{gid} raw binding');check((g['is_complete'],g['is_partial'],g['is_no_play']) in {(True,False,False),(False,False,True)},f'{gid} terminal flags')
 if g['is_complete']:check(g['completion_status']=='terminal_final' and g['performance_status']=='completed_on_field' and all(r['outcome_complete'] is True for r in rs),f'{gid} complete semantics')
 else:
  check(g['completion_status']=='not_played' and g['performance_status']=='not_played' and all(r['outcome_complete'] is False for r in rs),f'{gid} no-play semantics');numeric=set(rs[0])-{'game_id','team_id','organization_id','season','level_id','side','outcome_complete','raw_artifact'};check(all(all(r[x]==0 for x in numeric) for r in rs),f'{gid} no-play nonzero team claim')
for table in ('player_game_batting','player_game_pitching'):
 for r in T[table]:
  g=game[(r['game_id'],)];d=tg[(r['game_id'],r['team_id'])];check(g['is_complete'] and not g['is_no_play'] and r['outcome_complete'] is True,f'{table} nonplayed row');check((r['organization_id'],r['season'],r['level_id'],r['raw_artifact'])==(d['organization_id'],d['season'],d['level_id'],g['raw_artifact']),f'{table} dimensional/raw mismatch')
aff=json.loads((root/'identity/snapshots/identity-2025-a6bccf719013bad6/affiliations.json').read_bytes());orgs=json.loads((root/'identity/snapshots/identity-2025-a6bccf719013bad6/organizations.json').read_bytes());orgset={r['organization_id'] for r in orgs};aff_by_team=defaultdict(list)
for r in aff:aff_by_team[r['team_id']].append(r)
for r in T['team']:
 matches=[a for a in aff_by_team[r['team_id']] if date.fromisoformat(a['valid_from'][:10])<=date(2025,12,31) and date.fromisoformat(a['valid_through'][:10])>=date(2025,1,1)];check(len(matches)==1 and r['organization_id']==matches[0]['organization_id'] and r['canonical_level']==canonical_level_with_affiliation(r,season=2025,affiliation_level=matches[0]['level_id']),f'team identity {r["team_id"]}')
for r in T['team_game']:
 d=date.fromisoformat(game[(r['game_id'],)]['official_date'][:10]);matches=[a for a in aff_by_team[r['team_id']] if date.fromisoformat(a['valid_from'][:10])<=d<=date.fromisoformat(a['valid_through'][:10])];base=team[(r['team_id'],2025)];check(len(matches)==1 and r['organization_id']==matches[0]['organization_id'] and r['level_id']==canonical_level_with_affiliation(base,season=2025,affiliation_level=matches[0]['level_id']),f'dated identity {r["game_id"]}/{r["team_id"]}')
levels={'AA','AAA','Complex','DSL','High-A','Single-A'};cov=unique(coverage,('organization_id','season','level_id'),'coverage');expected_grid={(o,2025,l) for o in orgset for l in levels};check(set(cov)==expected_grid,'coverage is not exact 30x6 grid')
teams_dim=defaultdict(set);games_dim=defaultdict(set);complete_dim=defaultdict(set);partial_dim=defaultdict(set);teamgames_dim=Counter()
for r in T['team']:teams_dim[(r['organization_id'],r['season'],r['canonical_level'])].add(r['team_id'])
for r in T['team_game']:
 d=(r['organization_id'],r['season'],r['level_id']);teamgames_dim[d]+=1;games_dim[d].add(r['game_id']);g=game[(r['game_id'],)]
 if g['is_complete']:complete_dim[d].add(r['game_id'])
 if g['is_partial']:partial_dim[d].add(r['game_id'])
for d,r in cov.items():
 check(r['state']=='observed' and r['reason']=='validated_responses_for_requested_window' and r['season_window_complete'] is True and r['season_outcome_complete'] is True,'coverage state');check(r['expected_team_game_count']==r['observed_team_game_count']==r['eligible_game_denominator']==r['observed_game_denominator']==teamgames_dim[d],'coverage teamgame denominator');check(r['scheduled_game_count']==len(games_dim[d]) and r['complete_game_count']==len(complete_dim[d]) and r['partial_game_count']==len(partial_dim[d])==0,'coverage game counts');check(r['discovered_team_count']==r['roster_expected_team_count']==r['roster_observed_team_count']==len(teams_dim[d]),'coverage team counts');check(r['missing_canonical_game_count']==r['unexpected_observed_team_game_count']==r['unresolved_expected_team_game_count']==r['quarantine_count']==0,'coverage zero counters');check(r['no_play_evidence'] is None,'unexpected structural no-play marker')
num={'batting':('plate_appearances','at_bats','runs','hits','doubles','triples','home_runs','rbi','base_on_balls','strike_outs','stolen_bases','caught_stealing','sac_flies','sac_bunts','total_bases'),'pitching':('outs','batters_faced','hits','runs','earned_runs','base_on_balls','strike_outs','home_runs')}
for kind,fields in num.items():
 groups=defaultdict(list)
 for r in T[f'player_game_{kind}']:groups[(r['person_id'],r['team_id'],r['organization_id'],r['season'],r['level_id'])].append(r)
 annual=unique(T[f'player_season_{kind}'],('person_id','team_id','organization_id','season','level_id'),f'annual {kind}');check(set(groups)==set(annual),f'annual {kind} keys')
 for k,rs in groups.items():
  a=annual[k];check(a['observed_game_count']==a['complete_game_count']==len(rs) and a['observed_games_complete'] is True and a['outcome_complete'] is True and a['season_outcome_complete'] is True and a['aggregation_scope']=='full_season',f'annual {kind} flags');check(all(a[x]==sum(r[x] for r in rs) for x in fields),f'annual {kind} totals')
box_to_game={r['raw_artifact']:r for r in T['game']};pop_sources=Counter();pop_obs=Counter();pop_null_dims=0
for r in T['population']:
 obs=r['observations'];lines=r['source_lineages'];sources=r['population_sources'];check(lines==sorted(set(x['raw_artifact'] for x in obs)),'population lineage inventory');check(sources==sorted(set(x['population_source'] for x in obs)),'population source inventory');check(r['raw_artifact']==(lines[0] if len(lines)==1 else None),'population singular raw binding')
 for x in obs:
  pop_obs[x['population_source']]+=1
  if x['population_source']=='game_result':check(x['raw_artifact'] in box_to_game and box_to_game[x['raw_artifact']]['is_complete'],'population result from unplayed game')
 for x in sources:pop_sources[x]+=1
 pop_null_dims+=int(r['organization_id'] is None or r['level_id'] is None)
regular={r['game_id'] for r in T['game'] if r['game_type']=='R' and r['is_complete']};regteams={r['team_id'] for r in T['team_game'] if r['game_id'] in regular};regorgs={r['organization_id'] for r in T['team_game'] if r['game_id'] in regular};check((len(regular),len(regteams),len(regorgs))==(wrapper['regular_season_game_count'],wrapper['regular_season_team_count'],wrapper['organization_count']),'wrapper regular counts')
print(json.dumps({'result':'PASS','game_flags':dict(Counter('played' if r['is_complete'] else 'no_play' for r in T['game'])),'no_play_statuses':dict(Counter(r['source_status'] for r in T['game'] if r['is_no_play'])),'game_types':dict(Counter(r['game_type'] for r in T['game'])),'teams_by_level':dict(Counter(r['canonical_level'] for r in T['team'])),'teamgames_by_level':dict(Counter(r['level_id'] for r in T['team_game'])),'coverage_cells':len(coverage),'coverage_sums':{f:sum(r[f] for r in coverage) for f in ('scheduled_game_count','eligible_game_denominator','observed_game_denominator','expected_team_game_count','observed_team_game_count','complete_game_count','partial_game_count','quarantine_count','missing_canonical_game_count','unexpected_observed_team_game_count','unresolved_expected_team_game_count')},'annual_rows':{'batting':len(T['player_season_batting']),'pitching':len(T['player_season_pitching'])},'population_sources_by_row':dict(pop_sources),'population_observations':dict(pop_obs),'population_null_dimensions':pop_null_dims,'regular':{'games':len(regular),'teams':len(regteams),'organizations':len(regorgs)}},indent=2,sort_keys=True))
