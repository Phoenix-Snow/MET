"""v0.8.2 回归：安装载荷与自修复基线不携带合成测试样例。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import build_release  # noqa: E402
from backend import integrity  # noqa: E402

REAL_PUBLIC = (
    "data/public/ghcn/CHM00057494.csv",
    "data/public/ghcn/CHM00058362.csv",
    "data/public/ghcn/CHM00058457.csv",
    "data/public/open-meteo/wuhan_2024-summer.json",
    "data/public/open-meteo/wuhan_2024-summer.csv",
    "data/public/noaa-psl/air.sig995.2024.nc",
    "data/public/noaa-gfs/gfs_20261214_00z_f024_subset.grib2",
)
SYNTHETIC_PREFIX = "data/public/synthetic-demo/"


def test_installer_payload_excludes_synthetic_demo_and_keeps_real_data() -> None:
    rels = [rel for _src, rel in build_release.iter_payload_files()]
    assert not any(rel.startswith(SYNTHETIC_PREFIX) for rel in rels)
    assert all(rel in rels for rel in REAL_PUBLIC)


def test_integrity_repair_excludes_synthetic_demo_and_keeps_real_data() -> None:
    assert not integrity.is_system_path(SYNTHETIC_PREFIX + "chengdu_2024_hourly_weather.csv")
    for rel in REAL_PUBLIC:
        assert integrity.is_system_path(rel)
    managed = integrity.collect_system_files(ROOT)
    assert not any(rel.startswith(SYNTHETIC_PREFIX) for rel in managed)
    assert all(rel in managed for rel in REAL_PUBLIC)


def test_scan_cleans_legacy_synthetic_registration_after_upgrade(tmp_path, monkeypatch) -> None:
    """旧版升级后合成样例文件已被安装程序删除，重扫目录时同步清掉遗留登记。"""
    from backend.app import config, db, ingest

    runtime = tmp_path / "runtime"
    warehouse = runtime / "warehouse"
    data = tmp_path / "data"
    data.mkdir(parents=True)
    runtime.mkdir(parents=True)
    monkeypatch.setattr(config, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(config, "WAREHOUSE_DIR", warehouse)
    monkeypatch.setattr(config, "UPLOAD_DIR", runtime / "uploads")
    monkeypatch.setattr(db, "META_DB", runtime / "meta.sqlite")
    monkeypatch.setattr(ingest, "DATA_DIR", data)
    monkeypatch.setattr(ingest, "WAREHOUSE_DIR", warehouse)
    db.init_db()
    owned = warehouse / "legacy-synth"
    owned.mkdir(parents=True)
    canonical = owned / "v1.0.parquet"
    canonical.write_bytes(b"parquet")
    missing_synthetic = (data / "public" / "synthetic-demo" / "chengdu_2024_hourly_weather.csv").resolve()
    missing_real = (data / "public" / "ghcn" / "CHM00057494.csv").resolve()
    with db.get_conn() as conn:
        for ds_id, source_path, canonical_path in (
            ("legacy-synth", missing_synthetic, str(canonical)),
            ("legacy-real", missing_real, None),
        ):
            conn.execute(
                "INSERT INTO datasets(id,name,format,adapter,source,path,canonical_path,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ds_id, ds_id, "csv", "generic_csv", "public-sample", str(source_path), canonical_path,
                 "ready", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
            )
    ingest.scan_data_dir()
    with db.get_conn() as conn:
        remaining = {r["id"] for r in conn.execute("SELECT id FROM datasets").fetchall()}
    assert remaining == {"legacy-real"}
    assert not owned.exists()
