# T18 corrected 2025 MiLB no-play annual data review

Date: 2026-09-07  
Kit task: `mlb-corrected-2025-review` / `T02` review, `T03` evidence packaging

## Outcome

**PASS recommendation.** The pinned corrected 2025 annual wrapper and immutable snapshot are
internally consistent, fully bound to their declared artifacts and upstream
evidence, and semantically correct for this task's annual-data scope. The
review found no concrete data failure.

The corrected snapshot removes only observations sourced from games that did
not play. It preserves every played player-game row and every played numeric
aggregate. All 22 annual rows previously poisoned by game 786622 are resolved:
20 remain as complete aggregates with unchanged numeric totals, and two
zero-only batting aggregates no longer exist. The broader population cleanup
removes only `game_result` observations tied to the complete set of 119
canonical no-play raw boxscores.

This is an independent verification recommendation for corrected 2025 annual
aggregate source evidence only. Final acceptance is a separate decision. It is
**not** a claim of strict chronology coverage, full 2010-2025 readiness, T18
completion, training readiness, or model quality.

## Exact publication and preservation pins

| Evidence | Observed SHA-256 | Result |
|---|---|---|
| current annual wrapper `training/annual/milb/2025/manifest.json` | `a9a071ed088bdc65b9da7409d673da4cb6dd7f28ab76774bab3fe3c9f84264a1` | exact Phase 2 pin |
| corrected snapshot `milb-2025-2025-bd9cb1795fc2cec1/manifest.json` | `fa098c069c28d9b3b26dad26997d98aead72aa288241efb9a4a040845b690161` | exact Phase 2 pin |
| corrected annual acquisition record | `dc016cc7ff4dd4c3d2046ca3eb5bdfcb0ddf2d720519d56c441b88379219a1d6` | exact wrapper binding; exit 0, `acquired`, source-complete, offline command |
| failed snapshot `milb-2025-2025-7739fa586423c8a2/manifest.json` | `bd3186f1b6a6a926239562ef4d07b1af9778a9cbf4b0a22e25bd5dc5fd9065bc` | exact preserved before-state pin |
| pre-level wrapper and live alias | `495245212a5ab1c98b84637ff5af42a3001ea9a0c5b8abf57a7eb7bf6fce389b` | preserved |
| pre-no-play wrapper and live alias | `01eab64ef273868cca4dee9b3eaf5bf30c88edd9f24a612bd165973677258708` | preserved |

The current failed snapshot's 13 files are byte-identical to the copy under
`var/mlb-platform-before-no-play-replay-20260907`. Both preservation roots and
both live versioned wrapper aliases exist at the observed pins. Because the
relevant acquisition files are untracked or ignored and no pre-audit baseline
is available, these present-content hashes cannot conclusively attribute
historical writes to this phase or establish phase-wide absence of `var`
operations. The parent source review separately handled its archived source;
this report makes no broader file-fence claim.

## Corrected snapshot artifacts

Every declared artifact was independently rehashed, every Parquet row count
was read from its metadata, and every JSON row count was recomputed.

| Artifact | Rows | SHA-256 |
|---|---:|---|
| `team.parquet` | 202 | `44ef04f3c8c98b239c711a4d0432eb6089e0e0e723d7110c6e750c33ce3f919f` |
| `game.parquet` | 10,725 | `5bbc61118b4922b74f41ce0a617bcf876817f8b25fbcfdcd290b841fc3258c23` |
| `team_game.parquet` | 21,450 | `030cd36142a868e8fcdb2286b3f882da4ed58c77ab3fbdfeec6349d1bb7c8fdd` |
| `player_game_batting.parquet` | 200,496 | `a444e9bd4d81aabb9d22f5e5912d2b093dd630bcb2269c154fa765c1e2c7f7e0` |
| `player_game_pitching.parquet` | 84,181 | `ee1cccaad75b9370d2b57145b0230cf89d87bde00b3b04dda2767fab5128dfe6` |
| `player_season_batting.parquet` | 5,272 | `577631797618eef52eb0ab7910ec5cbbbaf2c1e4942a71c2319f3d62d2d6d9bf` |
| `player_season_pitching.parquet` | 6,914 | `8474db029a28fcc00a5b16265030d58bc3e3db37adca62cc9f78d356ddc2ff38` |
| `population.parquet` | 12,067 | `e5cddb62f605f2ac584d3d158be56d2ea160c6916bc53ebb85b95faecb1b376c` |
| `coverage.json` | 180 | `97bcd0e5572a6292a5e9fb29056e621319a5c2f3876148c886937741ceca1a0d` |
| `quarantine.json` | 0 | `37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570` |
| `incomplete.json` | 0 | `37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570` |
| `lifecycle.json` | 481 | `d580732e8eea2bcbc564e3657f283a20c3d94703e81b2b9409cefec832537572` |

