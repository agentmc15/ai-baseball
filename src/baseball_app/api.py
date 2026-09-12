"""Local-only, versioned FastAPI interface for snapshot-pinned analysis reads."""
from __future__ import annotations
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from fastapi import FastAPI, HTTPException, Path as ApiPath, Query
from fastapi.responses import Response
from .read_service import AnalysisReadService, QueryError, SnapshotUnavailable

PageLimit=Annotated[int,Query(ge=1,le=200)]; PageOffset=Annotated[int,Query(ge=0)]
StableId=Annotated[str,Query(pattern=r"^[A-Za-z0-9][A-Za-z0-9:._-]{0,127}$")]
PathId=Annotated[str,ApiPath(pattern=r"^[A-Za-z0-9][A-Za-z0-9:._-]{0,127}$")]
Level=Literal["MLB","AAA","AA","A+","A","ROK"]
Discipline=Literal["batting","pitching","running"]
BatterHand=Literal["L","R","S"]; PitcherHand=Literal["L","R"]; HomeAway=Literal["home","away"]

def create_app(root:str|Path="var/mlb-platform")->FastAPI:
    app=FastAPI(title="Baseball analysis API",version="1.0.0"); service=AnalysisReadService(root)
    def call(method,*args,**kwargs):
        try: return method(*args,**kwargs)
        except SnapshotUnavailable as exc:
            raise HTTPException(404,{"status":"snapshot_unavailable","requested":exc.requested,"available":exc.available}) from exc
        except QueryError as exc:
            raise HTTPException(422,{"status":"invalid_query","detail":str(exc)}) from exc
    def pinned(snapshot_id:str|None,as_of:date|None)->str|None:
        if snapshot_id and as_of: raise QueryError("snapshot_id and as_of cannot be combined")
        return snapshot_id or (service.snapshot_id_for_as_of(as_of.isoformat()) if as_of else None)
    def iso(value:date|None)->str|None: return value.isoformat() if value else None

    @app.get("/api/v1/organizations")
    def organizations(snapshot_id:str|None=None,as_of:date|None=None,season:int|None=Query(None,ge=1876,le=2200),effective_on:date|None=None,limit:PageLimit=50,offset:PageOffset=0):
        return call(service.organizations,call(pinned,snapshot_id,as_of),season=season,effective_on=iso(effective_on),limit=limit,offset=offset)
    @app.get("/api/v1/organizations/{organization_id}/affiliates")
    def affiliates(organization_id:PathId,snapshot_id:str|None=None,as_of:date|None=None,season:int|None=Query(None,ge=1876,le=2200),effective_on:date|None=None,limit:PageLimit=50,offset:PageOffset=0):
        return call(service.affiliates,organization_id,call(pinned,snapshot_id,as_of),season=season,effective_on=iso(effective_on),limit=limit,offset=offset)
    @app.get("/api/v1/players")
    def players(q:str|None=Query(None,min_length=1,max_length=100),snapshot_id:str|None=None,as_of:date|None=None,team_id:StableId|None=None,organization_id:StableId|None=None,level:Level|None=None,effective_on:date|None=None,limit:PageLimit=50,offset:PageOffset=0):
        return call(service.players,q,call(pinned,snapshot_id,as_of),team_id=team_id,organization_id=organization_id,level=level,effective_on=iso(effective_on),limit=limit,offset=offset)
    @app.get("/api/v1/players/{person_id}/timeline")
    def timeline(person_id:PathId,snapshot_id:str|None=None,as_of:date|None=None,effective_on:date|None=None,limit:PageLimit=50,offset:PageOffset=0):
        return call(service.timeline,person_id,call(pinned,snapshot_id,as_of),effective_on=iso(effective_on),limit=limit,offset=offset)
    @app.get("/api/v1/leaderboards")
    def leaderboards(metric:str=Query(min_length=1,max_length=64,pattern=r"^[a-z][a-z0-9_]*$"),snapshot_id:str|None=None,as_of:date|None=None,season:int|None=Query(None,ge=1876,le=2200),level:Level="MLB",team_id:StableId|None=None,start_date:date|None=None,end_date:date|None=None,discipline:Discipline="batting",historical:bool=False,limit:PageLimit=50,offset:PageOffset=0):
        return call(service.leaderboard,metric,call(pinned,snapshot_id,as_of),season=season,level=level,team_id=team_id,start_date=iso(start_date),end_date=iso(end_date),discipline=discipline,historical=historical,limit=limit,offset=offset)
    @app.get("/api/v1/splits")
    def splits(person_id:StableId,snapshot_id:str|None=None,as_of:date|None=None,season:int|None=Query(None,ge=1876,le=2200),level:Level="MLB",team_id:StableId|None=None,start_date:date|None=None,end_date:date|None=None,home_away:HomeAway|None=None,batter_hand:BatterHand|None=None,pitcher_hand:PitcherHand|None=None,discipline:Discipline="batting",limit:PageLimit=50,offset:PageOffset=0):
        return call(service.splits,person_id,call(pinned,snapshot_id,as_of),season=season,level=level,team_id=team_id,start_date=iso(start_date),end_date=iso(end_date),home_away=home_away,batter_hand=batter_hand,pitcher_hand=pitcher_hand,discipline=discipline,limit=limit,offset=offset)
    @app.get("/api/v1/comparisons")
    def comparisons(person_id:list[StableId]=Query(...,min_length=2,max_length=10),snapshot_id:str|None=None,as_of:date|None=None,season:int|None=Query(None,ge=1876,le=2200),level:Level="MLB",team_id:StableId|None=None,start_date:date|None=None,end_date:date|None=None,home_away:HomeAway|None=None,batter_hand:BatterHand|None=None,pitcher_hand:PitcherHand|None=None,discipline:Discipline="batting",limit:PageLimit=50,offset:PageOffset=0):
        return call(service.comparisons,person_id,call(pinned,snapshot_id,as_of),season=season,level=level,team_id=team_id,start_date=iso(start_date),end_date=iso(end_date),home_away=home_away,batter_hand=batter_hand,pitcher_hand=pitcher_hand,discipline=discipline,limit=limit,offset=offset)
    @app.get("/api/v1/{resource}")
    def resource(resource:Literal["parks","data-health"],snapshot_id:str|None=None,as_of:date|None=None,limit:PageLimit=50,offset:PageOffset=0):
        return call(service.resource,resource,call(pinned,snapshot_id,as_of),limit=limit,offset=offset)
    @app.get("/api/v1/exports/{resource}")
    def export(resource:Literal["organizations","players","leaderboards","splits","comparisons","parks","data-health"],format:Literal["json","csv"]="json",snapshot_id:str|None=None,as_of:date|None=None,season:int|None=Query(None,ge=1876,le=2200),effective_on:date|None=None,level:Level="MLB",team_id:StableId|None=None,organization_id:StableId|None=None,start_date:date|None=None,end_date:date|None=None,home_away:HomeAway|None=None,batter_hand:BatterHand|None=None,pitcher_hand:PitcherHand|None=None,discipline:Discipline="batting",historical:bool=False,limit:PageLimit=200,offset:PageOffset=0,metric:str|None=Query(None,max_length=64,pattern=r"^[a-z][a-z0-9_]*$"),person_id:list[StableId]|None=Query(None),q:str|None=Query(None,min_length=1,max_length=100)):
        filters={}
        if resource=="leaderboards":
            if metric is None: raise HTTPException(422,{"status":"invalid_query","detail":"metric is required"})
            filters.update(metric=metric,season=season,level=level,team_id=team_id,start_date=iso(start_date),end_date=iso(end_date),historical=historical,discipline=discipline)
        elif resource=="splits":
            if not person_id or len(person_id)!=1: raise HTTPException(422,{"status":"invalid_query","detail":"one person_id is required"})
            filters.update(person_id=person_id[0],season=season,level=level,team_id=team_id,start_date=iso(start_date),end_date=iso(end_date),home_away=home_away,batter_hand=batter_hand,pitcher_hand=pitcher_hand,discipline=discipline)
        elif resource=="comparisons": filters.update(person_ids=person_id or [],season=season,level=level,team_id=team_id,start_date=iso(start_date),end_date=iso(end_date),home_away=home_away,batter_hand=batter_hand,pitcher_hand=pitcher_hand,discipline=discipline)
        elif resource=="players": filters.update(query=q,team_id=team_id,organization_id=organization_id,level=None if level=="MLB" else level,effective_on=iso(effective_on))
        elif resource=="organizations": filters.update(season=season,effective_on=iso(effective_on))
        media_type,content=call(service.export,resource,call(pinned,snapshot_id,as_of),fmt=format,limit=limit,offset=offset,**filters)
        return Response(content=content,media_type=media_type)
    return app

app=create_app()
