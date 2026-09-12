# Core storage, transport, and time contracts

`baseball_core` implements PLAN C1–C4 and D2 without importing a baseball domain.
The canonical table registry fixes grain/uniqueness names, while every source observation
carries effective, available, and retrieved UTC instants, an immutable revision/hash,
explicit units, availability provenance, and a non-conflating missingness state.

Strict as-issued selection requires both `effective_at <= cutoff` and a known
`available_at <= cutoff`. Unknown issue time is never substituted with event time.
Retrospective selection is labeled separately and requires two explicit cutoffs: the
historical decision cutoff limits `effective_at`, while `snapshot_cutoff` limits
`retrieved_at`. This permits a pinned 2026 archive to reconstruct 2020 events without
admitting post-2020 events or downloads made after that archive snapshot. Retrospective
selection has no implicit snapshot default. Strict selection remains governed by known
publication time, so a later archive snapshot cannot rescue unknown or late publication.
Callers must pass an `AsOfMode` member rather than an unvalidated string. Source precedence
is applied before choosing the latest eligible provider revision.

Raw response bytes are gzip-compressed and content-addressed below `raw/`; their JSON
sidecars retain the uncompressed SHA-256, byte count, retrieval instant, revision, content
type, and request URL. Parquet normalization is an injected interface with a declared
Arrow schema and canonical uniqueness validation. Candidate DuckDB snapshots materialize
Parquet rows into internal immutable tables, so published reads do not retain candidate
paths or depend on mutable or unmanifested external files. DuckDB files are built only inside
candidate releases and opened read-only after publication. SQLite records small job and
artifact state, not analytical rows.

Writers take exclusive local catalog locks. A release is published by verifying every
manifest artifact, moving the complete candidate into immutable `releases/`, and atomically
replacing `CURRENT.json`. A reader resolves that pointer once, so it can continue using an
old complete release while another candidate is written or a new release is published.

Runtime roots resolve in this order: explicit `--root`, `MLB_PLATFORM_ROOT`, then
`var/mlb-platform` relative to the current working directory. All artifact and report paths
must be relative and contained by the resolved root; candidates from another scratch root
cannot be published into it.

Transport requires a source and endpoint admitted by `config/sources.yaml`. It validates
HTTPS host, port and endpoint path before any call, manually policy-checks redirects, caps
attempts and all redirects/retries within one elapsed-time budget, and stops immediately on
denial statuses. A configured token bucket enforces the source rate and burst across every
request attempt, including redirects and retries. Requests ask for identity encoding by
default and reject unsupported response encodings. `Content-Length` measures wire bytes;
the endpoint response-size cap independently bounds both wire bytes and decoded bytes.
Network, wall clock, monotonic clock and sleep are injected. Offline mode reads only an
explicitly named cache artifact after full sidecar/payload verification and otherwise fails
before the network adapter is invoked.
