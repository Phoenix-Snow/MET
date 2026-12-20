"""v0.8.2 回归：数据库只初始化一次、合成样例清单与内容可复现。"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from backend.app import db
from backend.app import ingest

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "data" / "public"
SYNTH = PUBLIC / "synthetic-demo"


def test_init_db_runs_migrations_once_per_database(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(db, "META_DB", tmp_path / "meta.sqlite")
    calls = []
    original = db._migrate_absolute_refs

    def counted(conn):
        calls.append(1)
        return original(conn)

    monkeypatch.setattr(db, "_migrate_absolute_refs", counted)
    db.init_db()
    db.init_db()
    with db.get_conn() as conn:  # 普通请求连接也直接复用已初始化的库
        assert conn.execute("SELECT count(*) FROM datasets").fetchone()[0] == 0
    db.init_db()
    assert len(calls) == 1
    assert (tmp_path / "meta.sqlite").exists()
    db._READY_DATABASES.discard(str((tmp_path / "meta.sqlite").resolve()))


def test_synthetic_catalog_preserves_real_samples_and_hashes() -> None:
    public = json.loads((PUBLIC / "manifest.json").read_text(encoding="utf-8"))
    real = public["datasets"]
    assert len(real) == 7  # 原有公开数据条目未被替换
    assert all(not d.get("synthetic") for d in real)
    assert "synthetic_demo" not in public
    manifest = json.loads((SYNTH / "manifest.json").read_text(encoding="utf-8"))
    synthetic = manifest["datasets"]
    assert len(synthetic) == 6
    assert manifest["synthetic_demo"]["generator"] == "scripts/generate_synthetic_samples.py"
    assert all(d["provider"].startswith("气象数智协作系统") for d in synthetic)
    assert all("并非真实" in d["notes"] or "非真实" in d["notes"] or "不是真实" in d["notes"] or "非真实" in d["notes"] or "仅供" in d["notes"] or "仅用于" in d["notes"] for d in synthetic)
    for item in synthetic:
        path = ROOT / item["path"]
        assert path.is_file() and path.parent == SYNTH
        raw = path.read_bytes()
        assert len(raw) == item["bytes"]
        assert hashlib.sha256(raw).hexdigest().upper() == item["sha256"]
        assert ingest._friendly_sample(path)["name"].startswith("合成样例 ·")


def _csv_rows(name: str):
    with (SYNTH / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_synthetic_timeseries_cover_multiple_features_and_volumes() -> None:
    chengdu = _csv_rows("chengdu_2024_hourly_weather.csv")
    assert len(chengdu) == 366 * 24
    assert len(chengdu[0]) == 10  # time + 9 个数值特征
    assert len({round(float(r["temperature_2m(°C)"])) for r in chengdu if r["temperature_2m(°C)"]}) > 15
    assert len(_csv_rows("harbin_2023_daily_weather.csv")) == 365
    assert len(_csv_rows("sanya_2023_2024_daily_airquality.csv")) == 731
    assert len(_csv_rows("qingdao_2023_2024_marine_daily.csv")) == 731
    xian = json.loads((SYNTH / "xian_2024_summer_hourly_heatwave.json").read_text(encoding="utf-8"))
    hourly = xian["hourly"]
    assert len(hourly["time"]) == 92 * 24
    assert len(hourly) == 9  # time + 8 个数值特征
    assert all(len(v) == len(hourly["time"]) for v in hourly.values())
    assert max(v for v in hourly["temperature_2m"] if v is not None) > 37


def test_quality_lab_has_documented_faults() -> None:
    rows = _csv_rows("synthetic_quality_lab_2025_daily.csv")
    assert len(rows) == 117  # 120 - 5 天断档 + 2 条重复
    assert sum(not r["pm25_ug_m3(µg/m³)"] for r in rows) == 30
    assert sum(not r["relative_humidity_2m(%)"] for r in rows) == 10
    assert sum(float(r["temperature_2m(°C)"]) > 65 for r in rows) == 5
    assert sum(float(r["precipitation(mm)"]) < 0 for r in rows) == 3
    assert sum(float(r["tmax_c(°C)"]) < float(r["tmin_c(°C)"]) for r in rows) == 2
    seen, duplicates = set(), 0
    for r in rows:
        key = tuple(r.items())
        if key in seen:
            duplicates += 1
        seen.add(key)
    assert duplicates == 2
    dates = sorted({r["date"] for r in rows})
    assert "2025-02-09" in dates and "2025-02-15" in dates
    assert not any("2025-02-10" <= d <= "2025-02-14" for d in dates)