The wrapper's artifact inventory equals the snapshot inventory exactly. The
manifest declares `completeness_status: complete`, zero incomplete and
quarantine rows, zero lifecycle pending rows, and no structural no-play season.

## Upstream evidence and producer bindings

The identity manifest
`identity-2025-a6bccf719013bad6/manifest.json` rehashes to
`d6d46bf9328a44c94dc7bc27bc60cb4e4899257be23148d9e5ca6ed30ffa1a3b`.
Its real-source, target-2025, 30-organization claims and all nine declared
artifacts authenticate:

| Identity artifact | Rows | SHA-256 |
|---|---:|---|
| `organizations.json` | 30 | `5f44b18917747dbbd091fccedf8802799c7aea34006dab76f16a94ce88fabb49` |
| `teams.json` | 232 | `ad42f68ecfaa058de4c7cc2898c83997546771f3bfa77082d7005d9236d81fd8` |
| `affiliations.json` | 232 | `f8304440c1e346677dcfa9cd5a05ebbb3ad4ddcc1c6818b4061369e9cc453bb0` |
| `venues.json` | 209 | `2c0f8794e66ebb455118152548b1becc982e472eedfc2db2ad14f6c7499cd55f` |
| `people.json` | 9,948 | `962842ccc3a0dfb0d2fa11525f8641730a2700bdca3da6c0b570f5b7fd16edfe` |
| `external_ids.json` | 9,948 | `2a9e59719ded81a7e972cd58ab247e2fc025bb5116c838bc08b10999d894c915` |
| `roster_events.json` | 43,449 | `76e57e9cf1bcd7c1fc0fe185b26a4df6829801b5ed458b3100781cf045591e1b` |
| `roster_intervals.json` | 25,819 | `ec8db2396d96aec760d4f618ca5d1f957bd3f2029ffcce093e9e9a0986f20703` |
| `quarantine.json` | 11,038 | `e82af81f6bd4705553e8e8b9c5942b697e9ffae6760cde0079b680a4c52509a0` |

The historical level mapping rehashes to
`aa0239fc0823f5b18dfd499335851aed578082a35280645dc0a0129b41d3d6b2`.
Every annual result team/date resolves to one dated identity affiliation. The
identity snapshot's broader quarantine inventory does not create a gap in any
of the 202 admitted 2025 MiLB teams or their dated result dimensions.

The four wrapper-bound producer files also match literally:

| Producer | SHA-256 |
|---|---|
| `scripts/acquire_milb_training_history.py` | `e79bc7e2ae4fdd69d11c0ec29ec3a1b9d50c624b29654a2d9f79143f8c6290df` |
| `src/baseball_forecast/annual_rollup.py` | `d867acbb1227f0c3ca6165e08f943488016ca8f7e9c94d5c7ca4e164aeab1bf0` |
| `src/milb_engine/ingest.py` | `2d9fa36ea25426a2420d81e98b4c52636ab19937db0eb79868676e69015478fb` |
| `src/milb_engine/statsapi_milb.py` | `0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e` |

All 12 acquisition-record hashes, snapshot ids, manifest hashes, command
windows, five-sport schedule windows, state labels, and lifecycle inventories
match the wrapper:

