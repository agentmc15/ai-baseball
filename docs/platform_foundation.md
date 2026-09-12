# Platform foundation

## Python and dependency policy

This scaffold supports CPython 3.12 only. It is created and verified locally with
CPython 3.12.7. Python 3.12 remains in upstream security support through October 2028;
see the [official Python versions policy](https://devguide.python.org/versions/).
`pyproject.toml` pins direct runtime and development dependencies;
`requirements.lock` records the exact resolved installation used for the local `.venv`.

Create the environment with:

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e '.[dev]'
```

## Layer boundary

`baseball_core` has no platform-domain dependencies. `mlb_engine` and `milb_engine`
depend on core only. `development_bridge` may depend on core and both engines;
`baseball_forecast` may consume the bridge and lower-layer artifacts; `baseball_app`
orchestrates all lower layers. The static checker deliberately reads source without
importing it and rejects package roots outside this repository.

## Responsibility roles

The plan defines 14 responsibility roles, not a 14-agent runtime requirement:

1. Architect (Astra planning) — scope and cross-domain decisions.
2. Data-source scout — source admission, rights, coverage and fallback.
3. Platform engineer — packaging, storage/time contracts and layers.
4. Data engineer — adapters, backfills, revisions and reconciliation.
5. Identity steward — dated people/team/affiliate resolution.
6. Baseball analyst — count semantics, context and legacy regression.
7. Hitting modeler — hitter skill and tracking challengers.
8. Pitching modeler — pitcher skill, workload/roles and arsenal.
9. Development modeler — translations, arrivals and career paths.
10. Simulation engineer — game, season and roster scenarios.
11. Product engineer — query service, API and analyst experience.
12. Independent test author — frozen fixtures and adversarial controls.
13. Independent red team — audits, reproductions and release verdicts.
14. Release engineer — orchestration, recovery, CI and runbooks.

Each role hands its own evidence to the dependent task; independent auditors do not
approve their own implementation repairs.
