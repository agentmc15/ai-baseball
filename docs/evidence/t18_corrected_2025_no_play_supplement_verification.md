# T06 corrected 2025 MiLB supplemental-audit verification

Date: 2026-09-07  
Kit: `mlb-corrected-2025-review`  
Task: `T06`  
Run: `2026-09-07-de63`

## Outcome

**PASS — both concrete T04 coverage gaps are closed.** The T05 supplement
authenticates the failed-snapshot inputs and their preserved copies before they
support delta claims, and it checks every canonical numeric performance value
in every monthly no-play team row. The independent rerun completed with exit
0, reproduced T05's exact stdout and stderr digests, and produced internally
consistent substantive counts.

The original seven-program bundle, its captured outputs, its runner and
manifest, and the T04 reproduction report still match their retained hashes.
They were therefore not rerun; T06 reuses T04's original-seven reproduction as
directed by the kit.

This is independent verification of the T05 supplemental coverage only. It is
not phase acceptance or final acceptance, and it makes no claim about strict
chronology coverage, full 2010-2025 readiness, T18 completion, training
readiness, or model quality.

## Exact supplemental execution

The prescribed command was run from the repository root exactly as follows:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/evidence/t18_corrected_2025_no_play_audit/verify_supplement.py
```

Result: exit 0.

The command was also launched as the same direct Python child process with
stdout and stderr captured in memory. The capture was parsed as JSON and
checked for month ordering, per-month and aggregate arithmetic, field scope,
artifact counts, preservation counts, and the expected PASS result. That
assessment also exited 0 and observed:

| Stream | Observed SHA-256 | T05 retained SHA-256 | Result |
|---|---|---|---|
| stdout | `83d5192d75e946e9c3545afe5808cddb8d60efb58c8123e79f000990eddc36bc` | `83d5192d75e946e9c3545afe5808cddb8d60efb58c8123e79f000990eddc36bc` | exact |
| stderr | `a75ed675cc9c5ed6bb8431bfed04365d72e9c22281e713fd1a9d4196a13f7aed` | `a75ed675cc9c5ed6bb8431bfed04365d72e9c22281e713fd1a9d4196a13f7aed` | exact |

The stderr consists of four known PyArrow cache-probe warnings caused by the
restricted host; they do not change the successful data checks.

## T05 addition bindings

| Evidence | Observed SHA-256 | Binding | Result |
|---|---|---|---|
| supplementary verifier | `5aa629687d2d48ec774c242234e0f0bf3671b7e4cf3d6da2dd8547966f1316d0` | T05 review and supplemental manifest | exact |
| supplemental manifest | `2b084b555185f0c1ecdebc7f42e8f2b2fa6b3990929408bae4846ca4cdc11837` | observed T06 binding | recorded |
| updated no-play review | `445d182c3fec7051111ac4f4dbd54e7c01b41b48786d4fd304f3aa3ac2324e2d` | observed T06 binding | recorded |
| pinned producer `src/milb_engine/statsapi_milb.py` | `0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e` | corrected annual wrapper/T04 | exact |

Static inspection confirmed that the verifier is read-only: it uses local
JSON, byte, and Parquet reads; it contains no transport, acquisition, lock, or
write operation. Every invariant failure raises before the PASS JSON can be
emitted, and the process exits nonzero.

## Original-evidence preservation

The original audit manifest's retained hashes were compared with every one of
the seven program/output pairs. The T04 report was compared with the
SHA-256 retained by its creation run. All matched:

| Evidence | Program/runner SHA-256 | Captured-output SHA-256 |
|---|---|---|
| original manifest | `59e76719b33ff65444a9eec95c7b0f9f4c08d671aa4fdf6378ecbfc4ef3131c6` | — |
| original runner | `37a3a0d43e254768e9e621c7828be6ec1da97350d8dd175ba3a6def4f7ca8d87` | — |
| `01_bindings.py` | `dc0947fc2a20cac0dc544d4f48000da0c2502336937a99865984b7da95e9a590` | `fdcf8703676aa1aa28956c6083c15658f7d4d20beaee4a783e73e5a125375404` |
| `02_canonical_semantics.py` | `b91d6ac8f4f96db00bb8dfad09b74405dea8e2b4fa70763042c40264ebbae420` | `f64f65c992962d2ef5be1830fb10d927b42d1a57c1b641a9656bbfd8eaa76a70` |
| `03_player_annual_delta.py` | `fc015c4f25e4f51e2c93b32a43de83f3710e6b23827e6f80a41f256949b43a02` | `eb4c29cbcc9a4f19b678b382f3b0dec553c7e9e39ff4353ccb99679e59d72b73` |
| `04_population_preservation.py` | `6e89cbaa3ced2bd5a10200a239e60f0bf87b98f81a08a3109982f0c13dc7394f` | `c05cf8ce49dc1c017d635b3587276257e6c9d530da4849f7a26febe83a7caadc` |
| `05_lifecycle_no_play_replay.py` | `69f6a09bd44cd0ef68b53cc39a2ca7f2b965b9c6a1e2fee25826ef36859268c6` | `36c7d65c20cbd7d2ee3e287e9e865b1870c7dc2b8109c3f476b72216730ff09f` |
| `06_complex_dsl_source_check.py` | `707074f2331615167e9ea9b6f21ec361edb45f1704249defab8b71ba04ea7431` | `389c2154ce130b39954adc2d14e4c26f4dce322bf9f99c4db4a7fad1596c8b64` |
| `07_monthly_no_play_invariants.py` | `e7d37181ce46bb2a2619064ec1c9fb86a4ae0d148866dc3d3ef66623ce9eb160` | `c5e4fc43b7112835109991316d708a9b8c089cb01fc4bd3f61b559fe527739c0` |
| T04 reproduction report | `b9df01269d2a6eae7d933c10095943ea615c0e2afed6c412c03fef0865e0e40d` | — |

These exact matches establish that T05 did not rewrite the failed T04 result or
the original evidence bundle while adding its separate supplement.

## Gap 1 — monthly numeric-shell safety

The supplement authenticates the current annual wrapper, the corrected
snapshot manifest and all 12 corrected artifacts, each of the 12 literal
monthly manifest and acquisition-record pins, and all 144 monthly declared
artifacts before reading monthly team rows.

Its numeric scope is exact. The 16 fields equal the pinned producer's 15
`_BATTING_FIELDS` keys plus `team_pitching_earned_runs`:

`at_bats`, `base_on_balls`, `caught_stealing`, `doubles`, `hits`,
`home_runs`, `plate_appearances`, `rbi`, `runs`, `sac_bunts`, `sac_flies`,
`stolen_bases`, `strike_outs`, `team_pitching_earned_runs`, `total_bases`,
and `triples`.

The eight excluded metadata fields are `game_id`, `team_id`,
`organization_id`, `season`, `level_id`, `side`, `outcome_complete`, and
`raw_artifact`. A nonempty monthly `team_game` schema must be exactly those 24
fields, so missing or unexpected fields fail. An `_empty` placeholder is
accepted only for a zero-row month with no no-play games.

For each no-play game, the verifier requires exactly two team rows and requires
`outcome_complete` to be the boolean `false`. For every performance field it
rejects booleans, nulls, non-numeric values, non-finite values, and nonzero
values. The rerun found:

| Month | Games | No-play games | No-play team rows | Numeric values checked |
|---:|---:|---:|---:|---:|
| 1 | 0 | 0 | 0 | 0 |
| 2 | 0 | 0 | 0 | 0 |
| 3 | 40 | 0 | 0 | 0 |
| 4 | 1,410 | 5 | 10 | 160 |
| 5 | 1,939 | 20 | 40 | 640 |
| 6 | 2,362 | 21 | 42 | 672 |
| 7 | 2,247 | 25 | 50 | 800 |
| 8 | 2,055 | 38 | 76 | 1,216 |
| 9 | 702 | 10 | 20 | 320 |
| 10 | 0 | 0 | 0 | 0 |
| 11 | 0 | 0 | 0 | 0 |
| 12 | 0 | 0 | 0 | 0 |
| **Total** | **10,755** | **119** | **238** | **3,808** |

Every month authenticated 12 declared artifacts. The arithmetic reproduces
exactly: 238 is two rows for each of 119 no-play games, and 3,808 is 238 rows
times 16 performance fields. No accepted row was conflicting. This closes
T04 finding 1; the prior seven-program bundle alone did not establish this
monthly numeric result.

## Gap 2 — failed-snapshot and preservation bindings

The following literal roots matched exactly:

| Input | Observed SHA-256 | Result |
|---|---|---|
| current annual wrapper | `a9a071ed088bdc65b9da7409d673da4cb6dd7f28ab76774bab3fe3c9f84264a1` | exact |
| corrected snapshot manifest | `fa098c069c28d9b3b26dad26997d98aead72aa288241efb9a4a040845b690161` | exact |
| failed snapshot manifest | `bd3186f1b6a6a926239562ef4d07b1af9778a9cbf4b0a22e25bd5dc5fd9065bc` | exact |

The failed manifest declared exactly 12 artifacts. Each live artifact matched
its declared digest before old data could be consumed. Independent `cmp -s`
and digest checks then established that those 12 artifacts and the manifest
are byte-identical to the 13 corresponding files under
`var/mlb-platform-before-no-play-replay-20260907`.

All four preservation aliases/wrappers also matched their literal review pins:

| Preservation input | Observed SHA-256 |
|---|---|
| live pre-canonical-level-repair alias | `495245212a5ab1c98b84637ff5af42a3001ea9a0c5b8abf57a7eb7bf6fce389b` |
| before-level-replay preserved wrapper | `495245212a5ab1c98b84637ff5af42a3001ea9a0c5b8abf57a7eb7bf6fce389b` |
| live pre-no-play-shell-repair alias | `01eab64ef273868cca4dee9b3eaf5bf30c88edd9f24a612bd165973677258708` |
| before-no-play-replay preserved wrapper | `01eab64ef273868cca4dee9b3eaf5bf30c88edd9f24a612bd165973677258708` |

The wrapper-bound monthly manifest and record hashes independently matched all
12 literal pairs retained by the supplement:

| Month | Manifest SHA-256 | Acquisition-record SHA-256 |
|---:|---|---|
| 1 | `2aaa8ec09a892a58ffc4998ed90a6091695e9619652cb2ea1d773aa4952c2b28` | `79c330934dcf6cefdc7bad6935ba6491226b15da54ee4fe2640d1899489e7348` |
| 2 | `8ce339f9f75ddcc2d142b16f8c40ea2dbf032690b4e8f026cfad9b9b4f192d60` | `a20a678d62536d0b222308ea425c68902d33a5989c19783fd0f0a17842c09a0d` |
| 3 | `947993067c5391793b7348d611e490b9df2c650a48a3ac7a775500c26aea5607` | `2b29e6cb19ac95b814f50d10b711c7b6c80b26d84c6ef2201fbb0334b9df9f0b` |
| 4 | `76f3cc8381759181d6d97a1db59d468c4bdd80947e12ce7b80b72abb3dd136c7` | `742450bbc764811293a877e3d6f2492d06e8995770f1fe94b5833a2912f9c0ab` |
| 5 | `61c59a0c768550e54c2d0ad36a4f2479bf385af036b9da5f1c35cf99d8afa3ff` | `abb97d67356a4223ec50e2cef9e2156a5fee87b3eb99222f4f909d365031ef50` |
| 6 | `c29ccd2a55f04deea51097a3bd5dc0059310ebde49b39f63a07ead33ae4b3db2` | `1a4329dffcedd220ade341e53ba16dd42e62338c0005fe19e418969ba9146a70` |
| 7 | `7a121e0cdd66f0efa7211e49a4dbba088d467d4590d9bcf743d3d352671f7e1f` | `3c3ad86eb268e797c49472f214f66b6ed761d56623e3dd3d44df4fe1edf1c0b2` |
| 8 | `cb8bb0fc795014b5bc39b50c6e267665013ab7e294fd0e16b1b258fb8349cdde` | `0fba5366842b8dda40062f4c47339bb910f94a3f02de856e3b07b820cfbb9ff3` |
| 9 | `33db0e9d6c6d08cdc194841af6cc65028515e67af58b7d8036accbf85cadb2d4` | `b90e81a8a310c32f840ad2198b22bc6dfb58e03ed17ed53a63b8ec90dae3d963` |
| 10 | `f0fe487db94a10483522f36fb03cb9d4587e68811561b186f75fceffcc9f5a0e` | `f65d94a6856d05fd4c8b9bc157e1862b6bc89c6023b70c5f9b8d50370de4171f` |
| 11 | `6d69c36f4168b4afab0998ebfa610c94019130990977d10ddbc5070fdd6ee0d7` | `ac0377f109e61442b5f99c30ea74c8b1a8ce66fdc11e64b15852cb59bc210159` |
| 12 | `3d6fbfa36118c2009bfe0bbe307ad370f3c84954ae5bcf20e6d1cae3dddcae31` | `e1aea80e74f3240d0a6611f1f34f606f97be28b989326ade719024931759225a` |

This closes T04 finding 2: the failed-snapshot bytes used by the retained delta
claims are now authenticated to the pinned failed manifest and to the preserved
archive, with the historical wrapper aliases separately pinned.

## Verification commands

In addition to the prescribed supplemental invocation, T06 used read-only hash
and byte comparisons. The original bundle check enumerated each program and
output from its manifest rather than relying on directory order:

```bash
shasum -a 256 docs/evidence/t18_corrected_2025_no_play_audit/manifest.json \
  docs/evidence/t18_corrected_2025_no_play_audit/run_audit.py \
  docs/evidence/t18_corrected_2025_no_play_reproduction.md \
  docs/evidence/t18_corrected_2025_no_play_audit/verify_supplement.py \
  docs/evidence/t18_corrected_2025_no_play_audit/supplemental_manifest.json \
  docs/evidence/t18_corrected_2025_no_play_review.md \
  src/milb_engine/statsapi_milb.py
