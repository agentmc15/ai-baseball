"""Opt-in acquisition of source-team period aggregates; never a readiness claim.

By default only print a plan derived from archived official team catalogs.
The existing game collector remains the production path until integration review.
"""
from __future__ import annotations

import argparse
import hashlib
from dataclasses import asdict
import json
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from baseball_core.storage import ImmutableRawStore, WriterLock


def verified_teams(root: Path, season: int, sports: tuple[int, ...]) -> list[dict]:
    state = json.loads((root / 'ingest/milb/state.json').read_text())
    store = ImmutableRawStore(root)
    result = []
    for sport in sports:
        item = state['requests'][f'teams:{season}:{sport}']
        if item.get('validated') is not True or item.get('request_scope') != {
            'kind': 'teams', 'season': season, 'sport_id': sport
        }:
            raise ValueError('catalog checkpoint does not match requested scope')
        artifact = store.load(item['metadata_path'])
        if artifact.source_id != 'mlb_statsapi' or artifact.payload_sha256 != item['payload_sha256']:
            raise ValueError('catalog checkpoint does not match raw source')
        url = urlparse(artifact.request_url)
        query = parse_qs(url.query, keep_blank_values=True)
        if (url.scheme != 'https' or url.netloc != 'statsapi.mlb.com'
                or url.path != '/api/v1/teams'
                or query.get('sportId') != [str(sport)]
                or query.get('season') != [str(season)]
                or set(query) - {'sportId', 'season', 'hydrate'}):
            raise ValueError('catalog source URL is filtered or outside scope')
        rows = json.loads(store.read(artifact)).get('teams')
        if not isinstance(rows, list) or not rows or len(rows) != item['row_count']:
            raise ValueError('catalog is absent, empty or truncated')
        seen = set()
        for row in rows:
            team = row.get('id')
            if (type(team) is not int or team <= 0 or team in seen
                    or str(row.get('season')) != str(season)
                    or row.get('sport', {}).get('id') != sport):
                raise ValueError('catalog contains duplicate or wrong-scope team')
            seen.add(team)
            result.append(dict(team_id=team, sport_id=sport, season=season,
                catalog_artifact_sha256=artifact.payload_sha256,
                catalog_metadata_path=artifact.metadata_path))
    return sorted(result, key=lambda row: (row['sport_id'], row['team_id']))


def build_plan(root: Path, season: int, start: date, end: date,
               sports: tuple[int, ...], team_ids: tuple[int, ...] = ()) -> dict:
    if (start > end or start.year != season or end.year != season
            or not 2010 <= season <= 2025 or season == 2020):
        raise ValueError('require one supported non-2020 season and an ordered date period')
    admitted = {11, 12, 13, 14, 16} | ({15} if season <= 2020 else set())
    if not sports or len(set(sports)) != len(sports) or not set(sports) <= admitted:
        raise ValueError('invalid or duplicate historical sport classifications')
    teams = verified_teams(root, season, sports)
    if team_ids:
        if len(set(team_ids)) != len(team_ids) or not set(team_ids) <= {t['team_id'] for t in teams}:
            raise ValueError('requested team is duplicated or absent from official catalog')
        teams = [t for t in teams if t['team_id'] in team_ids]
    return dict(schema_version='milb_period_acquisition_plan_v1', training_ready=False,
        universal_scope=not team_ids and set(sports) == admitted,
        season=season, start_date=start.isoformat(), end_date=end.isoformat(),
        sports=list(sports), teams=teams, team_group_periods=len(teams)*2,
        population_proof='separate_identity_and_roster_evidence_required',
        schedule_proof='separate_schedule_and_lifecycle_evidence_required')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('var/mlb-platform'))
    parser.add_argument('--season', type=int, required=True)
    parser.add_argument('--start-date', type=date.fromisoformat, required=True)
    parser.add_argument('--end-date', type=date.fromisoformat, required=True)
    parser.add_argument('--sports', type=int, nargs='+')
    parser.add_argument('--teams', type=int, nargs='+', default=[])
    parser.add_argument('--overlay', type=Path, default=Path('config/sources.t18.period_aggregates.v1.json'))
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    sports = tuple(args.sports or ([11,12,13,14,15,16] if args.season <= 2020 else [11,12,13,14,16]))
    plan = build_plan(root, args.season, args.start_date, args.end_date, sports, tuple(args.teams))
    if not args.run:
        print(json.dumps(plan, indent=2)); return
    from milb_engine.period_aggregates import (PeriodAggregateClient, PeriodAggregateQuery,
        VerifiedTeamRef, persist_period_aggregate_collection)
    with WriterLock(root, 't18_acquisition'), WriterLock(root, 'mlb_ingest'):
        # Revalidate all catalogs after taking the writer lease.
        if plan != build_plan(root, args.season, args.start_date, args.end_date, sports, tuple(args.teams)):
            raise ValueError('catalog changed between planning and acquisition')
        client = PeriodAggregateClient.create(root=root, overlay_path=args.overlay, offline=args.offline)
        completed = []
        for team in plan['teams']:
            for group in ['hitting', 'pitching']:
                query = PeriodAggregateQuery(team_id=team['team_id'], sport_id=team['sport_id'],
                    season=args.season, group=group, start_date=args.start_date, end_date=args.end_date)
                collection = client.collect(query, VerifiedTeamRef(**team))
                stored = persist_period_aggregate_collection(root, collection, overlay_path=args.overlay)
                record = {'team_id':team['team_id'], 'sport_id':team['sport_id'],
                    'group':group, **asdict(stored), 'training_ready':False}
                completed.append(record)
                print(json.dumps(record), flush=True)
        index = {'plan':plan, 'collections':completed, 'training_ready':False,
            'driver_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'overlay_sha256':hashlib.sha256(args.overlay.read_bytes()).hexdigest()}
        encoded = (json.dumps(index, sort_keys=True, separators=(',', ':'))+'\n').encode()
        digest = hashlib.sha256(encoded).hexdigest()
        destination = root / 'training/acquisition/milb-periods' / (digest+'.json')
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            with destination.open('xb') as stream: stream.write(encoded)
        except FileExistsError:
            if destination.read_bytes() != encoded: raise ValueError('immutable acquisition index changed')
        print(json.dumps({'index_path':str(destination.relative_to(root)),
            'index_sha256':digest, 'collections':len(completed), 'training_ready':False}), flush=True)


if __name__ == '__main__':
    main()
