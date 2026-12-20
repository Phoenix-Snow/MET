# 公开样例数据（data/public）

> 来源均为公开数据服务；许可与引用要求以各官方页面为准。完整元数据见 [manifest.json](public/manifest.json)。

## 已下载样例

| 文件                                                                                                | 格式           | 内容                                                                          | 来源                                |
| ------------------------------------------------------------------------------------------------- | ------------ | --------------------------------------------------------------------------- | --------------------------------- |
| [ghcn/CHM00057494.csv](public/ghcn/CHM00057494.csv)                                               | CSV          | GHCN-Daily 武汉站日值（1951-01-01 ~ 2025-08-24）                                   | NOAA NCEI GHCN-Daily              |
| [ghcn/CHM00058362.csv](public/ghcn/CHM00058362.csv)                                               | CSV          | GHCN-Daily 上海站日值（1991-01-01 ~ 2026-12-06）                                   | NOAA NCEI GHCN-Daily              |
| [ghcn/CHM00058457.csv](public/ghcn/CHM00058457.csv)                                               | CSV          | GHCN-Daily 杭州站日值（1951-01-01 ~ 2025-08-24）                                   | NOAA NCEI GHCN-Daily              |
| [open-meteo/wuhan_2024-summer.json](public/open-meteo/wuhan_2024-summer.json)                     | JSON         | 武汉 2024-06-01~08-31 逐小时气温/降水/湿度/气压                                          | Open-Meteo Historical Weather API |
| [open-meteo/wuhan_2024-summer.csv](public/open-meteo/wuhan_2024-summer.csv)                       | CSV          | 同上（CSV 版）                                                                   | Open-Meteo Historical Weather API |
| [noaa-psl/air.sig995.2024.nc](public/noaa-psl/air.sig995.2024.nc)                                 | NetCDF4/HDF5 | NCEP/NCAR 再分析 2024 日平均地面气温（2.5°，全球）                                         | NOAA PSL                          |
| [noaa-gfs/gfs_20261214_00z_f024_subset.grib2](public/noaa-gfs/gfs_20261214_00z_f024_subset.grib2) | GRIB2        | GFS 0.25° 2026-12-14 00Z +24h，27–35°N/113–123°E 子集；TMP/UGRD/VGRD/APCP/PRATE | NOAA NOMADS                       |

覆盖格式：**CSV、JSON、NetCDF4/HDF5、GRIB2**（含站点观测、再分析格点、预报场三类数据）。
Parquet / Excel / Zarr 等格式可在入库引擎测试阶段由样例转换生成，或继续下载公开样例补充。

## 离线合成测试样例（synthetic-demo）

下列 6 份样例仅用于仓库内的开发与回归测试，**不随安装程序分发**；安装后的数据目录只包含上面 7 份公开实测数据。
它们由 [生成脚本](../scripts/generate_synthetic_samples.py) 用固定随机种子离线生成，
**均为合成数据，不是观测或预报**，也不来自任何气象机构；采用 CC0-1.0 供本项目功能测试。
元数据、文件大小与 SHA-256 一并登记在 [synthetic-demo/manifest.json](public/synthetic-demo/manifest.json)（仅在开发仓库中使用，不随安装程序分发）。

