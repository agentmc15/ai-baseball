"""DuckDB snapshot construction helpers.

Parquet inputs are materialized into the candidate database.  Persisted views with
absolute candidate paths would break when the candidate directory is atomically moved.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Mapping

import duckdb

from .paths import contained_path


@contextmanager
def candidate_duckdb(candidate_dir: Path, name: str = "analytics.duckdb") -> Iterator[duckdb.DuckDBPyConnection]:
    path = contained_path(candidate_dir.resolve(strict=False), name)
    if path.exists():
        raise FileExistsError(f"candidate database already exists: {path}")
    connection = duckdb.connect(str(path))
    try:
        yield connection
        connection.execute("CHECKPOINT")
    finally:
        connection.close()


def materialize_parquet_tables(connection: duckdb.DuckDBPyConnection, tables: Mapping[str, Path]) -> None:
    for name, path in tables.items():
        if not name.isidentifier():
            raise ValueError(f"unsafe table name: {name}")
        escaped_path = str(path.resolve()).replace("'", "''")
        connection.execute(
            f'CREATE OR REPLACE TABLE "{name}" AS SELECT * FROM read_parquet(\'{escaped_path}\')'
        )


def attach_parquet_views(connection: duckdb.DuckDBPyConnection, tables: Mapping[str, Path]) -> None:
    """Compatibility name for safe snapshot materialization, not external-path views."""
    materialize_parquet_tables(connection, tables)
