# T18 MiLB feature chronology addendum

Status: bounded chronology prerequisite for MiLB player-game feature inputs. This
does not claim annual-history or training readiness and does not revise any
accepted snapshot.

## Corrected contract

New dataset builds that consume a MiLB game snapshot use dataset-contract schema
`1.1.0` and the `v5` artifact namespace. The contract contains a
`milb_feature_chronology_v1` binding. Existing `1.0.0` / `v4` contracts retain
their original replay path.

The resolver reads only schedule raw artifacts declared by the supplied snapshot
manifests and completion feeds declared by explicit, hash-pinned
`milb_feature_chronology_sources_v1` indexes. It verifies immutable raw-store
identity, request scope, source game identity, official date, teams, terminal
status, complete ordered play timestamps, and canonical team/player box totals.
The resolver code hash, result hash, schedule payload hashes, completion payload
hashes, and source-index hashes are persisted in the dataset contract and are
recomputed on reload.

For an ordinary terminal game, the source date convention uses end-of-day on the
later of the canonical official date and the authenticated schedule `gameDate`'s
UTC date. This retains the existing convention when it does not contradict a
known start and prevents final counts from appearing before a post-midnight UTC
start. It remains an exploratory date-grain convention, not an inferred or
conservative completion time. If Final was authenticated before that nominal
end-of-day point, eligibility is clamped to the authenticated Final retrieval so
it stays inside the source interval and a later cutoff does not undercount a
game already proved complete. A strict build retains the source-backed interval
from scheduled start through authenticated Final retrieval and proceeds only
when that entire interval is provably included in, or excluded from, both sides
of the feature window. Otherwise it reports the missing completion evidence.

For a resumed game with a reconciled final live feed, the resolver requires a
complete contiguous play-index set and a complete terminal `currentPlay`. A clean
play clock resolves to `actual_completion_instant`. If provider corrections leave
nonmonotone play end times, the resolver records
`source_supported_conservative_boundary`, stores both the terminal-play end and
the maximum complete-play end, flags the anomaly, and uses the maximum as the
eligibility boundary. When schedule evidence proves a resume but no completion
source is bound, the resolver preserves an interval from the latest known
resume/start through the earliest authenticated Final retrieval. Final counts are
not admitted at the lower bound, and a feature window whose cutoff falls inside
that interval is unsupported.

The same resolved time is used for batting and pitching observations and for
population facts derived from those games. Independently dated roster evidence
keeps its own observation date. A missing or unresolved performance row therefore
cannot disappear while the cohort is treated as complete.

## Confirmed correction

The preserved April 2025 MiLB snapshot records game 781382 on official date
2025-04-04. Its bound schedule evidence gives a resume/start lower bound of
2025-04-06T16:15:00Z. The independently bound Final live feed reconciles all 86
plays and the canonical box totals; its terminal complete play ends at
2025-04-06T16:32:12.531Z. Consequently, an April 5 23:59:59Z cutoff receives zero
of the game's 86 batting plate appearances, while the exact supported completion
boundary admits them.

Game 779873 resolves at 2025-04-23T23:41:42.733Z, after both its April 22 official
date and April 23 resume. Game 785407 resolves at 2025-05-21T03:05:05.175Z,
demonstrating that completion may cross UTC midnight and cannot be inferred from
the resume instant or date alone.

The expanded source index resolves all nine resumed games in the April snapshot
with no unresolved interval. Games 784555, 784947, and 788366 contain nonmonotone
provider play clocks and therefore use the conservative boundary classification;
the remaining six use clean actual-completion boundaries. The partial three-feed
index remains replayable and preserves the other six games as unresolved.

Ordinary game 780034 has official date 2025-04-01 but an authenticated start at
2025-04-02T00:05:00Z. Its source date convention is therefore
2025-04-02T23:59:59Z; an April 1 end-of-day cutoff receives none of its 67 batting
plate appearances. The date convention alone does not make an April 2 strict
cutoff ready because the cached schedule and box do not contain an actual end
time.

Legacy `v4` MiLB reload does not bypass this rule. It recomputes schedule-only
chronology from the old contract's already bound snapshot sources. Unaffected
ordinary contracts retain their old feature values, while a resumed game is
excluded before its known resume and blocks a cutoff inside an unresolved
interval. No chronology fields are added retroactively to the old contract.

The cached ordinary-game schedules and boxes do not contain authenticated UTC
completion instants. For the frozen 2025-07-01T00:00:00Z issue cutoff and its
1,095-day lookback, 1,396 April performance games still have a scheduled-start to
Final-retrieval interval that straddles the cutoff. The nine acquired resumed-game
feeds are resolved and five no-play games carry no final performance counts. A
strict July build therefore remains unsupported until the 1,396 completion
sources are acquired or a separate authenticated source supplies narrower
completion bounds. This addendum does not authorize that expanded acquisition.