| 文件 | 规模与特征 | 适用测试 |
| --- | --- | --- |
| [chengdu_2024_hourly_weather.csv](public/synthetic-demo/chengdu_2024_hourly_weather.csv) | 2024 全年 8,784 行，9 个数值特征（气温、露点、湿度、气压、风速、风向、降水、云量、辐射） | 多特征趋势下拉切换、日变化、月/年尺度分析 |
| [harbin_2023_daily_weather.csv](public/synthetic-demo/harbin_2023_daily_weather.csv) | 365 行、9 个数值特征；暖季积雪深度不报（缺测 >20%） | 缺失率分级、最高/最低/平均气温一致性、趋势图 |
| [sanya_2023_2024_daily_airquality.csv](public/synthetic-demo/sanya_2023_2024_daily_airquality.csv) | 731 行、10 个数值特征（PM2.5/PM10/NO₂/O₃/CO/SO₂/AQI 与气象），含一次颗粒物升高过程 | 统计分析、异常筛选、相关性和报告生成 |
| [xian_2024_summer_hourly_heatwave.json](public/synthetic-demo/xian_2024_summer_hourly_heatwave.json) | Open-Meteo `hourly` 结构，2,208 行、8 个数值特征；7 月中旬持续高温 | JSON 接入、热浪阈值诊断与过程识别、预测 |
| [qingdao_2023_2024_marine_daily.csv](public/synthetic-demo/qingdao_2023_2024_marine_daily.csv) | 731 行、9 个海洋气象数值特征，含一次浪高增大过程 | 多变量趋势、统计、按时间检索 |
| [synthetic_quality_lab_2025_daily.csv](public/synthetic-demo/synthetic_quality_lab_2025_daily.csv) | 117 行；**故意含脏数据**：PM2.5 缺失约 25.6%、湿度缺失约 8.5%、5 个超范围气温、3 个负降水、2 条 tmax<tmin、2 条重复记录、一处 5 天时间断档 | 质量巡检、问题单、严重度与审校 |

重新生成（会覆盖同名样例并刷新 manifest，不影响原有 7 份公开实测数据）：

```powershell
.\.venv\Scripts\python.exe -X utf8 .\scripts\generate_synthetic_samples.py
```

## 使用注意

- **GHCN-Daily**：数值为整数缩放值——`PRCP` 单位 0.1 mm，`TMAX/TMIN/TAVG` 单位 0.1 °C；`*_ATTRIBUTES` 列是质量标志（如 `,s`、`H,,2`），入库时必须解析并保留；缺测为空。
- **Open-Meteo**：时区为 `Asia/Shanghai`，`hourly.time` 为本地时间；使用请注明 Open-Meteo 及上游数据源（如 ERA5）。
- **NCEP/NCAR**：温度单位 K；时间坐标为日平均。
- **GFS GRIB2**：通过 NOMADS 的区域裁剪接口生成（服务端裁剪，非完整场）；变量与层次需按 GRIB2 消息解析。
- 下载时间：2026-12-15（UTC+8）。数据可能随来源更新，重新下载后哈希会变。
- 所有文件仅作本地开发/演示，**不默认再分发**；正式使用前核对来源许可与单位/时区。

## 下载脚本（可复现）

```powershell
$root = Join-Path $PSScriptRoot 'public'
New-Item -ItemType Directory -Force -Path "$root\ghcn","$root\open-meteo","$root\noaa-psl","$root\noaa-gfs" | Out-Null
Invoke-WebRequest 'https://www.ncei.noaa.gov/data/global-historical-climatology-network-daily/access/CHM00057494.csv' -OutFile "$root\ghcn\CHM00057494.csv"
Invoke-WebRequest 'https://www.ncei.noaa.gov/data/global-historical-climatology-network-daily/access/CHM00058362.csv' -OutFile "$root\ghcn\CHM00058362.csv"
Invoke-WebRequest 'https://www.ncei.noaa.gov/data/global-historical-climatology-network-daily/access/CHM00058457.csv' -OutFile "$root\ghcn\CHM00058457.csv"
Invoke-WebRequest 'https://archive-api.open-meteo.com/v1/archive?latitude=30.58&longitude=114.30&start_date=2024-06-01&end_date=2024-08-31&hourly=temperature_2m,precipitation,relative_humidity_2m,surface_pressure&timezone=Asia%2FShanghai' -OutFile "$root\open-meteo\wuhan_2024-summer.json"
Invoke-WebRequest 'https://downloads.psl.noaa.gov/Datasets/ncep.reanalysis.dailyavgs/surface/air.sig995.2024.nc' -OutFile "$root\noaa-psl\air.sig995.2024.nc"
# GFS GRIB2 子集：见 public/manifest.json 中 source_url
```

> 注：NOMADS GFS 只保留最近约 10 天；replay 时按 manifest 中的 URL 参数替换日期即可。
