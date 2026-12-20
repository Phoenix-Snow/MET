"""生成可复现的公开合成样例（不联网、不冒充真实观测）。

固定随机种子，重复运行会覆盖同名样例并更新样例目录内的 manifest（不写入公开实测清单）。
生成后可在「数据目录 → 扫描数据目录」接入，或重启系统自动扫描。
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import random
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "public" / "synthetic-demo"
SYNTH_MANIFEST = OUT / "manifest.json"
SEED = 20261218
LICENSE = "本项目原创合成数据（CC0-1.0，仅供功能测试）"
PROVIDER = "气象数智协作系统 · 离线合成样例"

CATALOG = {
    "chengdu_2024_hourly_weather.csv": {
        "dataset_id": "synthetic_chengdu_hourly_2024",
        "title": "合成样例｜成都 2024 全年逐小时多要素气象（9 个数值特征）",
        "kind": "synthetic-timeseries", "format": "csv",
        "coverage": {"timezone": "Asia/Shanghai", "start": "2024-01-01T00:00", "end": "2024-12-31T23:00", "interval": "1h"},
        "notes": "非真实观测。四季与日变化平滑合成；含少量随机缺测（<1%），适合测试多特征趋势切换、描述统计与跨年/月尺度分析。",
        "variables": ["temperature_2m", "dew_point_2m", "relative_humidity_2m", "surface_pressure", "wind_speed_10m", "wind_direction_10deg", "precipitation", "cloud_cover", "shortwave_radiation"],
    },
    "harbin_2023_daily_weather.csv": {
        "dataset_id": "synthetic_harbin_daily_2023",
        "title": "合成样例｜哈尔滨 2023 逐日气象（季节缺测与物候边界）",
        "kind": "synthetic-station", "format": "csv",
        "coverage": {"station": "SYNTH-HARBIN", "timezone": "Asia/Shanghai", "start": "2023-01-01", "end": "2023-12-31", "interval": "1d"},
        "notes": "非真实观测。温带季风气候的合成日序列；积雪深度只在有稳定积雪的冷季给出、暖季缺测（>20%），用于测试缺失率分级与物理一致性。",
        "variables": ["tmax_c", "tmin_c", "tavg_c", "prcp_mm", "snwd_mm", "relative_humidity", "wind_speed_10m", "surface_pressure", "sunshine_hours"],
    },
    "sanya_2023_2024_daily_airquality.csv": {
        "dataset_id": "synthetic_sanya_airdaily_2023_2024",
        "title": "合成样例｜三亚 2023–2024 逐日空气质量与气象",
        "kind": "synthetic-airquality", "format": "csv",
        "coverage": {"timezone": "Asia/Shanghai", "start": "2023-01-01", "end": "2024-12-31", "interval": "1d"},
        "notes": "合成的非真实观测大气污染物、AQI 与协同气象要素；包含一次输送型颗粒物升高过程，可测试异常筛选、相关性分析与报告生成。",
        "variables": ["pm25_ug_m3", "pm10_ug_m3", "no2_ug_m3", "o3_ug_m3", "co_mg_m3", "so2_ug_m3", "air_quality_index", "temperature_2m", "relative_humidity_2m", "wind_speed_ms"],
    },
    "xian_2024_summer_hourly_heatwave.json": {
        "dataset_id": "synthetic_xian_hourly_2024_summer_json",
        "title": "合成样例｜西安 2024 夏季逐小时热浪过程（Open-Meteo JSON 结构）",
        "kind": "synthetic-timeseries", "format": "json",
        "coverage": {"timezone": "Asia/Shanghai", "start": "2024-06-01T00:00", "end": "2024-08-31T23:00", "interval": "1h"},
        "notes": "采用 hourly 结构的本地合成 JSON；7 月中旬含一次持续高温过程，可测试 JSON 接入、阈值诊断、高温过程识别与未来预测；并非真实西安观测。",
        "variables": ["temperature_2m", "apparent_temperature", "relative_humidity_2m", "dew_point_2m", "precipitation", "surface_pressure", "wind_speed_10m", "shortwave_radiation"],
    },
    "qingdao_2023_2024_marine_daily.csv": {
        "dataset_id": "synthetic_qingdao_marine_2023_2024",
        "title": "合成样例｜青岛近海 2023–2024 逐日海洋气象",
        "kind": "synthetic-marine", "format": "csv",
        "coverage": {"timezone": "Asia/Shanghai", "start": "2023-01-01", "end": "2024-12-31", "interval": "1d"},
        "notes": "合成的非真实观测海表温度、气温、风速、浪高、涌浪周期、盐度、溶解氧与叶绿素；含一次浪高增水事件，适合测试多变量时序和海洋工程字段。",
        "variables": ["sea_surface_temperature", "air_temperature", "wind_speed_10m", "wave_height_m", "swell_period_s", "surface_pressure", "salinity_psu", "dissolved_oxygen_mg_l", "chlorophyll_mg_m3"],
    },
    "synthetic_quality_lab_2025_daily.csv": {
        "dataset_id": "synthetic_quality_lab_2025",
        "title": "合成样例｜质量规则压力测试（故意含脏数据，非真实观测）",
        "kind": "synthetic-quality-lab", "format": "csv",
        "coverage": {"timezone": "Asia/Shanghai", "start": "2025-01-01", "end": "2025-04-30", "interval": "1d"},
        "notes": "人工设置的故障清单：PM2.5 缺失 25%（高）、相对湿度缺失约 8%（中）、5 个超出物理范围的气温、3 个负降水、2 条 tmax<tmin、2 条重复记录、1 处连续时间断档。仅用于测试质量巡检、问题单与审校，不可用于真实分析结论。",
        "variables": ["temperature_2m", "tmax_c", "tmin_c", "precipitation", "relative_humidity_2m", "surface_pressure", "pm25_ug_m3"],
    },
}


def rnd(x: float, nd: int = 2) -> float:
    return round(float(x), nd)


def write_csv(name: str, header: list[str], rows: list[list[object]]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / name).open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def maybe_missing(rng: random.Random, value: object, rate: float) -> object:
    return "" if rng.random() < rate else value


def chengdu_hourly() -> None:
    rng = random.Random(SEED + 1)
    rows: list[list[object]] = []
    start = datetime(2024, 1, 1)
    for i in range(366 * 24):
        t = start + timedelta(hours=i)
        hour, doy = t.hour, t.timetuple().tm_yday
        heat = math.exp(-((doy - 215) / 8.0) ** 2)
        temp = 16.5 + 9.8 * math.sin(2 * math.pi * (doy - 110) / 366) + 5.0 * math.sin(2 * math.pi * (hour - 9) / 24) + 2.6 * heat + 0.5 * math.sin(i / 17)
        rh = max(24, min(100, 78 - 1.35 * (temp - 10) + 10 * math.sin(2 * math.pi * (hour - 5) / 24) + 3 * math.sin(i / 29)))
        dew = temp - (100 - rh) / 5.0
        rain_prob = 0.015 + 0.11 * max(0, math.sin(2 * math.pi * (doy - 90) / 366)) ** 1.5
        precip = rng.expovariate(1 / 3.5) if rng.random() < rain_prob else 0.0
        if precip and rng.random() < 0.03:
            precip *= 2.8
        cloud = max(0, min(100, 22 + 20 * math.sin(i / 13) + (62 if precip > 0 else 0) + rng.uniform(-12, 12)))
        daylight = max(0.0, math.sin(math.pi * (hour - 6) / 12)) if 6 <= hour <= 18 else 0.0
        radiation = 850 * daylight * (1 - 0.68 * cloud / 100)
        wind = max(0.0, 5 + 5.5 * abs(math.sin(2 * math.pi * (hour - 10) / 24)) + 2.5 * math.sin(i / 31) + rng.uniform(-1.4, 1.4))
        direction = (135 + 65 * math.sin(2 * math.pi * (doy - 40) / 366) + 35 * math.sin(hour / 5) + rng.uniform(-15, 15)) % 360
        pressure = 955 + 7 * math.sin(2 * math.pi * (doy - 30) / 366) + 2.2 * math.sin(2 * math.pi * (hour - 4) / 24) + 1.2 * math.sin(i / 11)
        vals = [rnd(temp), rnd(dew), rnd(rh, 1), rnd(pressure, 1), rnd(wind, 1), rnd(direction, 0), rnd(precip), rnd(cloud, 1), rnd(radiation, 1)]
        rows.append([t.strftime("%Y-%m-%dT%H:%M:%S")] + [maybe_missing(rng, v, 0.006) for v in vals])
    write_csv("chengdu_2024_hourly_weather.csv", ["time", "temperature_2m(°C)", "dew_point_2m(°C)", "relative_humidity_2m(%)", "surface_pressure(hPa)", "wind_speed_10m(km/h)", "wind_direction_10deg(°)", "precipitation(mm)", "cloud_cover(%)", "shortwave_radiation(W/m²)"], rows)


def harbin_daily() -> None:
    rng = random.Random(SEED + 2)
    rows: list[list[object]] = []
    for i in range(365):
        d = date(2023, 1, 1) + timedelta(days=i)
        doy = d.timetuple().tm_yday
        avg = 2.5 + 22 * math.sin(2 * math.pi * (doy - 110) / 365) + 1.3 * math.sin(i / 9)
        span = 8 + 4.2 * max(0, math.sin(2 * math.pi * (doy - 110) / 365))
        tmax, tmin = avg + span / 2, avg - span / 2
        humidity = max(28, min(98, 66 + 11 * math.cos(2 * math.pi * (doy - 30) / 365) + rng.uniform(-7, 7)))
        prcp = rng.expovariate(1 / 7.0) if rng.random() < (0.31 if doy < 120 or doy > 300 else 0.22) else 0.0
        # 暖季不报积雪深度，故意让该列缺失率高于 20%，用于质量规则测试。
        snow = "" if avg > 2 else max(0, 60 + 150 * math.cos(2 * math.pi * (doy - 15) / 365) + rng.gauss(0, 18)) if avg < -2 else 5
        pressure = 1011 + 13 * math.cos(2 * math.pi * (doy - 15) / 365) + rng.uniform(-5, 5)
        sunshine = max(0.0, min(14.0, (9.5 - 5.5 * max(0, math.sin(2 * math.pi * (doy - 300) / 365))) * rng.uniform(0.45, 1.05) - (3 if prcp > 0 else 0)))
        rows.append([d.isoformat(), rnd(tmax), rnd(tmin), rnd(avg), rnd(prcp), rnd(snow) if snow != "" else "", rnd(humidity, 1), rnd(max(0.5, 8 + 4 * math.sin(i / 6) + rng.uniform(-2, 2)), 1), rnd(pressure, 1), rnd(sunshine, 1)])
    write_csv("harbin_2023_daily_weather.csv", ["date", "tmax_c(°C)", "tmin_c(°C)", "tavg_c(°C)", "prcp_mm(mm)", "snwd_mm(mm)", "relative_humidity(%)", "wind_speed_10m(km/h)", "surface_pressure(hPa)", "sunshine_hours(h)"], rows)


def sanya_airquality() -> None:
    rng = random.Random(SEED + 3)
    rows: list[list[object]] = []
    start = date(2023, 1, 1)
    for i in range(731):
        d = start + timedelta(days=i)
        doy = d.timetuple().tm_yday
        temp = 26.3 + 3.8 * math.sin(2 * math.pi * (doy - 120) / 365) + 1.4 * math.sin(i / 5)
        rh = 77 + 9 * math.sin(2 * math.pi * (doy - 200) / 365) + rng.uniform(-6, 6)
        wind = max(0.5, 2.8 + 1.7 * math.sin(i / 8) + rng.uniform(-0.8, 0.8))
        transport = math.exp(-((i - 420) / 2.3) ** 2) + 0.6 * math.exp(-((i - 192) / 1.4) ** 2)
        pm25 = max(4, 19 + 4 * math.sin(2 * math.pi * (doy - 20) / 365) - 2.3 * (wind - 2.8) + 58 * transport + rng.gauss(0, 3.5))
        pm10 = max(8, 1.35 * pm25 + 13 + 92 * transport + rng.gauss(0, 7))
        no2 = max(4, 22 + 3 * math.sin(2 * math.pi * (doy - 20) / 365) - 2.5 * wind + 21 * transport + rng.gauss(0, 3))
        o3 = max(20, 83 + 16 * math.sin(2 * math.pi * (doy - 130) / 365) + 24 * max(0, math.sin(math.pi * (i % 7) / 7)) + rng.gauss(0, 8))
        co = max(0.15, 0.55 - 0.05 * (wind - 2.8) + 0.8 * transport + rng.gauss(0, 0.08))
        so2 = max(1.5, 6 + 1.5 * math.sin(2 * math.pi * (doy - 60) / 365) + 8 * transport + rng.gauss(0, 1))
        aqi = max(18, 26 + 1.1 * pm25 + 0.35 * pm10 - 0.08 * o3 + rng.gauss(0, 4))
        vals = [rnd(pm25, 1), rnd(pm10, 1), rnd(no2, 1), rnd(o3, 1), rnd(co, 2), rnd(so2, 1), rnd(aqi, 0), rnd(temp, 1), rnd(max(25, min(99, rh)), 1), rnd(wind, 1)]
        rows.append([d.isoformat()] + [maybe_missing(rng, v, 0.012) for v in vals])
    write_csv("sanya_2023_2024_daily_airquality.csv", ["date", "pm25_ug_m3(µg/m³)", "pm10_ug_m3(µg/m³)", "no2_ug_m3(µg/m³)", "o3_ug_m3(µg/m³)", "co_mg_m3(mg/m³)", "so2_ug_m3(µg/m³)", "air_quality_index", "temperature_2m(°C)", "relative_humidity_2m(%)", "wind_speed_ms(m/s)"], rows)


def xian_heatwave_json() -> None:
    rng = random.Random(SEED + 4)
    keys = ["temperature_2m", "apparent_temperature", "relative_humidity_2m", "dew_point_2m", "precipitation", "surface_pressure", "wind_speed_10m", "shortwave_radiation"]
    units = {"time": "iso8601", "temperature_2m": "°C", "apparent_temperature": "°C", "relative_humidity_2m": "%", "dew_point_2m": "°C", "precipitation": "mm", "surface_pressure": "hPa", "wind_speed_10m": "km/h", "shortwave_radiation": "W/m²"}
    out: dict[str, list[object]] = {"time": []}
    out.update({k: [] for k in keys})
    start = datetime(2024, 6, 1)
    for i in range(92 * 24):
        t = start + timedelta(hours=i)
        hour, day = t.hour, (t - start).days
        heat = 5.3 * math.exp(-((day - 46) / 4.2) ** 2)
        temp = 27.5 + 4.3 * math.sin(2 * math.pi * (day - 20) / 92) + 7.1 * math.sin(2 * math.pi * (hour - 9) / 24) + heat + 0.5 * math.sin(i / 11)
        apparent = temp + 0.045 * max(0, temp - 26) ** 1.45 * (max(30, 57 - 2 * (temp - 28)) / 60) - 0.6 * math.sin(2 * math.pi * (hour - 3) / 24)
        rh = max(18, min(96, 57 - 2 * (temp - 28) + 19 * math.sin(2 * math.pi * (hour - 4) / 24) + rng.uniform(-4, 4)))
        dew = temp - (100 - rh) / 5.2
        rain = rng.expovariate(1 / 4) if rng.random() < (0.045 if day < 30 or day > 70 else 0.095) else 0.0
        pressure = 950 + 3.2 * math.sin(2 * math.pi * (hour - 5) / 24) + 2 * math.sin(i / 21)
        wind = max(0.3, 3.5 + 4.4 * abs(math.sin(2 * math.pi * (hour - 10) / 24)) + rng.uniform(-1, 1.4))
        daylight = max(0.0, math.sin(math.pi * (hour - 5.5) / 13)) if 5.5 <= hour <= 18.5 else 0.0
        rad = max(0.0, 920 * daylight * (0.82 if rain == 0 else 0.28) + rng.uniform(-25, 25))
        vals = [temp, apparent, rh, dew, rain, pressure, wind, rad]
        out["time"].append(t.strftime("%Y-%m-%dT%H:%M"))
        for k, v in zip(keys, vals):
            if rng.random() < 0.009 and k not in ("precipitation",):
                out[k].append(None)
            else:
                out[k].append(rnd(max(0.0, v), 1 if k not in ("precipitation",) else 2))
    payload = {"latitude": 34.34, "longitude": 108.94, "elevation": 420.0, "timezone": "Asia/Shanghai", "synthetic": True, "generator": "scripts/generate_synthetic_samples.py", "hourly_units": units, "hourly": out}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "xian_2024_summer_hourly_heatwave.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def qingdao_marine() -> None:
    rng = random.Random(SEED + 5)
    rows: list[list[object]] = []
    start = date(2023, 1, 1)
    for i in range(731):
        d = start + timedelta(days=i)
        doy = d.timetuple().tm_yday
        sst = 15.2 + 8.7 * math.sin(2 * math.pi * (doy - 220) / 365) + 0.8 * math.sin(i / 17)
        air = 13.9 + 11.5 * math.sin(2 * math.pi * (doy - 200) / 365) + rng.uniform(-2.2, 2.2)
        wind = max(0.4, 5.2 + 2.6 * math.sin(i / 5) + rng.gauss(0, 1.6))
        wave = max(0.15, 1.05 + 0.045 * wind ** 1.25 + 0.45 * math.sin(i / 4) + 2.8 * math.exp(-((i - 510) / 1.5) ** 2) + rng.gauss(0, 0.12))
        period = max(2.8, 4.5 + 1.3 * wave + 0.6 * math.sin(i / 8) + rng.uniform(-0.35, 0.35))
        pressure = 1011 + 12 * math.cos(2 * math.pi * (doy - 15) / 365) + rng.uniform(-4.5, 4.5)
        salinity = 30.3 + 0.9 * math.sin(2 * math.pi * (doy - 190) / 365) - 1.7 * math.exp(-((i - 260) / 1.3) ** 2) + rng.uniform(-0.15, 0.15)
        oxygen = 8.4 - 0.035 * (sst - 15) + 0.08 * wave + rng.uniform(-0.35, 0.35)
        chloro = max(0.15, 1.5 + 1.05 * math.sin(2 * math.pi * (doy - 80) / 365) + 0.8 * math.exp(-((i - 135) / 2.2) ** 2) + rng.uniform(-0.22, 0.22))
        vals = [rnd(sst, 2), rnd(air, 1), rnd(wind, 1), rnd(wave, 2), rnd(period, 1), rnd(pressure, 1), rnd(salinity, 2), rnd(oxygen, 2), rnd(chloro, 2)]
        rows.append([d.isoformat()] + [maybe_missing(rng, v, 0.011) for v in vals])
    write_csv("qingdao_2023_2024_marine_daily.csv", ["date", "sea_surface_temperature(°C)", "air_temperature(°C)", "wind_speed_10m(km/h)", "wave_height_m(m)", "swell_period_s(s)", "surface_pressure(hPa)", "salinity_psu(psu)", "dissolved_oxygen_mg_l(mg/L)", "chlorophyll_mg_m3(mg/m³)"], rows)


def quality_lab() -> None:
    """故意违背多条质量规则的独立演练数据；故障位置写入说明供核对。"""
    rng = random.Random(SEED + 6)
    rows: list[list[object]] = []
    for i in range(120):
        d = date(2025, 1, 1) + timedelta(days=i)
        doy = d.timetuple().tm_yday
        temp = 10 + 11 * math.sin(2 * math.pi * (doy - 100) / 365) + rng.uniform(-3, 3)
        tmax, tmin = temp + 4.0, temp - 4.0
        prcp = rng.expovariate(1 / 6) if rng.random() < 0.27 else 0.0
        rh = max(25, min(99, 64 + rng.uniform(-15, 15)))
        pressure = 1013 + rng.uniform(-12, 12)
        pm25 = max(8, 38 + rng.gauss(0, 13))
        rows.append([d.isoformat(), rnd(temp), rnd(tmax), rnd(tmin), rnd(prcp), rnd(rh), rnd(pressure), rnd(pm25)])
    # 高缺失：30 条 PM2.5 缺测（接入后 30/117 ≈ 25.6%）；中缺失约 8.5%。
    # 避开随后会被复制的第 20、21 条、将被删除的第 40–44 条，确保预设故障数精确。
    for i in list(range(0, 20)) + list(range(30, 40)):
        rows[i][7] = ""
    for i in range(45, 55):
        rows[i][5] = ""
    # 超物理范围气温：5 条，最高触发 high 严重度。
    for i, bad in zip((24, 25, 26, 27, 28), (68.5, 72.0, 75.5, 80.0, 88.8)):
        rows[i][1] = bad
    # 负降水 3 条。
    for i, bad in zip((55, 56, 57), (-1.2, -0.4, -6.8)):
        rows[i][4] = bad
    # 物理矛盾 2 条：最高温反而低于最低温。
    rows[70][2], rows[70][3] = 2.0, 15.0
    rows[71][2], rows[71][3] = -1.0, 9.0
    # 2 条重复记录：复制原本正常的两天。
    rows.append(list(rows[20]))
    rows.append(list(rows[21]))
    # 时间断档：删掉 2025-02-10 至 2025-02-14 的 5 天（保留的 120 条中已含2条重复，删后118条）。
    rows = [r for r in rows if not ("2025-02-10" <= r[0] <= "2025-02-14")]
    write_csv("synthetic_quality_lab_2025_daily.csv", ["date", "temperature_2m(°C)", "tmax_c(°C)", "tmin_c(°C)", "precipitation(mm)", "relative_humidity_2m(%)", "surface_pressure(hPa)", "pm25_ug_m3(µg/m³)"], rows)


GENERATORS = [chengdu_hourly, harbin_daily, sanya_airquality, xian_heatwave_json, qingdao_marine, quality_lab]


def update_manifest() -> None:
    entries = []
    for name, meta in CATALOG.items():
        p = OUT / name
        payload = p.read_bytes()
        entries.append({
            **meta,
            "path": "data/public/synthetic-demo/" + name,
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest().upper(),
            "source_url": "",
            "provider": PROVIDER,
            "license_note": LICENSE,
            "synthetic": True,
        })
    # 合成样例的元数据只写在样例目录内，不混入公开实测数据清单；
    # 样例目录不随安装包分发，安装后不会出现这些测试数据集。
    manifest = {
        "schema": "met-sample-catalog/v0",
        "synthetic_demo": {
            "directory": "data/public/synthetic-demo",
            "generator": "scripts/generate_synthetic_samples.py",
            "notice": "以下合成样例由固定随机种子离线生成，不是真实观测或预报，仅用于功能测试。质量规则压力测试样例故意包含脏数据。",
        },
        "datasets": sorted(entries, key=lambda x: x["dataset_id"]),
    }
    SYNTH_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    for generator in GENERATORS:
        generator()
    update_manifest()
    for name in CATALOG:
        p = OUT / name
        print(f"{p.relative_to(ROOT)}  {p.stat().st_size:,} bytes")