| Month | Snapshot suffix | Manifest SHA-256 | Record SHA-256 | Pending | Source state |
|---:|---|---|---|---:|---|
| 01 | `3b159ebf2a4d1c80` | `2aaa8ec09a892a58ffc4998ed90a6091695e9619652cb2ea1d773aa4952c2b28` | `79c330934dcf6cefdc7bad6935ba6491226b15da54ee4fe2640d1899489e7348` | 0 | complete |
| 02 | `020546d21efa647c` | `8ce339f9f75ddcc2d142b16f8c40ea2dbf032690b4e8f026cfad9b9b4f192d60` | `a20a678d62536d0b222308ea425c68902d33a5989c19783fd0f0a17842c09a0d` | 0 | complete |
| 03 | `249d2c5df43d772f` | `947993067c5391793b7348d611e490b9df2c650a48a3ac7a775500c26aea5607` | `2b29e6cb19ac95b814f50d10b711c7b6c80b26d84c6ef2201fbb0334b9df9f0b` | 5 | pending lifecycle |
| 04 | `0b5e72dbd7ccc938` | `76f3cc8381759181d6d97a1db59d468c4bdd80947e12ce7b80b72abb3dd136c7` | `742450bbc764811293a877e3d6f2492d06e8995770f1fe94b5833a2912f9c0ab` | 19 | pending lifecycle |
| 05 | `ea3a05689af9ed14` | `61c59a0c768550e54c2d0ad36a4f2479bf385af036b9da5f1c35cf99d8afa3ff` | `abb97d67356a4223ec50e2cef9e2156a5fee87b3eb99222f4f909d365031ef50` | 11 | pending lifecycle |
| 06 | `5065d7f524180681` | `c29ccd2a55f04deea51097a3bd5dc0059310ebde49b39f63a07ead33ae4b3db2` | `1a4329dffcedd220ade341e53ba16dd42e62338c0005fe19e418969ba9146a70` | 14 | pending lifecycle |
| 07 | `3fdb5e8f496a0be2` | `7a121e0cdd66f0efa7211e49a4dbba088d467d4590d9bcf743d3d352671f7e1f` | `3c3ad86eb268e797c49472f214f66b6ed761d56623e3dd3d44df4fe1edf1c0b2` | 31 | pending lifecycle |
| 08 | `0caabbb64eed3b47` | `cb8bb0fc795014b5bc39b50c6e267665013ab7e294fd0e16b1b258fb8349cdde` | `0fba5366842b8dda40062f4c47339bb910f94a3f02de856e3b07b820cfbb9ff3` | 1 | pending lifecycle |
| 09 | `4a2b9f353cc2739a` | `33db0e9d6c6d08cdc194841af6cc65028515e67af58b7d8036accbf85cadb2d4` | `b90e81a8a310c32f840ad2198b22bc6dfb58e03ed17ed53a63b8ec90dae3d963` | 0 | complete |
| 10 | `b18673c75cb517cc` | `f0fe487db94a10483522f36fb03cb9d4587e68811561b186f75fceffcc9f5a0e` | `f65d94a6856d05fd4c8b9bc157e1862b6bc89c6023b70c5f9b8d50370de4171f` | 0 | complete |
| 11 | `0ea7e6590543b430` | `6d69c36f4168b4afab0998ebfa610c94019130990977d10ddbc5070fdd6ee0d7` | `ac0377f109e61442b5f99c30ea74c8b1a8ce66fdc11e64b15852cb59bc210159` | 0 | complete |
| 12 | `da88250d691929db` | `3d6fbfa36118c2009bfe0bbe307ad370f3c84954ae5bcf20e6d1cae3dddcae31` | `e1aea80e74f3240d0a6611f1f34f606f97be28b989326ade719024931759225a` | 0 | complete |

All artifacts declared by those 12 manifests were rehashed and row-counted.
Their 60 schedule lineages equal the full-season schedule-lineage subset
exactly. The monthly snapshots contain 119 no-play game rows in aggregate and
zero player-game or population observations sourced from those no-play rows.

The full snapshot contains 10,992 source lineages: 10,725 boxscores, 202
rosters, 60 schedules, and five team-discovery responses. Adding the identity
manifest's 250 raw artifacts yields 11,242 unique referenced raw sidecars and
payloads, totaling 2,055,163,856 uncompressed bytes. Every sidecar was loaded
through the immutable raw-store validator: sidecar schema/path identity,
compressed payload readability, byte count, uncompressed payload SHA-256,
source revision, URL, retrieval timestamp, and every declared field matched.
The canonical scope and source-lineage digests of the annual and all monthly
manifests also recompute exactly.

The exact binding program and its captured PASS output are retained in the
[audit bundle](t18_corrected_2025_no_play_audit/manifest.json), specifically
[01_bindings.py](t18_corrected_2025_no_play_audit/programs/01_bindings.py) and
its [captured output](t18_corrected_2025_no_play_audit/outputs/01_bindings.output.txt).

## Organization, level, coverage, and aggregate semantics

Primary keys are unique in every canonical table. Every game has exactly one
away and one home `team_game`; side ids, raw references, organization ids, and
levels agree. Every player-game row joins to a played terminal game, its team
dimension, and the same authenticated boxscore. No player-game row is sourced
from a no-play game.

The 180 coverage rows are the exact Cartesian product of 30 identity
organizations and these six levels. Every cell is `observed`, covers the full
2025 window, and has `season_outcome_complete: true`:

| Level | Teams | Team-games | Coverage cells | Batting aggregates | Pitching aggregates |
|---|---:|---:|---:|---:|---:|
| AA | 30 | 4,186 | 30 | 786 | 1,041 |
| AAA | 30 | 4,510 | 30 | 1,012 | 1,418 |
| Complex | 30 | 1,786 | 30 | 760 | 956 |
| DSL | 52 | 2,974 | 30 | 983 | 1,205 |
| High-A | 30 | 3,994 | 30 | 804 | 1,062 |
| Single-A | 30 | 4,000 | 30 | 927 | 1,232 |

