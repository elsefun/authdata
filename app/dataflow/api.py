"""数据处理相关的 HTTP 接口。"""
from __future__ import annotations

import threading
import time

from fastapi import APIRouter, Form, HTTPException, UploadFile

from agent.event_store import record as record_event

from . import charts, cluster, ingest, pipeline

router = APIRouter(prefix="/api", tags=["data"])

# 出图要起一个 spark-sql 进程，冷启动几十秒。重复点击或前后端重复请求时只算一次，
# 算完缓存在内存里；重跑四层（dataset.json 变了）或超过 TTL 才重新算。
_CHART_TTL = 300.0
_chart_cache: dict[str, tuple[float, float, dict]] = {}  # ds_id -> (meta 版本, 生成时刻, 结果)
_table_cache: dict[str, tuple[float, float, dict]] = {}  # 分层预览: "ds:key:offset:limit" -> 同上
_chart_locks: dict[str, threading.Lock] = {}
_chart_guard = threading.Lock()


def _chart_lock(ds_id: str) -> threading.Lock:
    with _chart_guard:
        return _chart_locks.setdefault(ds_id, threading.Lock())


def _chart_cached(ds_id: str, stamp: float) -> dict | None:
    hit = _chart_cache.get(ds_id)
    if hit and hit[0] == stamp and time.time() - hit[1] < _CHART_TTL:
        return hit[2]
    return None


@router.get("/cluster/status")
def cluster_status() -> dict:
    return {"ok": True, **cluster.snapshot()}


@router.post("/datasets/upload")
async def upload(files: list[UploadFile], name: str = Form(""), domain: str = Form("auto")) -> dict:
    saved = []
    try:
        for item in files:
            blob = await item.read()
            saved.append(ingest.save_upload(item.filename or "data.csv", blob))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        meta = pipeline.create_dataset(saved, name, domain)
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_event("upload", dataset_id=meta["id"], stage="ingest", payload={
        "name": meta["name"],
        "domain": meta["domain"],
        "rows": meta["rows"],
        "columns": len(meta["columns"]),
        "files": [item["name"] for item in meta["files"]],
    })
    return {
        "ok": True,
        "dataset": {
            "id": meta["id"],
            "name": meta["name"],
            "rows": meta["rows"],
            "columns": meta["columns"],
            "column_types": meta["column_types"],
            "files": meta["files"],
        },
    }


@router.get("/datasets")
def datasets() -> dict:
    return {"ok": True, "items": pipeline.list_datasets()}


@router.post("/datasets/{ds_id}/run")
def run(ds_id: str) -> dict:
    try:
        job = pipeline.start_job(ds_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True, "job": job}


@router.get("/jobs/{job_id}")
def job(job_id: str) -> dict:
    snapshot = pipeline.job_snapshot(job_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")
    return {"ok": True, "job": snapshot}


@router.get("/datasets/{ds_id}/result")
def result(ds_id: str) -> dict:
    try:
        meta = pipeline.load_meta(ds_id)
        blocks = pipeline.fetch_results(ds_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"读取结果失败：{exc}") from exc
    return {
        "ok": True,
        "dataset": {"id": meta["id"], "name": meta["name"]},
        "summary": blocks["SUMMARY"],
        "quality": blocks["QUALITY"],
        "top": blocks["TOP"],
        "columns": meta["columns"],
    }


@router.get("/datasets/{ds_id}/preview")
def dataset_preview(ds_id: str, offset: int = 0, limit: int = 50) -> dict:
    """查看清洗后的 CSV 内容（分页），纯本地文件读取，不需要集群。"""
    try:
        payload = pipeline.preview_dataset(ds_id, offset, limit)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"读取数据预览失败：{exc}") from exc
    _record_preview(ds_id, "csv", payload)
    return {"ok": True, **payload}


def _record_preview(ds_id: str, key: str, payload: dict) -> None:
    """只在「打开这一层的第一页」记一条，翻页不记 —— 否则时间线全被翻页刷满。"""
    try:
        if int(payload.get("offset") or 0) != 0:
            return
    except (TypeError, ValueError):
        return
    record_event("preview", dataset_id=ds_id, stage=key, payload={
        "table": payload.get("table") or key,
        "rows": len(payload.get("rows") or []),
    })


@router.get("/datasets/{ds_id}")
def dataset_detail(ds_id: str) -> dict:
    """单个数据集的状态快照，会话恢复时用。"""
    try:
        return {"ok": True, "dataset": pipeline.dataset_detail(ds_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/datasets/{ds_id}/layers")
def dataset_layers(ds_id: str) -> dict:
    """这个数据集有哪些层/表可以直接查看数据。"""
    try:
        return {"ok": True, "items": pipeline.list_layer_tables(ds_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/datasets/{ds_id}/table-preview")
def dataset_table_preview(ds_id: str, key: str = "csv", offset: int = 0, limit: int = 50) -> dict:
    """分层查看数据：csv 读本地文件；ODS/DWD/DWS/ADS 查 Hive，结果按页缓存。

    Hive 查询要起 spark-sql，与出图共用同一把数据集锁，避免并发把集群打满。
    """
    if key == "csv":
        return dataset_preview(ds_id, offset, limit)

    stamp = pipeline.meta_mtime(ds_id)
    cache_key = f"{ds_id}:{key}:{offset}:{limit}"
    hit = _table_cache.get(cache_key)
    if hit and hit[0] == stamp and time.time() - hit[1] < _CHART_TTL:
        return {"ok": True, **hit[2]}

    with _chart_lock(ds_id):
        hit = _table_cache.get(cache_key)
        if hit and hit[0] == stamp and time.time() - hit[1] < _CHART_TTL:
            return {"ok": True, **hit[2]}
        try:
            cluster.ensure_ready()
            payload = pipeline.preview_table(ds_id, key, offset, limit)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"读取分层数据失败：{exc}") from exc
        if len(_table_cache) > 80:
            _table_cache.clear()
        _table_cache[cache_key] = (stamp, time.time(), payload)
        _record_preview(ds_id, key, payload)
        return {"ok": True, **payload}


@router.get("/datasets/{ds_id}/charts")
def dataset_charts(ds_id: str) -> dict:
    try:
        meta = pipeline.load_meta(ds_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    stamp = pipeline.meta_mtime(ds_id)
    cached = _chart_cached(ds_id, stamp)
    if cached is not None:
        return {"ok": True, **cached}

    # 同一数据集串行算：重复点击的请求等前一个算完，直接拿缓存，不会各自起一个 spark-sql
    with _chart_lock(ds_id):
        cached = _chart_cached(ds_id, stamp)
        if cached is not None:
            return {"ok": True, **cached}
        try:
            cluster.ensure_ready()  # 关过应用后集群可能已被回收，取图前先确保在线
            blocks = pipeline.fetch_results(ds_id)
            payload = charts.build(meta, blocks)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"出图失败：{exc}") from exc
        _chart_cache[ds_id] = (stamp, time.time(), payload)
        record_event("chart", dataset_id=ds_id, stage="render", payload={
            "charts": len(payload.get("charts") or []),
            "skipped": [item.get("title") for item in (payload.get("skipped") or [])][:6],
        })
        return {"ok": True, **payload}
