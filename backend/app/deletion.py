"""数据集目录条目删除。

只删除属于该条目的受管文件与当前资产索引；历史任务、报告、预测与知识库
归档保留下来，作为不可篡改的审计记录。公开样例的原始分发文件保留在
data/public，删除目录条目后可由用户主动重扫恢复。
"""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from . import config
from .db import get_conn
from .paths import resolve_path_ref, to_ref


class DatasetNotFound(LookupError):
    pass


class DatasetInUse(RuntimeError):
    def __init__(self, busy: str) -> None:
        super().__init__(busy)
        self.busy = busy


class DatasetFileBusy(OSError):
    pass


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _path(raw: Any) -> Path | None:
    if not raw:
        return None
    try:
        return Path(resolve_path_ref(str(raw))).resolve()
    except (OSError, ValueError):
        return None


def _referenced_elsewhere(conn, dataset_id: str, column: str, target: Path) -> bool:
    if column not in {"path", "canonical_path"}:
        return False
    for other in conn.execute(f"SELECT {column} FROM datasets WHERE id<>? AND {column} IS NOT NULL", (dataset_id,)):
        candidate = _path(other[0])
        if candidate is not None and candidate == target:
            return True
    return False


def _project_relative(path: Path) -> str:
    try:
        return to_ref(path)
    except (OSError, ValueError):
        return path.name


def delete_dataset(dataset_id: str, *, runtime_dir: Path | None = None) -> dict[str, Any]:
    """删除一个数据集条目及归属它的原始上传件、标准件和当前索引。

    文件先移入同卷隔离区，数据库事务提交成功后才彻底删除；任何失败都尝试
    原样移回，避免出现“文件已丢但登记还在”或相反的半删除状态。
    """
    with get_conn() as conn:
        # 先拿写锁，避免检查活跃任务的同时又有新任务引用数据集。
        if conn.in_transaction:
            conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if row is None:
            raise DatasetNotFound(dataset_id)

        active_tasks = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE status IN ('queued','running')"
        ).fetchone()[0]
        active_predictions = conn.execute(
            "SELECT COUNT(*) FROM predictions WHERE status IN ('queued','running')"
        ).fetchone()[0]
        if active_tasks or active_predictions:
            raise DatasetInUse(
                f"当前有 {active_tasks} 个分析任务、{active_predictions} 个预测任务正在排队或运行，请等待任务结束后再删除数据集。"
            )

        runtime = Path(runtime_dir or config.RUNTIME_DIR).resolve()
        upload_root = runtime / "uploads"
        warehouse_root = runtime / "warehouse"
        raw_source = row["path"]
        source_path = _path(raw_source)
        canonical_path = _path(row["canonical_path"])
        targets: list[tuple[Path, str]] = []
        warnings: list[str] = []
        source_retained = True

        # 上传到系统的文件是受管内部副本；公开样例/外源文件的原始件不归删除接口处置。
        if row["source"] == "upload":
            if source_path is None:
                warnings.append("原始件路径无法解析，已跳过文件删除")
            elif not _inside(source_path, upload_root):
                warnings.append("原始件不在受管上传目录内，已跳过文件删除")
            elif _referenced_elsewhere(conn, dataset_id, "path", source_path):
                warnings.append("原始件仍被其他数据集引用，已保留")
            else:
                source_retained = False
                if source_path.is_file():
                    targets.append((source_path, "upload"))
                else:
                    warnings.append("原始件已不存在，无需删除")

        # 标准化文件是此条目的派生副本；网格归档条目可能没有标准件。
        if canonical_path is not None:
            if not _inside(canonical_path, warehouse_root):
                warnings.append("标准分析件不在受管仓库内，已跳过文件删除")
            elif _referenced_elsewhere(conn, dataset_id, "canonical_path", canonical_path):
                warnings.append("标准分析件仍被其他数据集引用，已保留")
            else:
                # 每个数据集有独立 warehouse/<id>/ 目录，连同聚合中间文件一起移除。
                owned_dir = (warehouse_root / dataset_id).resolve()
                if _inside(canonical_path, owned_dir) and owned_dir.is_dir() and owned_dir != warehouse_root:
                    targets.append((owned_dir, "warehouse"))
                elif canonical_path.is_file():
                    targets.append((canonical_path, "canonical"))
                elif canonical_path.exists():
                    warnings.append("标准分析件不是普通文件，已跳过")

        # 去重：同一真实路径只移动一次。
        unique: list[tuple[Path, str]] = []
        seen: set[str] = set()
        for path, kind in targets:
            key = os.path.normcase(str(path))
            if key not in seen:
                seen.add(key)
                unique.append((path, kind))
        targets = unique
        trash_root = runtime / ".delete-trash" / f"{dataset_id}-{uuid.uuid4().hex[:8]}"
        moved: list[tuple[Path, Path]] = []
        removed_records: dict[str, int] = {}
        removed_paths: list[str] = []
        try:
            for source, kind in targets:
                dest = trash_root / kind / source.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.replace(source, dest)
                moved.append((source, dest))
                removed_paths.append(_project_relative(source))

            # 只清理从属于当前条目的索引；历史报告、任务、预测、知识库文档保留。
            for table, column, value in (
                ("quality_issues", "dataset_id", dataset_id),
                ("tickets", "dataset_id", dataset_id),
                ("dataset_tags", "dataset_id", dataset_id),
            ):
                removed_records[table] = conn.execute(
                    f"DELETE FROM {table} WHERE {column}=?", (value,)
                ).rowcount
            removed_records["privacy_grants"] = conn.execute(
                "DELETE FROM privacy_grants WHERE resource_type='dataset' AND resource_id=?", (dataset_id,)
            ).rowcount
            removed_records["missing_assets"] = conn.execute(
                "DELETE FROM missing_assets WHERE asset_type IN ('dataset','dataset_canonical') AND asset_id=?",
                (dataset_id,),
            ).rowcount
            removed_records["datasets"] = conn.execute(
                "DELETE FROM datasets WHERE id=?", (dataset_id,)
            ).rowcount
        except Exception:
            for original, dest in reversed(moved):
                try:
                    if dest.exists():
                        original.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(dest, original)
                except OSError:
                    warnings.append(f"隔离文件未能自动移回：{dest}")
            try:
                if trash_root.exists():
                    shutil.rmtree(trash_root)
                if trash_root.parent.is_dir() and not any(trash_root.parent.iterdir()):
                    trash_root.parent.rmdir()
            except OSError:
                pass
            raise

        # 事务已提交后才真正丢弃隔离区文件。若只移动了单独的规范件文件，
        # 只尝试清理它自己的空父目录，绝不动其他数据集的目录。
        for original, _dest in moved:
            if original.suffix.lower() == ".parquet" and original.parent != warehouse_root:
                try:
                    original.parent.rmdir()
                except OSError:
                    pass
        cleanup_ok = True
        if trash_root.exists():
            try:
                shutil.rmtree(trash_root)
            except OSError as exc:
                cleanup_ok = False
                warnings.append(f"临时隔离区将在稍后清理：{exc}")
        # 清掉空掉的 .delete-trash 根目录，失败不影响业务结果。
        try:
            if trash_root.parent.is_dir() and not any(trash_root.parent.iterdir()):
                trash_root.parent.rmdir()
        except OSError:
            pass

        return {
            "ok": True,
            "dataset_id": dataset_id,
            "name": row["name"],
            "source": row["source"],
            "removed_files": removed_paths,
            "source_retained": source_retained,
            "removed_records": removed_records,
            "history_retained": True,
            "cleanup_ok": cleanup_ok,
            "warnings": warnings,
        }