Independent grouping reproduces every coverage counter. Totals are 21,360
unique games within organization-level cells, 21,450 expected/eligible and
observed team-games, 21,122 completed games within cells, and zero partial,
missing, unexpected, unresolved, or quarantined counts. The difference between
the unique-game and team-game denominators is expected when both sides occupy
the same organization-level cell. Roster expected and observed team counts
also match the 202 discovered teams in every cell.

All 5,272 batting and 6,914 pitching aggregates independently regroup exactly
from their player-game rows. For every row, observed and complete game counts
agree, all observed-game/outcome/season flags are true, and aggregation scope
is `full_season`. The wrapper's regular-season counts independently reproduce
as 10,508 played games, 202 teams, and all 30 organizations.

These canonical claims are tied to the retained
[02_canonical_semantics.py](t18_corrected_2025_no_play_audit/programs/02_canonical_semantics.py)
and its [captured output](t18_corrected_2025_no_play_audit/outputs/02_canonical_semantics.output.txt).

### Correct Complex and DSL dimensions

The authenticated sport-16 team response has payload SHA-256
`f0411d429824ae330bffb0b62b31c0226b2b4b04f9a29d6cb44c2c489e0b6770`
and contains exactly 82 teams. Source league/team text independently divides
them into 30 Complex and 52 DSL teams. Their dated identity affiliations are
the intentionally broad `Rookie` level, while the source-backed subtype is
preserved in the canonical results. Both subtypes cover all 30 organizations,
and none of their 3,904 annual aggregates is incomplete.

Representative raw-backed checks also agree:

- Complex game 807144 (`2025-07-22`, Final) is FCL Phillies versus FCL
  Yankees. Its schedule payload is
  `862c2bb339688646fed225c76e3e2a6498e5a59ad086f68e15587d4a1d906d2b`
  and boxscore payload is
  `ec9d772bbebffb526e19f23a554db5d9cf0fa47a541e3261aa0562277a3316fd`.
- DSL game 811218 (`2025-08-19`, Final) is DSL Mariners versus DSL White Sox.
  Its schedule payload is
  `ae23682f26b18aa149c6633d52114be53332c86c380da9fb224e48a967db1e97`
  and boxscore payload is
  `cf05a9ef95f1bf0b46c5150a1f7021677c2b4c4fd5bd9bd94cb5b7c5ff35fbcf`.

Both examples have one dated organization affiliation per team and preserve
the source-backed subtype instead of collapsing to `Rookie`.

The source-backed check is retained in
[06_complex_dsl_source_check.py](t18_corrected_2025_no_play_audit/programs/06_complex_dsl_source_check.py)
and its [captured output](t18_corrected_2025_no_play_audit/outputs/06_complex_dsl_source_check.output.txt).

## Lifecycle reconciliation

Reparsing the 60 authenticated schedule payloads produced 11,241 source
variants. A fresh offline lifecycle resolution selected the same 10,725 game
identities and reproduced `lifecycle.json` byte-for-value: 480 linked lifecycle
records, one strict final-state alias, and zero pending rows.

The monthly pending inventories total 81 distinct game ids (5, 19, 11, 14, 31,
and 1 in March through August). The wrapper's 81 resolutions equal that union
exactly, including every source reference and final canonical game id. Of those
terminal annual outcomes, 74 are played (73 `Final`, one `Completed Early`) and
seven are explicitly `Cancelled` no-play outcomes. Thus `annual_final` in the
wrapper records terminal lifecycle resolution; it does not silently relabel
the seven cancellations as played performance.

The lifecycle and replay claims are retained in
[05_lifecycle_no_play_replay.py](t18_corrected_2025_no_play_audit/programs/05_lifecycle_no_play_replay.py)
and its [captured output](t18_corrected_2025_no_play_audit/outputs/05_lifecycle_no_play_replay.output.txt).

## No-play cleanup and game 786622

The corrected annual snapshot contains 119 no-play games: 117 `Cancelled` and
two `Postponed`. Every one has `is_complete: false`, `is_partial: false`,
`is_no_play: true`, `completion_status: not_played`, and
`performance_status: not_played`. Their 238 team rows are retained with
`outcome_complete: false` and zero numeric result fields.

