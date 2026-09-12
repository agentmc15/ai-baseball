"""Typed normalization boundary for immutable Parquet datasets."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol

import pyarrow as pa
import pyarrow.parquet as pq

from .contracts import validate_unique_rows
from .paths import contained_path
from .storage import sha256_file


class Normalizer(Protocol):
    table_name: str
    schema: pa.Schema

    def normalize(self, payload: bytes, metadata: Mapping[str, Any]) -> Iterable[Mapping[str, Any]]: ...


@dataclass(frozen=True)
class ParquetArtifact:
    table_name: str
    relative_path: str
    row_count: int
    sha256: str
    schema: str


def normalize_to_parquet(
    normalizer: Normalizer,
    payload: bytes,
    metadata: Mapping[str, Any],
    *,
    root: Path,
    relative_path: str | Path,
) -> ParquetArtifact:
    rows = list(normalizer.normalize(payload, metadata))
    validate_unique_rows(normalizer.table_name, rows)
    table = pa.Table.from_pylist(rows, schema=normalizer.schema)
    target = contained_path(root, relative_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"immutable Parquet artifact already exists: {target}")
    temporary = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
    try:
        pq.write_table(table, temporary, compression="zstd")
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        # Hard-link publication is atomic and refuses to replace an existing path.
        os.link(temporary, target)
        directory_fd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)
    return ParquetArtifact(
        table_name=normalizer.table_name,
        relative_path=str(target.relative_to(root.resolve(strict=False))),
        row_count=table.num_rows,
        sha256=sha256_file(target),
        schema=str(table.schema),
    )
