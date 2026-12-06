from __future__ import annotations

import json

import pytest

from kvopt.workload.phase5_formal_first_analysis import (
    FormalFirstAnalysisError,
    _catalog_rows,
    _load_checkpoint,
    _write_checkpoint,
)


def test_catalog_requires_192_unique_run_and_archive_identities(tmp_path) -> None:
    rows = [
        {
            "run_id": f"formal-{index}",
            "archive_path": f"/archive/{index}.tar.gz",
            "archive_sha256": "a" * 64,
            "internal_manifest_sha256": "b" * 64,
        }
        for index in range(192)
    ]
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    assert len(_catalog_rows(path)) == 192

    rows[-1]["run_id"] = rows[0]["run_id"]
    path.write_text(json.dumps(rows), encoding="utf-8")
    with pytest.raises(FormalFirstAnalysisError, match="duplicated"):
        _catalog_rows(path)


def test_checkpoint_accepts_only_digest_bound_contiguous_catalog_prefix(tmp_path) -> None:
    catalog = [
        {
            "run_id": f"formal-{index}",
            "archive_path": f"/archive/{index}.tar.gz",
            "archive_sha256": f"{index + 1:064x}",
            "internal_manifest_sha256": f"{index + 193:064x}",
        }
        for index in range(192)
    ]
    rows = [
        {
            "run_id": row["run_id"],
            "archive_sha256": row["archive_sha256"],
            "internal_manifest_sha256": row["internal_manifest_sha256"],
            "record": {"run_id": row["run_id"]},
        }
        for row in catalog[:2]
    ]
    path = tmp_path / "checkpoint.json"
    _write_checkpoint(path=path, catalog_sha256="c" * 64, rows=rows)
    assert (
        _load_checkpoint(
            path=path,
            catalog_sha256="c" * 64,
            catalog_rows=catalog,
        )
        == rows
    )

    value = json.loads(path.read_text())
    value["rows"][0]["archive_sha256"] = "f" * 64
    path.write_text(json.dumps(value))
    with pytest.raises(FormalFirstAnalysisError, match="digest mismatch"):
        _load_checkpoint(
            path=path,
            catalog_sha256="c" * 64,
            catalog_rows=catalog,
        )
