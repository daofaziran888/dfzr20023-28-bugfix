"""跨模块业务数据API：养殖区关联查询、预测规格、饲料匹配。"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.services.aquafarm import AquafarmService
from app.services.feed_log import FeedLogService
from app.services.harvest import HarvestService

router = APIRouter(prefix="/api/cross", tags=["跨模块业务"])

harvest_svc = HarvestService()
feed_svc = FeedLogService()
aquafarm_svc = AquafarmService()


@router.get("/harvest/predict/{zone}")
def predict_harvest_spec(zone: str) -> dict:
    """根据养殖区预估收获出塘规格。"""
    result = harvest_svc.predict_specification(zone)
    if result is None:
        return {"ok": False, "message": f"未找到养殖区 {zone} 或对应鱼苗记录"}
    return {"ok": True, "prediction": result}


@router.get("/feed/availability")
def feed_availability(feed_type: str = "") -> dict:
    """查询饲料库存差额回执（公斤口径，只计已确认到货与已确认投喂）。"""
    if not feed_type:
        return {"ok": False, "message": "请提供饲料类型参数"}
    result = feed_svc.get_feed_availability(feed_type)
    return {"ok": True, "availability": result}


class DeliveryReportPayload(BaseModel):
    出料号: str
    实际交付kg: float
    饲料类型: str = ""
    投喂区域: str = ""
    操作员: str = ""


@router.post("/feed/delivery_report")
def feed_delivery_report(payload: DeliveryReportPayload) -> dict:
    """出料台凭原出料号补报实际交付，生成待确认投喂批次回投喂端核验。"""
    entry, message = feed_svc.report_delivery(
        discharge_no=payload.出料号,
        delivered_kg=payload.实际交付kg,
        feed_type=payload.饲料类型,
        zone=payload.投喂区域,
        operator=payload.操作员,
    )
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.get("/feed/history/{zone}")
def zone_feed_history(zone: str) -> dict:
    """查询指定养殖区的投喂历史。"""
    result = feed_svc.get_zone_feed_history(zone)
    return {"ok": True, "zone": zone, "feed_count": len(result), "feeds": result}


@router.get("/aquafarm/summary")
def aquafarm_summary() -> dict:
    """养殖区汇总信息。"""
    from app.store import store
    rows = store.rows("aquafarm")
    by_breed = {}
    for row in rows:
        breed = row.get("养殖品种", "未知")
        by_breed[breed] = by_breed.get(breed, 0) + 1
    return {
        "ok": True,
        "total_zones": len(rows),
        "confirmed": sum(1 for r in rows if r.get("status") == "已确认"),
        "by_breed": by_breed,
    }