All 119 games were independently replayed from their authenticated selected
schedule variant and boxscore through the exact pinned normalizer. Every replay
reproduced the stored game and two team rows and emitted no player-game row,
population observation, or quarantine. Across those raw boxscores, 7,143
player objects are intentionally suppressed. Only game 786622 contains
nonempty player stat shells: 20 batting and two pitching, all accepted as the
pinned zero/carryover no-play shape. No no-play raw source produced a silent
conflict under the pinned behavior.

For game 786622, the authenticated August sport-14 schedule states
`Cancelled`, reason `Rain`, with final abstract state but cancellation-specific
codes, and source teams 436 and 3705. The canonical row remains a no-play game;
its game and team rows are unchanged from the failed snapshot while all player
and population claims from that box are absent.

| Raw evidence | Payload SHA-256 | Sidecar SHA-256 | Compressed-file SHA-256 |
|---|---|---|---|
| August sport-14 schedule | `c057c5bc2c477e122e61393b7ae5edb8c6e0085a4fc063ee1fedb682458e0147` | `a7a8bfa71061a6a0ea879944f7e7329a825e1d04dcae62ba1ce6571994d6e5fd` | `c15499953309ce901cc222027e1227c4ccd239261b7395b08f593c14eef00a93` |
| game 786622 boxscore | `fdeaefe2e425b33a4d8605b7cec744d087069f9cb4e7dd87f7a147ae762538b3` | `ea5d6478705174de0a3c2430b50a285460753cebd86b7a2483e70b8d1c0ca756` | `05ae9f1197f0edb32a9de3a02876fcbf50238d0194d2cbf33f383e8e5d8a8483` |

The monthly no-play invariants are also retained in
[07_monthly_no_play_invariants.py](t18_corrected_2025_no_play_audit/programs/07_monthly_no_play_invariants.py)
and its [captured output](t18_corrected_2025_no_play_audit/outputs/07_monthly_no_play_invariants.output.txt).

## Exact failed-to-corrected delta

The failed and corrected manifests differ only in `snapshot_id`, `counts`, and
artifact inventory. Their request scope, all 10,992 lineages, lineage digest,
60 schedule windows, lifecycle evidence, coverage, incomplete/quarantine
inventories, and the `team`, `game`, and `team_game` artifacts are identical.

| Grain | Failed | Corrected | Independently observed delta |
|---|---:|---:|---|
| player-game batting | 200,516 | 200,496 | removed exactly 20 zero, incomplete rows from game 786622; no additions or modified retained rows |
| player-game pitching | 84,183 | 84,181 | removed exactly two zero, incomplete rows from game 786622; no additions or modified retained rows |
| player-season batting | 5,274 | 5,272 | 18 affected keys retained with observed count reduced by one and completeness restored; two zero-only keys removed |
| player-season pitching | 6,914 | 6,914 | two affected keys retained with observed count reduced by one and completeness restored |
| population | 12,068 | 12,067 | 4,187 retained keys lose only no-play observations; one no-play-only key removed |

The two removed batting-only aggregate keys are:

- `person-21346caf-caf5-5421-99e4-8a55f587cc18` /
  `team-c9dfa71d-8823-57f0-84ff-d24b55667a2b` /
  `org-2e1b3186-abc5-5963-bbba-d74c01adc52f` / 2025 / Single-A;
- `person-47357601-840e-57e5-8406-5753b1e1758c` /
  `team-4756bbce-8833-572f-924c-37ac04f1445e` /
  `org-a7ae9a97-7b0d-51cf-aec1-4059f4653ac0` / 2025 / Single-A.

Each was previously one observed, zero complete game with all numeric totals
zero. For the 20 retained affected aggregates, complete-game counts and every
numeric field are unchanged; observed-game counts decrease by one and all
three completeness flags change from false to true. There are no unrelated
annual-row differences. Global totals for all 15 batting and eight pitching
numeric fields are identical before and after, proving played totals were not
changed.

Population comparison finds no added row, lineage, or observation. Exactly
7,143 `game_result` observations and corresponding lineages were removed from
4,187 retained keys plus one deleted key. The removed raw set equals the 119
no-play boxscore set exactly; none belongs to a played game, and no roster,
status, or eligibility evidence was removed. Four retained rows expose an
earlier valid observation date after their later no-play observation is
discarded. The sole deleted population key is
`person-0a921cf6-26f2-5a6a-a4a8-e860fb82e163` /
`team-120549e1-4e44-56fe-b09a-3688a03dc97d` / 2025, whose only observation was
the no-play game 781558. The corrected population contains no no-play lineage,
and every remaining `game_result` observation points to a played terminal game.