jq -r '.programs[] | [.program, .program_sha256, .captured_output, .captured_output_sha256] | @tsv' \
  docs/evidence/t18_corrected_2025_no_play_audit/manifest.json
```

For every enumerated failed-snapshot artifact, its declared SHA-256 was checked
at both the live and archive paths and the pair was compared with `cmp -s`.
The manifest pair was checked the same way. The three root pins, four aliases,
and 12 monthly manifest/record pairs were independently rehashed from the
literal supplemental-manifest values. All commands exited 0.

## Limits

- Verification was offline. It performed no network request, acquisition,
  writer-lock operation, production/source edit, or `var` write.
- T06 did not rerun the expensive original seven-program/raw audit because its
  programs, outputs, runner, manifest, and T04 report are unchanged. Its broader
  substantive results and limits remain those independently recorded by T04.
- The numeric check establishes the present authenticated monthly Parquet
  fields and values. It does not generalize to hypothetical future schemas or
  payloads, and frozen evidence was not mutated to inject negative cases.
- The original T04 FAIL remains immutable history. T05/T06 close only its two
  stated executable coverage gaps; they do not retroactively make those checks
  part of the original seven-program execution.
- The evidence and `var` trees are ignored or untracked, so current hashes prove
  present bytes and preservation equality, not historical writer attribution.
  Later orchestration must bind the final workspace it accepts.

## Changed files

- `docs/evidence/t18_corrected_2025_no_play_supplement_verification.md` only.
