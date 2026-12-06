"""饲料库存差额领域逻辑：公斤统一折算、采购-投喂分摊与库存差额回执。

饲料采购页到投喂工作台共用这一套取数口径：
- 数量统一折算成公斤（t/吨 ×1000，g/克 ÷1000，裸数字按公斤）；
- 只有「已确认」采购计入到货，只有「已确认」投喂计入扣量；
- 已撤回采购凭差额回执保留已交付部分的消耗，未交付部分进入仓库复核。
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from app.store import store

CONFIRMED = "已确认"
WITHDRAWN = "已撤回"

_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def parse_quantity_kg(value: Any) -> float:
    """把数量统一折算成公斤。

    支持 t/T/吨（×1000）、kg/公斤/千克（×1）、g/克（÷1000），裸数字按公斤计。
    历史写法如 "0.8t" 必须算 800kg，不能再取首个数字当公斤。
    """
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return 0.0
    match = _NUMBER_RE.search(text)
    if not match:
        return 0.0
    number = float(match.group())
    unit = text[match.end():].strip().lower().replace(" ", "")
    if unit.startswith(("t", "吨")):
        return number * 1000.0
    if unit.startswith(("kg", "公斤", "千克")):
        return number
    if unit.startswith(("g", "克")):
        return number / 1000.0
    return number


def kg(value: float) -> int | float:
    """整公斤按 int 展示，避免 800.0 这种回执数字。"""
    rounded = round(float(value), 3)
    return int(rounded) if rounded == int(rounded) else rounded


def feed_type_matches(row: dict[str, Any], feed_type: str) -> bool:
    return bool(feed_type) and feed_type.casefold() in str(row.get("饲料类型", "")).casefold()


def parse_batch_links(value: Any) -> list[int]:
    """解析投喂记录上的采购批次链接（"3" / "3,5" / 3 / "PO-3"）。"""
    if value is None:
        return []
    if isinstance(value, (int, float)):
        return [int(value)]
    return [int(token) for token in re.findall(r"\d+", str(value))]


def _purchase_sort_key(row: dict[str, Any]):
    return (str(row.get("采购日期", "")), int(row.get("id", 0)))


def _log_sort_key(row: dict[str, Any]):
    return (str(row.get("投喂时间", "")), int(row.get("id", 0)))


def confirmed_purchases(feed_type: str) -> list[dict[str, Any]]:
    rows = [
        row for row in store.rows("feed_purchase")
        if row.get("status") == CONFIRMED and feed_type_matches(row, feed_type)
    ]
    rows.sort(key=_purchase_sort_key)
    return rows


def confirmed_feed_logs(feed_type: str) -> list[dict[str, Any]]:
    rows = [
        row for row in store.rows("feed_log")
        if row.get("status") == CONFIRMED and feed_type_matches(row, feed_type)
    ]
    rows.sort(key=_log_sort_key)
    return rows


def delivered_by_purchase(feed_type: str) -> dict[int, float]:
    """把已确认投喂分摊到已确认采购批次（兼容无批次链接的历史实际投喂）。

    显式登记了采购批次的投喂优先计入对应批次；没有批次链接的历史
    实际投喂按采购日期 FIFO 分摊。返回 {采购id: 已交付kg}。
    """
    purchases = confirmed_purchases(feed_type)
    capacity = {int(p["id"]): parse_quantity_kg(p.get("数量")) for p in purchases}
    delivered = {pid: 0.0 for pid in capacity}
    unlinked: list[float] = []
    for log in confirmed_feed_logs(feed_type):
        amount = parse_quantity_kg(log.get("投喂量"))
        links = [pid for pid in parse_batch_links(log.get("采购批次")) if pid in capacity]
        if links:
            for pid in links:
                take = min(amount, capacity[pid] - delivered[pid])
                if take <= 0:
                    continue
                delivered[pid] += take
                amount -= take
                if amount <= 0:
                    break
            # 显式链接超出批次余量的部分不再外溢，保持批次归属明确
        else:
            unlinked.append(amount)
    for amount in unlinked:
        for purchase in purchases:
            pid = int(purchase["id"])
            room = capacity[pid] - delivered[pid]
            take = min(room, amount)
            if take > 0:
                delivered[pid] += take
                amount -= take
            if amount <= 0:
                break
    return delivered


def fifo_allocate(feed_type: str, amount_kg: float) -> list[tuple[int, float]]:
    """在已确认采购中按 FIFO 为一次领用分配采购批次，返回 [(采购id, kg)]。"""
    delivered = delivered_by_purchase(feed_type)
    allocations: list[tuple[int, float]] = []
    remaining = float(amount_kg)
    for purchase in confirmed_purchases(feed_type):
        pid = int(purchase["id"])
        room = parse_quantity_kg(purchase.get("数量")) - delivered.get(pid, 0.0)
        take = min(room, remaining)
        if take > 0:
            allocations.append((pid, take))
            remaining -= take
        if remaining <= 0:
            break
    return allocations


def delivery_state(delivered: float, undelivered: float) -> str:
    if delivered > 0 and undelivered > 0:
        return "部分交付"
    if delivered > 0:
        return "已交付"
    if undelivered > 0:
        return "未交付"
    return "无差额"


def compute_availability(feed_type: str) -> dict[str, Any]:
    """库存差额回执：仓管确认领用前据此核对到货、已用与余量。

    只算已确认到货与已确认投喂；草稿/待确认/已撤回一律不计入净额，
    但在 breakdown 里单列，方便仓管对账。已撤回采购的已交付部分仍计
    消耗（撤回不能否认实际投喂），未交付部分挂差额待办等仓库复核。
    """
    purchases = [row for row in store.rows("feed_purchase") if feed_type_matches(row, feed_type)]
    logs = [row for row in store.rows("feed_log") if feed_type_matches(row, feed_type)]

    def purchase_kg(status: str) -> float:
        return sum(parse_quantity_kg(row.get("数量")) for row in purchases if row.get("status") == status)

    def fed_kg(status: str) -> float:
        return sum(parse_quantity_kg(row.get("投喂量")) for row in logs if row.get("status") == status)

    confirmed_purchase_kg = purchase_kg(CONFIRMED)
    withdrawn_delivered = 0.0
    withdrawn_undelivered = 0.0
    restored_kg = 0.0
    conflicts: list[dict[str, Any]] = []
    pending_logs = [row for row in logs if row.get("status") == "待确认"]
    for purchase in purchases:
        if purchase.get("status") != WITHDRAWN:
            continue
        receipt = purchase.get("差额回执")
        if not receipt:
            continue
        delivered = float(receipt.get("已交付kg", 0) or 0)
        undelivered = float(receipt.get("未交付kg", 0) or 0)
        withdrawn_delivered += delivered
        if receipt.get("状态") == "已恢复库存":
            restored_kg += undelivered
        else:
            withdrawn_undelivered += undelivered
        if purchase.get("差额待办"):
            linked_pending = [
                int(log["id"]) for log in pending_logs
                if int(purchase["id"]) in parse_batch_links(log.get("采购批次"))
            ]
            conflicts.append({
                "purchase_id": int(purchase["id"]),
                "出料号": f"PO-{purchase['id']}",
                "供应商": purchase.get("供应商", ""),
                "delivered_kg": kg(delivered),
                "undelivered_kg": kg(undelivered),
                "delivery_state": delivery_state(delivered, undelivered),
                "pending_feed_log_ids": linked_pending,
                "verify": [
                    f"仓管：核实未交付{kg(undelivered)}kg是否实际出库，决定恢复库存或维持核销",
                    "投喂员：待领出库单是否仍需放货，确认前先核对本差额回执，重复提交不会重复扣减",
                ],
            })

    total_purchased = confirmed_purchase_kg + withdrawn_delivered + restored_kg
    total_fed = fed_kg(CONFIRMED)
    net = total_purchased - total_fed
    digest = hashlib.sha1(
        f"{feed_type}|{round(total_purchased, 3)}|{round(total_fed, 3)}|{round(withdrawn_undelivered, 3)}".encode("utf-8")
    ).hexdigest()[:8].upper()
    return {
        "feed_type": feed_type,
        "unit": "kg",
        "receipt_no": f"STK-{digest}",
        "total_purchased_kg": kg(total_purchased),
        "total_fed_kg": kg(total_fed),
        "remaining_kg": kg(max(0.0, net)),
        "net_kg": kg(net),
        "breakdown": {
            "confirmed_purchase_kg": kg(confirmed_purchase_kg),
            "draft_purchase_kg": kg(purchase_kg("草稿")),
            "pending_purchase_kg": kg(purchase_kg("待确认")),
            "withdrawn_purchase_delivered_kg": kg(withdrawn_delivered),
            "withdrawn_purchase_undelivered_kg": kg(withdrawn_undelivered),
            "restored_kg": kg(restored_kg),
            "confirmed_fed_kg": kg(total_fed),
            "draft_fed_kg": kg(fed_kg("草稿")),
            "pending_fed_kg": kg(fed_kg("待确认")),
            "withdrawn_fed_kg": kg(fed_kg("已撤回")),
        },
        "conflicts": conflicts,
    }