The player/annual comparison and population-preservation checks are retained in
[03_player_annual_delta.py](t18_corrected_2025_no_play_audit/programs/03_player_annual_delta.py),
[04_population_preservation.py](t18_corrected_2025_no_play_audit/programs/04_population_preservation.py),
and their [captured outputs](t18_corrected_2025_no_play_audit/outputs/03_player_annual_delta.output.txt)
and [population output](t18_corrected_2025_no_play_audit/outputs/04_population_preservation.output.txt).

## Retained audit evidence

The seven successful read-only programs above were mechanically extracted from
the exact correlated rollout. The [manifest](t18_corrected_2025_no_play_audit/manifest.json)
binds each original tool ordinal and call ID, program SHA-256, captured-output
SHA-256, and the three principal input pins. The source `exec_command` result
provided one merged output stream, so each output file preserves the exact
captured stdout/stderr evidence without inventing a stream split.

| Evidence | Retained program | Captured output | Output SHA-256 |
|---|---|---|---|
| wrapper/monthly/identity/artifact and 11,242 raw bindings | [01_bindings.py](t18_corrected_2025_no_play_audit/programs/01_bindings.py) | [output](t18_corrected_2025_no_play_audit/outputs/01_bindings.output.txt) | `fdcf8703676aa1aa28956c6083c15658f7d4d20beaee4a783e73e5a125375404` |
| canonical joins, affiliations, coverage, annual totals, population source checks | [02_canonical_semantics.py](t18_corrected_2025_no_play_audit/programs/02_canonical_semantics.py) | [output](t18_corrected_2025_no_play_audit/outputs/02_canonical_semantics.output.txt) | `f64f65c992962d2ef5be1830fb10d927b42d1a57c1b641a9656bbfd8eaa76a70` |
| player-game and annual delta/preservation | [03_player_annual_delta.py](t18_corrected_2025_no_play_audit/programs/03_player_annual_delta.py) | [output](t18_corrected_2025_no_play_audit/outputs/03_player_annual_delta.output.txt) | `eb4c29cbcc9a4f19b678b382f3b0dec553c7e9e39ff4353ccb99679e59d72b73` |
| population delta and no-play raw-set preservation | [04_population_preservation.py](t18_corrected_2025_no_play_audit/programs/04_population_preservation.py) | [output](t18_corrected_2025_no_play_audit/outputs/04_population_preservation.output.txt) | `c05cf8ce49dc1c017d635b3587276257e6c9d530da4849f7a26febe83a7caadc` |
| lifecycle resolution and 119 no-play replays | [05_lifecycle_no_play_replay.py](t18_corrected_2025_no_play_audit/programs/05_lifecycle_no_play_replay.py) | [output](t18_corrected_2025_no_play_audit/outputs/05_lifecycle_no_play_replay.output.txt) | `36c7d65c20cbd7d2ee3e287e9e865b1870c7dc2b8109c3f476b72216730ff09f` |
| source-backed Complex/DSL dimensions | [06_complex_dsl_source_check.py](t18_corrected_2025_no_play_audit/programs/06_complex_dsl_source_check.py) | [output](t18_corrected_2025_no_play_audit/outputs/06_complex_dsl_source_check.output.txt) | `389c2154ce130b39954adc2d14e4c26f4dce322bf9f99c4db4a7fad1596c8b64` |
| monthly no-play invariants | [07_monthly_no_play_invariants.py](t18_corrected_2025_no_play_audit/programs/07_monthly_no_play_invariants.py) | [output](t18_corrected_2025_no_play_audit/outputs/07_monthly_no_play_invariants.output.txt) | `c5e4fc43b7112835109991316d708a9b8c089cb01fc4bd3f61b559fe527739c0` |

