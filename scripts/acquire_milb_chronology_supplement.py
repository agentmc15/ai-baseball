"""Fetch six bounded MLB live feeds and append immutable chronology evidence."""
import argparse
import hashlib
import json
import os
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO / "var/mlb-platform"
PARENT = ROOT / "training/chronology/sources/95220a17d29e71414ad1591e99c4118957ed800781267c18b1586cc1c1ef12b9.json"
PARENT_SHA = PARENT.stem
PKS = (782094, 782577, 784555, 784683, 784947, 788366)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_immutable(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"immutable collision: {path}")
        return
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError(f"immutable collision: {path}")
    finally:
        Path(temporary).unlink(missing_ok=True)


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--run", action="store_true", help="perform the six admitted requests")
    run = args.parse_args().run
    if digest(PARENT.read_bytes()) != PARENT_SHA:
        raise ValueError("parent index hash mismatch")
    parent = json.loads(PARENT.read_bytes())
    policy = REPO / "config/sources.yaml"
    bindings = {"transport_sha256": digest((REPO / "src/baseball_core/transport.py").read_bytes()),
                "storage_sha256": digest((REPO / "src/baseball_core/storage.py").read_bytes())}
    if not run:
        print(json.dumps({"dry_run": True, "parent_index": str(PARENT.relative_to(ROOT)),
              "parent_sha256": PARENT_SHA, "base_policy_hash": digest(policy.read_bytes()),
              "game_pks": PKS, "receipt_schema": "chronology_acquisition_receipt_v1",
              "producer_bindings": bindings}, sort_keys=True), flush=True)
        return
    sys.path.insert(0, str(REPO / "src"))
    from baseball_core.storage import ImmutableRawStore, WriterLock
    from baseball_core.transport import PolicyTransport, SourcePolicies
    code = Path(__file__).read_bytes()
    code_sha = digest(code)
    archive = ROOT / f"training/chronology/source-code/{code_sha}.py"
    with WriterLock(ROOT, "t18_acquisition"), WriterLock(ROOT, "mlb_ingest"):
        write_immutable(archive, code)
        transport = PolicyTransport(SourcePolicies.from_file(policy), ImmutableRawStore(ROOT))
        fresh = []
        for pk in PKS:
            result = transport.fetch("mlb_statsapi", "game_feed_boxscore",
                f"https://statsapi.mlb.com/api/v1.1/game/{pk}/feed/live")
            body = json.loads(result.payload)
            if body.get("gamePk") != pk:
                raise ValueError(f"wrong gamePk for {pk}")
            artifact = asdict(result.artifact)
            fresh.append({"artifact": artifact, "request_scope": {"game_pk": pk,
                "kind": "live_feed_chronology", "season": 2025}})
            print(json.dumps({"game_pk": pk, "raw": {key: artifact[key] for key in
                ("payload_sha256", "metadata_path", "payload_path", "byte_count")}}, sort_keys=True), flush=True)
        index = {key: parent[key] for key in ("provenance", "schema_version", "source_policy",
            "source_vintage", "training_ready")}
        index.update({"acquisition_code": {"path": str(archive.relative_to(ROOT)), "sha256": code_sha},
            "sources": [*parent["sources"], *fresh]})
        encoded = (json.dumps(index, sort_keys=True, indent=2) + "\n").encode()
        index_sha = digest(encoded)
        path = ROOT / f"training/chronology/sources/{index_sha}.json"
        write_immutable(path, encoded)
        receipt = {"schema_version": "chronology_acquisition_receipt_v1",
            "source_index": {"path": str(path.relative_to(ROOT)), "sha256": index_sha},
            "parent_index": {"path": str(PARENT.relative_to(ROOT)), "sha256": PARENT_SHA},
            "base_policy_hash": digest(policy.read_bytes()), "producer_bindings": bindings,
            "acquisition_code": {"path": str(archive.relative_to(ROOT)), "sha256": code_sha}}
        receipt_data = (json.dumps(receipt, sort_keys=True, indent=2) + "\n").encode()
        receipt_sha = digest(receipt_data)
        receipt_path = ROOT / f"training/chronology/receipts/{receipt_sha}.json"
        write_immutable(receipt_path, receipt_data)
    print(json.dumps({"new_index_path": str(path.relative_to(ROOT)), "new_index_sha256": index_sha,
        "receipt_path": str(receipt_path.relative_to(ROOT)), "receipt_sha256": receipt_sha}, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
