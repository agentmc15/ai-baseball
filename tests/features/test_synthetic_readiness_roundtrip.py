"""Synthetic canonical-contract regression; never accepted real-source evidence.

The real provenance marker exercises the canonical schema boundary in isolation.
No raw acquisition authenticity or actual training readiness is claimed here.
"""
import json,hashlib
from pathlib import Path
from datetime import datetime,timezone
from calendar import monthrange
import pyarrow as pa, pyarrow.parquet as pq
from baseball_forecast.annual_rollup import reconcile_annual_lane
from baseball_forecast.pipeline import build_training_datasets,CohortExample
from baseball_forecast.datasets import load_dataset_contract
from baseball_forecast.readiness import build_verified_readiness,write_readiness_artifacts
from baseball_forecast.evaluation import Preregistration,canonical_json
R=Path(__file__).resolve().parents[2];P=R/'config/evaluation/forecast_preregistration.v1.json';sid='annual-count-returning-preseason-2025-v1'
def dt(y,m,d,h=0,mi=0,s=0):return datetime(y,m,d,h,mi,s,tzinfo=timezone.utc)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,obj):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj,sort_keys=True));return p
def test_synthetic_canonical_history_roundtrips_to_derived_readiness(tmp_path: Path):
 root=tmp_path.resolve(); snapshots=[]; annual=[]
 def artifact(p):return dict(path=str(p.relative_to(root)),sha256=sha(p),row_count=pq.read_table(p).num_rows if p.suffix=='.parquet' else len(json.loads(p.read_text())))
 for year in range(2010,2026):
  iddir=root/f'identity/snapshots/{year}'; a=write(iddir/'affiliations.json',[dict(team_id=f't{i}',organization_id=f'o{i}',level_id='MLB',valid_from='2000-01-01',valid_through='2025-12-31') for i in range(30)]);arts=[artifact(a)]
  if year==2010:
   q=write(iddir/'roster_intervals.json',[dict(person_id=f'p{i}',organization_id=f'o{i%30}',level_id='MLB',valid_from='2010-01-01T00:00:00Z',valid_through='2025-12-31T23:59:59Z') for i in range(1000)]);arts.append(artifact(q))
  im=write(iddir/'manifest.json',dict(provenance='real',target_season=year,observed_mlb_organizations=30,artifacts=arts));ib=dict(manifest_path=str(im.relative_to(root)),sha256=sha(im))
  for month in range(1,13):
   sn=f'mlb-{year}-{month:02d}';sp=root/f'mlb/snapshots/{sn}';sp.mkdir(parents=True);start=f'{year}-{month:02d}-01';end=f'{year}-{month:02d}-{monthrange(year,month)[1]:02d}'
   games=[dict(game_id=f'g{year}-{i}',official_date=f'{year}-06-01',completion_at=f'{year}-06-02T04:00:00Z',game_type='R',is_complete=True) for i in range(30)] if month==6 else []
   team=[dict(game_id=g['game_id'],team_id=f't{i}') for i,g in enumerate(games)]
   bat=[dict(game_id=g['game_id'],team_id=f't{i}',person_id=f'p{i}',plate_appearances=4,at_bats=3,hits=1,base_on_balls=1,strike_outs=1,total_bases=1) for i,g in enumerate(games)]
   pitch=[dict(game_id=g['game_id'],team_id=f't{i}',person_id=f'p{i}',stint=1,outs=3,batters_faced=4,hits=1,base_on_balls=0,strike_outs=1,home_runs=0) for i,g in enumerate(games)]
   arts=[]
   for name,rows in [('game',games),('team_game',team),('player_game_batting',bat),('player_game_pitching',pitch),('plate_appearance',[])]:
    f=sp/f'{name}.parquet';pq.write_table(pa.Table.from_pylist(rows) if rows else pa.table({'_empty':pa.array([],type=pa.string())}),f);arts.append(artifact(f))
   mp=write(sp/'manifest.json',dict(provenance='real',source_vintage='retrospective_archived_retrieval',incomplete_game_count=0,mismatch_count=0,artifacts=arts,schedule_windows=[dict(start_date=start,end_date=end)],source_lineages=[dict(kind='schedule',retrieved_at='2026-09-05T00:00:00Z')],identity_inputs=[ib]))
   write(root/f'training/acquisition/mlb/{year}-{month:02d}.record.json',dict(exit_code=0,incomplete_games=0,mismatches=0,requested_start=start,requested_end=end,snapshot_id=sn,manifest_sha256=sha(mp)));snapshots.append(sp)
  reconcile_annual_lane(root,lane='mlb',season=year,publish=True,identity_manifest=im);annual.append(root/f'training/annual/mlb/{year}/manifest.json')
 assert len(annual)==16 and len(snapshots)==192
 builds=[]
 for suffix,y in [('development',2020),('final',2025)]:
  ex=tuple(CohortExample(row_id=f'{part}-{i}',person_id=f'p{i}',organization_id=f'o{i%30}',partition=part,feature_cutoff=dt(yr-1,12,31,23,59,59),target_start=dt(yr,1,1),target_end=dt(yr,12,31,23,59,59),target_stat_kind='batting',veteran_mlb_debut=None) for part,yr in [('train',2011),('evaluation',y)] for i in range(1000))
  b=build_training_datasets(root=root,preregistration_path=P,spec_id=sid,fold_id=sid+'-'+suffix,snapshots=tuple(snapshots),examples=ex,prohibited_columns=());loaded=load_dataset_contract(root,b.contract_manifest['manifest_path'],preregistration_path=P)
  assert all(b.contract_manifest[k+'_sha256']==hashlib.sha256(canonical_json([r.model_dump(mode='json') for r in loaded[k]])).hexdigest() for k in ['train_rows','evaluation_rows','training_follow_up']);builds.append(b);assert len(loaded['evaluation_rows'])==1000
 prereg=Preregistration.model_validate_json(P.read_text());fp=tuple(root/b.feature_manifest['manifest_path'] for b in builds);lp=tuple(root/b.label_manifest['manifest_path'] for b in builds);cp=tuple(root/b.contract_manifest['manifest_path'] for b in builds)
 ready=build_verified_readiness(preregistration=prereg,annual_manifests=tuple(annual),feature_manifests=fp,label_manifests=lp,contract_manifests=cp,generated_at=dt(2026,9,5),t17_handoff_sha256='b'*64,source_config_sha256='c'*64)
 assert next(s for s in ready.specs if s.spec_id==sid).state=='ready'
 out=write_readiness_artifacts(root,manifest=ready,feature_manifests=fp,label_manifests=lp,contract_manifests=cp,independently_verified=False)
 assert json.loads(Path(out['compatible_path']).read_text())['observed_row_counts'][sid]==1000