The exact reproduction command for the retained bundle is:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/evidence/t18_corrected_2025_no_play_audit/run_audit.py
```

The runner checks the retained file and input-pin hashes, then invokes each program directly
with the current interpreter from the repository root, without shell, network,
or data-write operations. T03 packages this command; T04 owns the independent
full rerun.

## T05 supplementary coverage check

T04's **FAIL** remains retained verification history: it found that the
original seven-program bundle had not executed either failed-snapshot artifact
binding or monthly no-play numeric-shell checks. T05 does not rewrite that
history or claim that those checks ran previously. It adds the standalone
[supplementary verifier](t18_corrected_2025_no_play_audit/verify_supplement.py)
and [supplemental manifest](t18_corrected_2025_no_play_audit/supplemental_manifest.json)
to close those two executable coverage gaps. Independent verification and
final acceptance remain required.

The supplemental program SHA-256 is
`5aa629687d2d48ec774c242234e0f0bf3671b7e4cf3d6da2dd8547966f1316d0`.
Its manifest binds this program and literal T02 review pins for the current
wrapper, corrected and failed manifests, four preservation aliases/wrappers,
and all 12 monthly manifests and acquisition records. The program first
authenticates the failed manifest and all 12 declared artifacts, then compares
the 13 failed-snapshot files byte-for-byte with the before-no-play archive and
authenticates preservation aliases. Before reading any monthly team rows, it
authenticates the current wrapper, corrected manifest and all declared
artifacts, every literal monthly manifest/record pin, and every monthly
artifact.

It requires the canonical `team_game` schema to consist of eight metadata
fields and 16 performance fields; an `_empty` placeholder is permitted only
for a zero-row month with no no-play games. Every no-play game must have two
team rows with `outcome_complete: false`; every performance value must be a
non-bool, non-null, finite numeric zero. Unknown columns, missing values,
booleans, non-finite values, nonzero values, and cardinality failures raise an
assertion and return nonzero.

Exact invocation from the repository root:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/evidence/t18_corrected_2025_no_play_audit/verify_supplement.py
```

Observed result: exit 0. The deterministic JSON stdout SHA-256 was
`83d5192d75e946e9c3545afe5808cddb8d60efb58c8123e79f000990eddc36bc`;
the four known PyArrow cache-probe warnings were stderr SHA-256
`a75ed675cc9c5ed6bb8431bfed04365d72e9c22281e713fd1a9d4196a13f7aed`.
The following structured summary is convenient for reading. The complete
stdout JSON object follows it, with only insignificant JSON whitespace
compacted; its keys and values match the bytes covered by the digest above.

```json
{
  "current_and_monthly_no_play": {
    "corrected_snapshot_artifacts": 12,
    "metadata_fields": [
      "game_id",
      "level_id",
      "organization_id",
      "outcome_complete",
      "raw_artifact",
      "season",
      "side",
      "team_id"
    ],
    "numeric_fields": [
      "at_bats", "base_on_balls", "caught_stealing", "doubles", "hits",
      "home_runs", "plate_appearances", "rbi", "runs", "sac_bunts",
      "sac_flies", "stolen_bases", "strike_outs",
      "team_pitching_earned_runs", "total_bases", "triples"
    ],
    "monthly": [
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 0, "month": 1, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-3b159ebf2a4d1c80"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 0, "month": 2, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-020546d21efa647c"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 40, "month": 3, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-249d2c5df43d772f"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 1410, "month": 4, "no_play_games": 5, "no_play_team_rows": 10, "numeric_values_checked": 160, "snapshot_id": "milb-2025-2025-0b5e72dbd7ccc938"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 1939, "month": 5, "no_play_games": 20, "no_play_team_rows": 40, "numeric_values_checked": 640, "snapshot_id": "milb-2025-2025-ea3a05689af9ed14"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 2362, "month": 6, "no_play_games": 21, "no_play_team_rows": 42, "numeric_values_checked": 672, "snapshot_id": "milb-2025-2025-5065d7f524180681"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 2247, "month": 7, "no_play_games": 25, "no_play_team_rows": 50, "numeric_values_checked": 800, "snapshot_id": "milb-2025-2025-3fdb5e8f496a0be2"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 2055, "month": 8, "no_play_games": 38, "no_play_team_rows": 76, "numeric_values_checked": 1216, "snapshot_id": "milb-2025-2025-0caabbb64eed3b47"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 702, "month": 9, "no_play_games": 10, "no_play_team_rows": 20, "numeric_values_checked": 320, "snapshot_id": "milb-2025-2025-4a2b9f353cc2739a"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 0, "month": 10, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-b18673c75cb517cc"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 0, "month": 11, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-0ea7e6590543b430"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 0, "month": 12, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-da88250d691929db"}
    ],
    "totals": {
      "games": 10755,
      "no_play_games": 119,
      "no_play_team_rows": 238,
      "numeric_values_checked": 3808,
      "conflicting_rows": 0
    }
  },
  "failed_snapshot_and_preservation": {
    "failed_snapshot_artifacts": 12,
    "failed_snapshot_files_compared": 13,
    "preservation_aliases": 4
  },
  "result": "PASS"
}
```

