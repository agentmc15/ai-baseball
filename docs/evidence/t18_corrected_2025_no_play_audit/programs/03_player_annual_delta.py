from pathlib import Path
import pyarrow.parquet as pq,json
base=Path('var/mlb-platform/milb/snapshots');o=base/'milb-2025-2025-7739fa586423c8a2';n=base/'milb-2025-2025-bd9cb1795fc2cec1'
def read(b,x):return pq.read_table(b/f'{x}.parquet').to_pylist()
def ix(rs,k):return {tuple(r[x] for x in k):r for r in rs}
out={}
for kind,nums in [('batting',('plate_appearances','at_bats','runs','hits','doubles','triples','home_runs','rbi','base_on_balls','strike_outs','stolen_bases','caught_stealing','sac_flies','sac_bunts','total_bases')),('pitching',('outs','batters_faced','hits','runs','earned_runs','base_on_balls','strike_outs','home_runs'))]:
 pk=('game_id','person_id','team_id');ak=('person_id','team_id','organization_id','season','level_id')
 op=ix(read(o,f'player_game_{kind}'),pk);np=ix(read(n,f'player_game_{kind}'),pk); removed=[op[k] for k in op.keys()-np.keys()]
 oa=ix(read(o,f'player_season_{kind}'),ak);na=ix(read(n,f'player_season_{kind}'),ak); affected={tuple(r[x] for x in ak) for r in removed}
 retained=[k for k in affected if k in na]; vanished=[k for k in affected if k not in na]
 out[kind]={
  'old_player_rows':len(op),'new_player_rows':len(np),'removed_player_rows':len(removed),'added_player_rows':len(np.keys()-op.keys()),'modified_player_rows':sum(op[k]!=np[k] for k in op.keys()&np.keys()),
  'removed_game_ids':sorted({r['game_id'] for r in removed}),'removed_all_incomplete':all(r['outcome_complete'] is False for r in removed),'removed_all_numeric_zero':all(all(r[x]==0 for x in nums) for r in removed),
  'old_annual_rows':len(oa),'new_annual_rows':len(na),'affected_annual_keys':len(affected),'retained_affected':len(retained),'vanished_shell_only':len(vanished),'unrelated_annual_differences':sum(oa.get(k)!=na.get(k) for k in oa.keys()|na.keys() if k not in affected),
  'retained_numeric_unchanged':all(all(oa[k][x]==na[k][x] for x in nums) for k in retained),'retained_observed_minus_one':all(na[k]['observed_game_count']==oa[k]['observed_game_count']-1 for k in retained),'retained_complete_count_same':all(na[k]['complete_game_count']==oa[k]['complete_game_count'] for k in retained),'retained_old_poisoned':all(not oa[k]['observed_games_complete'] and not oa[k]['outcome_complete'] and not oa[k]['season_outcome_complete'] for k in retained),'retained_new_complete':all(na[k]['observed_games_complete'] and na[k]['outcome_complete'] and na[k]['season_outcome_complete'] for k in retained),
  'vanished_old_shell_only':all(oa[k]['observed_game_count']==1 and oa[k]['complete_game_count']==0 and not oa[k]['outcome_complete'] and all(oa[k][x]==0 for x in nums) for k in vanished),
  'global_numeric_totals_preserved':all(sum(r[x] for r in oa.values())==sum(r[x] for r in na.values()) for x in nums),
  'vanished_keys':[list(k) for k in sorted(vanished)]
 }
print(json.dumps(out,indent=2,sort_keys=True))
