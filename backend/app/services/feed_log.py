"""投喂记录领域服务：关联养殖区和饲料采购，校验投喂量合理性。"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.services import feed_stock
from app.services.base import BaseModuleService
from app.store import store


class FeedLogService(BaseModuleService):
    MODULE = "feed_log"
    ENTITY = "投喂批次"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["饲料类型", "投喂量", "投喂时间", "投喂区域", "操作员", "风向风力", "备注"]
    REQUIRED_FIELDS = ["饲料类型", "投喂量", "投喂时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交投喂批次": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def get_feed_availability(self, feed_type: str) -> dict[str, Any]:
        """库存差额回执：仓管确认领用前据此核对到货、已用与余量。"""
        return feed_stock.compute_availability(feed_type)

    def get_zone_feed_history(self, zone: str) -> list[dict[str, Any]]:
        """查询指定养殖区的投喂历史。"""
        all_logs = store.rows("feed_log")
        return [
            row for row in all_logs
            if str(row.get("投喂区域", "")) == zone
        ]

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        # 投喂确认要把领用结论回写采购差额待办，两个模块放在同一事务里；
        # BEGIN IMMEDIATE 保证并发提交不会重复占用库存。
        with store.edit(self.MODULE, "feed_purchase"):
            return self._run_action(entry_id, action)

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "提交投喂批次":
            return self._confirm(entry)
        return super()._run_action(entry_id, action)

    def _confirm(self, entry: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """确认投喂批次：生成领料回执并扣减库存，重发不重复扣减。"""
        receipt_no = f"LL-{entry['id']}"
        if entry.get("status") == "已确认" and entry.get("扣减回执"):
            # 幂等：原领料回执只扣一次，重发已成功的确认不重复占用库存
            return entry, (
                f"{self.ENTITY}已确认过（领料回执 {entry['扣减回执']}），"
                "重复提交未再次扣减库存"
            )
        feed_type = str(entry.get("饲料类型", ""))
        amount = feed_stock.parse_quantity_kg(entry.get("投喂量"))
        preset = feed_stock.parse_batch_links(entry.get("采购批次"))
        if preset:
            # 出料台补报单已指定原采购批次，按原批次核验
            allocations = [(pid, amount) for pid in preset]
        else:
            allocations = feed_stock.fifo_allocate(feed_type, amount)
        entry["采购批次"] = ",".join(str(pid) for pid, _ in allocations)
        entry["扣减回执"] = receipt_no
        self._write_back_purchase_difference(allocations)
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        remaining = feed_stock.compute_availability(feed_type)["remaining_kg"]
        entry["回执余量kg"] = remaining
        return entry, (
            f"{self.ENTITY}已确认，领料回执 {receipt_no}，"
            f"{feed_type} 库存余量 {remaining}kg"
        )

    @staticmethod
    def _write_back_purchase_difference(allocations: list[tuple[int, float]]) -> None:
        """领用结论回写采购差额待办：补报交付核验后更新差额回执。"""
        for purchase_id, amount in allocations:
            purchase = store.find("feed_purchase", purchase_id)
            if not purchase:
                continue
            receipt = purchase.get("差额回执")
            if purchase.get("status") != "已撤回" or not receipt:
                continue
            undelivered = float(receipt.get("未交付kg", 0) or 0)
            move = min(float(amount), undelivered)
            if move <= 0:
                continue
            receipt["已交付kg"] = feed_stock.kg(float(receipt.get("已交付kg", 0) or 0) + move)
            receipt["未交付kg"] = feed_stock.kg(undelivered - move)
            if float(receipt["未交付kg"]) <= 0:
                receipt["状态"] = "已核销"
                purchase["差额待办"] = False

    def report_delivery(
        self,
        *,
        discharge_no: str,
        delivered_kg: float,
        feed_type: str = "",
        zone: str = "",
        operator: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """出料台凭原出料号补报实际交付，生成待确认投喂批次回投喂端核验。"""
        match = re.search(r"\d+", str(discharge_no or ""))
        if not match:
            return None, f"出料号 {discharge_no} 无法识别"
        purchase = store.find("feed_purchase", int(match.group()))
        if purchase is None:
            return None, f"出料号 {discharge_no} 未匹配到采购记录"
        purchase_type = str(purchase.get("饲料类型", ""))
        if feed_type and feed_type.casefold() not in purchase_type.casefold():
            return None, f"出料号 {discharge_no} 对应饲料为{purchase_type}，与补报类型 {feed_type} 不符"
        amount = float(delivered_kg)
        if amount <= 0:
            return None, "补报交付量必须大于0"
        receipt = purchase.get("差额回执")
        if purchase.get("status") == "已撤回" and receipt:
            undelivered = float(receipt.get("未交付kg", 0) or 0)
            if amount - undelivered > 1e-9:
                return None, (
                    f"补报 {feed_stock.kg(amount)}kg 超过差额回执未交付 "
                    f"{feed_stock.kg(undelivered)}kg，请仓管先复核"
                )
        values = {
            "饲料类型": purchase_type,
            "投喂量": f"{feed_stock.kg(amount)}kg",
            "投喂时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "投喂区域": zone,
            "操作员": operator or "出料台",
            "备注": f"出料台补报实际交付，原出料号 {discharge_no}",
        }
        with store.edit(self.MODULE):
            entry, errors = self._create_entry(values)
            if errors:
                return None, "、".join(str(e) for e in errors)
            entry["采购批次"] = str(purchase["id"])
            entry["出料号"] = str(discharge_no)
            # 补报单直接进待确认（待领出库）队列，回到投喂确认核验
            entry["status"] = "待确认"
            entry["pending"] = True
        return entry, (
            f"出料台已补报实际交付 {feed_stock.kg(amount)}kg（出料号 {discharge_no}），"
            f"投喂批次 {entry['id']} 待确认，请回投喂工作台核验"
        )

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        errors = []
        amount = str(values.get("投喂量", ""))
        if amount:
            amt = re.search(r"[\d.]+", amount)
            if amt and float(amt.group()) <= 0:
                errors.append("投喂量必须大于0")
            if amt and float(amt.group()) > 5000:
                errors.append("单次投喂量不宜超过5000kg")
        feed_zone = str(values.get("投喂区域", ""))
        if feed_zone:
            aquafarms = store.rows("aquafarm")
            if not any(feed_zone == str(r.get("海域编号", "")) or feed_zone == str(r.get("id", ""))
                      for r in aquafarms):
                errors.append(f"投喂区域 {feed_zone} 未在养殖区登记中找到")
        if errors:
            return None, errors
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []
