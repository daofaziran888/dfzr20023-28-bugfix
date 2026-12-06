"""饲料采购领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from typing import Any

from app.services import feed_stock
from app.services.base import BaseModuleService
from app.store import store


class FeedPurchaseService(BaseModuleService):
    MODULE = "feed_purchase"
    ENTITY = "采购记录"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["采购日期", "供应商", "饲料类型", "数量", "单价", "质检报告", "经办人"]
    REQUIRED_FIELDS = ["采购日期", "供应商", "饲料类型"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交采购记录": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "撤回记录":
            return self._withdraw(entry)
        if action == "复核恢复差额":
            return self._restore_difference(entry)
        return super()._run_action(entry_id, action)

    def _withdraw(self, entry: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """库存差额回执处理撤回：已交付部分不予追回，未交付部分回写差额待办。"""
        existing = entry.get("差额回执")
        if entry.get("status") == "已撤回" and existing:
            # 幂等：并发/重复撤回不重复登记差额
            return entry, (
                f"{self.ENTITY}已撤回（差额回执 {existing['回执编号']}），"
                "重复撤回未再次登记差额"
            )
        quantity = feed_stock.parse_quantity_kg(entry.get("数量"))
        delivered = 0.0
        undelivered = 0.0
        if entry.get("status") == "已确认":
            delivered_map = feed_stock.delivered_by_purchase(str(entry.get("饲料类型", "")))
            delivered = delivered_map.get(int(entry["id"]), 0.0)
            undelivered = max(0.0, quantity - delivered)
        receipt = {
            "回执编号": f"WD-{entry['id']}",
            "采购量kg": feed_stock.kg(quantity),
            "已交付kg": feed_stock.kg(delivered),
            "未交付kg": feed_stock.kg(undelivered),
            "状态": "待仓库复核" if undelivered > 0 else "已核销",
        }
        entry["差额回执"] = receipt
        entry["差额待办"] = undelivered > 0
        entry["status"] = "已撤回"
        entry["pending"] = False
        entry["abnormal"] = True
        if undelivered > 0:
            message = (
                f"{self.ENTITY}已撤回：采购{feed_stock.kg(quantity)}kg中"
                f"已交付{feed_stock.kg(delivered)}kg不予追回，"
                f"未交付{feed_stock.kg(undelivered)}kg回写差额待办"
                f"（差额回执 WD-{entry['id']}），待仓库复核"
            )
        else:
            message = f"{self.ENTITY}已撤回，无未交付差额（差额回执 WD-{entry['id']}）"
        return entry, message

    def _restore_difference(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """仓库复核差额待办：确认未交付部分未出库，恢复为可用库存。"""
        receipt = entry.get("差额回执")
        if not receipt or not entry.get("差额待办"):
            return None, "该采购记录没有待复核的库存差额"
        receipt["状态"] = "已恢复库存"
        entry["差额待办"] = False
        return entry, (
            f"差额回执 {receipt['回执编号']} 复核完成："
            f"未交付{receipt['未交付kg']}kg已恢复可用库存"
        )