```json
{
  "current_and_monthly_no_play": {
    "corrected_snapshot_artifacts": 12,
    "metadata_fields": [
      "game_id",
      "level_id",
      "organization_id",
      "outcome_complete",
      "raw_artifact",
      "season",
      "side",
      "team_id"
    ],
    "monthly": [
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 0, "month": 1, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-3b159ebf2a4d1c80"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 0, "month": 2, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-020546d21efa647c"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 40, "month": 3, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-249d2c5df43d772f"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 1410, "month": 4, "no_play_games": 5, "no_play_team_rows": 10, "numeric_values_checked": 160, "snapshot_id": "milb-2025-2025-0b5e72dbd7ccc938"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 1939, "month": 5, "no_play_games": 20, "no_play_team_rows": 40, "numeric_values_checked": 640, "snapshot_id": "milb-2025-2025-ea3a05689af9ed14"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 2362, "month": 6, "no_play_games": 21, "no_play_team_rows": 42, "numeric_values_checked": 672, "snapshot_id": "milb-2025-2025-5065d7f524180681"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 2247, "month": 7, "no_play_games": 25, "no_play_team_rows": 50, "numeric_values_checked": 800, "snapshot_id": "milb-2025-2025-3fdb5e8f496a0be2"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 2055, "month": 8, "no_play_games": 38, "no_play_team_rows": 76, "numeric_values_checked": 1216, "snapshot_id": "milb-2025-2025-0caabbb64eed3b47"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 702, "month": 9, "no_play_games": 10, "no_play_team_rows": 20, "numeric_values_checked": 320, "snapshot_id": "milb-2025-2025-4a2b9f353cc2739a"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 0, "month": 10, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-b18673c75cb517cc"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 0, "month": 11, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-0ea7e6590543b430"},
      {"artifacts_authenticated": 12, "conflicting_rows": 0, "games": 0, "month": 12, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "snapshot_id": "milb-2025-2025-da88250d691929db"}
    ],
    "numeric_fields": [
      "at_bats", "base_on_balls", "caught_stealing", "doubles", "hits",
      "home_runs", "plate_appearances", "rbi", "runs", "sac_bunts",
      "sac_flies", "stolen_bases", "strike_outs",
      "team_pitching_earned_runs", "total_bases", "triples"
    ],
    "totals": {"conflicting_rows": 0, "games": 10755, "no_play_games": 119, "no_play_team_rows": 238, "numeric_values_checked": 3808}
  },
  "failed_snapshot_and_preservation": {"failed_snapshot_artifacts": 12, "failed_snapshot_files_compared": 13, "preservation_aliases": 4},
  "result": "PASS"
}
```

## Verification performed

The correlated source-audit rollout recorded successful read-only programs run
from the repository root after:

- authenticating the wrapper, annual record, corrected and failed manifests,
  all corrected/monthly/identity artifacts, all canonical scope and lineage
  digests, all code/mapping pins, and all 11,242 raw objects;
- checking every canonical primary key, game/team/player join, dated
  affiliation, coverage cell/counter, annual regrouped total, and population
  source inventory;
- rebuilding the complete schedule lifecycle graph and replaying all 119
  no-play raw games; and
- comparing every player-game, annual, and population key between the failed
  and corrected snapshots.

The exact source bodies, successful outputs, provenance ordinals, and hashes are
listed in the retained audit bundle above. T03 did not rerun the full bundle;
the independent T04 task owns that reproduction.

The focused authenticated source replay also passed:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q \
  tests/ingest/test_milb_no_play_shells.py::test_authenticated_786622_replay_excludes_the_preserved_no_play_shells
```

```text
1 passed in 1.00s
```

T03's exact verification command was:

```bash
set -eu
test -s docs/evidence/t18_corrected_2025_no_play_audit/manifest.json
test -s docs/evidence/t18_corrected_2025_no_play_audit/run_audit.py
test -s docs/evidence/t18_corrected_2025_no_play_review.md
```

Result: exit 0; all three checks passed and the command produced no output.

## Limits

- Verification was offline. The retained audit programs made no network request,
  acquisition, writer-lock, or full 10,725-boxscore replay. They did
  authenticate every referenced raw object and fully replay all 119 no-play
  games plus the complete schedule lifecycle graph. This execution detail is
  not a phase-wide claim about all `var` operations.
- The pinned no-play normalizer intentionally permits six named finite
  team-rate carryover fields without independently range-validating their
  magnitude. All actual 2025 no-play raws replay without conflict, but this
  review does not generalize that result to hypothetical future payloads.
- Mutable 2024 acquisition was not read as frozen evidence. The concurrent
  completion-collector files were not audited or changed.
- Active unrelated work can change the final workspace fingerprint; later
  orchestration acceptance must bind the workspace it actually accepts.

## Changed files

- `docs/evidence/t18_corrected_2025_no_play_review.md`.
- `docs/evidence/t18_corrected_2025_no_play_audit/` containing the manifest,
  runner, seven retained programs, and seven captured outputs.
