# T04 corrected 2025 MiLB retained-audit reproduction

Date: 2026-09-07  
Kit: `mlb-corrected-2025-review`  
Task: `T04`  
Run: `2026-09-07-037a`

## Outcome

**FAIL — retained-evidence coverage, not a contradictory data result.** The exact
retained runner completed with exit 0, all seven child programs completed with
exit 0, all three literal input pins matched, and every reproduced substantive
payload matched the corresponding retained payload byte for byte after the
retained Arrow cache-probe warnings were separated from stdout.

The reproduced values support the corrected snapshot's binding, canonical
semantics, no-play cleanup, lifecycle, Complex/DSL, and aggregate results.
However, the retained bundle does not execute two checks needed by its own
claims: it does not test numeric fields in monthly no-play team rows, and it
does not authenticate the failed snapshot artifacts consumed by the delta
programs against the pinned failed-snapshot manifest. Those are reproducibility
gaps that must return to the evidence owner; T04 did not add or repair audit
logic.

This report is an independent reproduction result for corrected 2025 annual
aggregate source evidence only. It is not final acceptance and makes no claim
of strict chronology coverage, full 2010-2025 readiness, T18 completion,
training readiness, or model quality.

## Exact execution and pins

The retained command was run from the repository root exactly as specified:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/evidence/t18_corrected_2025_no_play_audit/run_audit.py
```

Result: exit 0. The runner reported exit 0 for all seven programs.

| Bound input | Observed SHA-256 | Result |
|---|---|---|
| annual wrapper `var/mlb-platform/training/annual/milb/2025/manifest.json` | `a9a071ed088bdc65b9da7409d673da4cb6dd7f28ab76774bab3fe3c9f84264a1` | exact literal pin |
| corrected snapshot manifest `milb-2025-2025-bd9cb1795fc2cec1` | `fa098c069c28d9b3b26dad26997d98aead72aa288241efb9a4a040845b690161` | exact literal pin |
| failed snapshot manifest `milb-2025-2025-7739fa586423c8a2` | `bd3186f1b6a6a926239562ef4d07b1af9778a9cbf4b0a22e25bd5dc5fd9065bc` | exact literal manifest pin; artifact-binding gap described below |

Additional execution bindings:

| Evidence | Observed SHA-256 | Result |
|---|---|---|
| retained audit manifest | `59e76719b33ff65444a9eec95c7b0f9f4c08d671aa4fdf6378ecbfc4ef3131c6` | observed |
| retained runner | `37a3a0d43e254768e9e621c7828be6ec1da97350d8dd175ba3a6def4f7ca8d87` | observed |
| correlated source rollout | `dc5889153798d6fd20091b5e927cb96664c80f6c6925549be1f9644e5dd98940` | exact manifest binding |
| bound main producer `src/milb_engine/statsapi_milb.py` | `0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e` | exact wrapper binding |

## Retained-source and rerun fidelity

For each manifest call id, the original `exec_command` record was read directly
from the bound source rollout. The decoded heredoc body hashes exactly to the
retained program hash. The decoded original result payload hashes exactly to
the retained captured-output hash. No reasoning, prompt, or unrelated rollout
content was extracted.

The original tool results merged stdout and stderr. Programs 02-07 each
retained four Arrow `sysctlbyname` cache-probe warnings before their JSON. On
this rerun those same four lines appeared on stderr with SHA-256
`a75ed675cc9c5ed6bb8431bfed04365d72e9c22281e713fd1a9d4196a13f7aed`;
their warning-free retained JSON hashes equal the runner's reproduced stdout
hashes below. Program 01 emitted no stderr; the empty-stream SHA-256 is
`e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`.

| Program | Program SHA-256 | Retained merged output SHA-256 | Reproduced substantive stdout SHA-256 | Result |
|---|---|---|---|---|
| `01_bindings.py` | `dc0947fc2a20cac0dc544d4f48000da0c2502336937a99865984b7da95e9a590` | `fdcf8703676aa1aa28956c6083c15658f7d4d20beaee4a783e73e5a125375404` | `fdcf8703676aa1aa28956c6083c15658f7d4d20beaee4a783e73e5a125375404` | exact; exit 0 |
| `02_canonical_semantics.py` | `b91d6ac8f4f96db00bb8dfad09b74405dea8e2b4fa70763042c40264ebbae420` | `f64f65c992962d2ef5be1830fb10d927b42d1a57c1b641a9656bbfd8eaa76a70` | `3a7f8824239122a3b00868724be21981fb864e36f9d38ffbac3be15ab7f71f0a` | exact after stderr separation; exit 0 |
| `03_player_annual_delta.py` | `fc015c4f25e4f51e2c93b32a43de83f3710e6b23827e6f80a41f256949b43a02` | `eb4c29cbcc9a4f19b678b382f3b0dec553c7e9e39ff4353ccb99679e59d72b73` | `8a8e8203466037eff5934743fc6a51c4db175e8637457380a56baa5dd0c1e038` | exact after stderr separation; exit 0 |
| `04_population_preservation.py` | `6e89cbaa3ced2bd5a10200a239e60f0bf87b98f81a08a3109982f0c13dc7394f` | `c05cf8ce49dc1c017d635b3587276257e6c9d530da4849f7a26febe83a7caadc` | `063a7365a580af74e89fe2e488e1d3a0ea04d742325e4c10a059c92d05ed789f` | exact after stderr separation; exit 0 |
| `05_lifecycle_no_play_replay.py` | `69f6a09bd44cd0ef68b53cc39a2ca7f2b965b9c6a1e2fee25826ef36859268c6` | `36c7d65c20cbd7d2ee3e287e9e865b1870c7dc2b8109c3f476b72216730ff09f` | `10ebd11b1e3607358dc175c736e9d7dad1cd221d6b35fcd845128c6542737f4e` | exact after stderr separation; exit 0 |
| `06_complex_dsl_source_check.py` | `707074f2331615167e9ea9b6f21ec361edb45f1704249defab8b71ba04ea7431` | `389c2154ce130b39954adc2d14e4c26f4dce322bf9f99c4db4a7fad1596c8b64` | `6f5138d6e9ed554c8b4c9457e2c1e4349cc759a45be6fc39d0034c5747e59dea` | exact after stderr separation; exit 0 |
| `07_monthly_no_play_invariants.py` | `e7d37181ce46bb2a2619064ec1c9fb86a4ae0d148866dc3d3ef66623ce9eb160` | `c5e4fc43b7112835109991316d708a9b8c089cb01fc4bd3f61b559fe527739c0` | `091788bde14654104e31268dd14fff675fb4bc5b2caaebbc2282ec86a5208396` | exact after stderr separation; exit 0 |

The runner itself validates retained program hashes, retained output hashes,
input-manifest pins, and child exit codes. It does not compare new stdout to
the retained output. The stream-level comparisons in this section are the
independent T04 substantive comparison.

Inspection also confirmed read-only fidelity. The runner launches each program
as a direct Python subprocess. The programs use local `Path`/JSON/Parquet reads
and the read-only `ImmutableRawStore.load` and `read` methods; they contain no
fetch, writer-lock, acquisition, or data-write operation. Bytecode generation
was disabled.

## Substantive results reproduced

Subject to the retained-check gaps below, the rerun reproduced these results:

- Bindings: the corrected wrapper and snapshot pins match; all declared annual,
  monthly, and identity artifacts and row counts authenticate; all 12 monthly
  records/manifests bind; 11,242 unique raw objects validate, comprising 10,725
  boxscores, 202 rosters, 60 schedules, five team responses, and 250 identity
  inputs, totaling 2,055,163,856 uncompressed bytes.
- Corrected annual shape: 202 teams, 10,725 games, 21,450 team-games, 200,496
  batting player-games, 84,181 pitching player-games, 5,272 batting annual
  rows, 6,914 pitching annual rows, and 12,067 population rows. There are
  10,606 played games and 119 no-play games.
- Canonical semantics: primary keys and joins pass; every player-game row binds
  to a played terminal game; the exact 30-organization by six-level grid has
  180 observed coverage cells, 21,450 expected/eligible/observed team-games,
  and zero partial, missing, unexpected, unresolved, or quarantine counters.
  Every annual batting and pitching row regroups from player-game rows with
  complete flags and preserved numeric totals. Regular-season counts reproduce
  as 10,508 played games, 202 teams, and 30 organizations.
- Failed-to-corrected player delta: exactly 20 batting rows and two pitching
  rows are removed, all from no-play game 786622, all incomplete and numeric
  zero; there are no added or modified retained player-game rows. Eighteen
  batting and two pitching annual keys remain with unchanged numeric and
  complete-game totals and restored completeness; two batting zero-only keys
  disappear. All unrelated annual differences are zero, and every tested
  global batting and pitching total is preserved.
- Population delta: 7,143 `game_result` observations and lineages are removed
  from 4,187 retained rows plus one deleted row. The 119 unique removed raw
  artifacts equal the full no-play raw set; zero removed observations or
  lineages belong to played games; zero no-play lineage or observation remains.
- Lifecycle and source replay: 11,241 schedule variants select the same 10,725
  games. The output contains 481 lifecycle evidence rows: 480 linked-lifecycle
  records plus one final-state alias. All 81 monthly pending game ids reconcile
  to terminal annual outcomes, 74 played and seven no-play. All 119 no-play
  games replay to the stored game/two-team shape with no player, population,
  quarantine, or silent-conflict output. Game 786622 remains authenticated as
  a rain cancellation; its schedule payload SHA-256 is
  `c057c5bc2c477e122e61393b7ae5edb8c6e0085a4fc063ee1fedb682458e0147`
  and its boxscore payload SHA-256 is
  `fdeaefe2e425b33a4d8605b7cec744d087069f9cb4e7dd87f7a147ae762538b3`.
- Complex/DSL semantics: the authenticated sport-16 response contains 82
  teams, split into 30 Complex and 52 DSL, with all 30 organizations represented
  at each level. Complex/DSL annual batting rows are 760/983, pitching rows are
  956/1,205, and incomplete counts are zero. The retained representative Final
  games 807144 (Complex) and 811218 (DSL) reproduce their source-backed subtype
  and dated affiliation evidence.
- Monthly no-play results: the 12 monthly snapshots contain 10,755 game rows in
  aggregate and 119 no-play rows. Every observed no-play game has two team rows
  marked `outcome_complete: false`; no monthly player-game row or population
  `game_result` observation is sourced from a monthly no-play game. The retained
  program does not establish that the monthly team rows' numeric fields are
  zero.

## Findings returned to the evidence owner

### 1. Monthly numeric-shell safety is claimed but not checked

The retained manifest claims that monthly no-play team rows are
"numeric-shell-safe" (`manifest.json:140`). The monthly program
(`programs/07_monthly_no_play_invariants.py:13-18`) reads `team_game` rows but
only checks that each no-play game has two rows and that both have
`outcome_complete: false`. It neither identifies numeric team fields nor tests
them for zero, and its output contains no numeric-field result. The annual
canonical program checks the corrected full-season snapshot's no-play team
numeric fields, but that does not execute the claimed check against each
monthly artifact.

Therefore the retained bundle reproduces monthly row cardinality,
incompleteness, and player/population exclusion, but not the monthly
numeric-shell-safe claim.

### 2. Delta inputs are not artifact-bound to the failed-manifest pin

The runner authenticates the failed snapshot's `manifest.json` hash, but only
the corrected snapshot's declared artifacts are rehashed by the binding
program. The delta program
(`programs/03_player_annual_delta.py:3-10`) reads four failed-snapshot player
Parquets directly. The population program
(`programs/04_population_preservation.py:4-8`) reads the failed-snapshot game
and population Parquets directly. Neither program loads the failed manifest's
artifact inventory or compares those files with its declared SHA-256 values.

Consequently, the exact delta summaries reproduced against the files currently
at the literal failed-snapshot path, but the retained execution does not bind
those consumed bytes to manifest SHA-256
`bd3186f1b6a6a926239562ef4d07b1af9778a9cbf4b0a22e25bd5dc5fd9065bc`.
It also contains no retained executable check for the review's separate claim
that all 13 failed-snapshot files equal the archive or that the preservation
wrapper aliases remain at their reported pins.

This is an evidence-binding failure, not an observed contradictory delta. T04
did not substitute an ad hoc new audit for the missing retained check.

## Limits

- The reproduction was offline and made no network request, acquisition,
  writer-lock, or `var` write. It authenticated every object in the
  11,242-member annual-plus-identity raw union and every declared monthly
  artifact, replayed the complete schedule lifecycle, and normalized all 119
  no-play games; it did not normalize all 10,725 boxscores.
- The isolated WHIP fix is not integrated. The audited main producer remains
  pinned at `0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e`.
- The pinned normalizer permits six named finite team-rate carryover fields
  without a separate magnitude-range check. The actual 119 no-play raws replay
  without conflict; this does not generalize to hypothetical future payloads.
- Mutable 2024 acquisition was not read as frozen evidence. Concurrent
  completion-collector work and unrelated workspace changes were not audited
  or modified. Untracked/ignored evidence also prevents Git from proving
  historical writer attribution.
- Later orchestration must bind the final workspace it accepts. This report is
  neither phase acceptance nor final acceptance.

## Changed files

- `docs/evidence/t18_corrected_2025_no_play_reproduction.md` only.
