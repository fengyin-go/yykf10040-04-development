"""检测报告领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

额外衔接：通过通用 ``POST /api/test_report`` 登记报告时，若报告编号或试块编号
能匹配到核销工作台中的试块登记，且检测结果为合格/不合格，会在同一事务内
驱动该试块的签发结论（幂等），并把报告行与试块组关联。重复提交同一报告
不会重复计数。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.store import store


class TestReportService(BaseModuleService):
    MODULE = "test_report"
    ENTITY = "检测报告"
    OPERATION_TERM = "提交报告"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "报告编号", "检测项目", "检测结果", "检测日期",
        "登记编号", "负责人", "附注", "试块编号",
    ]
    REQUIRED_FIELDS = ["报告编号", "检测项目", "检测结果"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交报告": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict):
        entry, missing = super()._create_entry(values)
        if missing:
            return entry, missing
        active = store.active.get()
        if active is not None:
            from app.services.pour_inspection import bridge_report_entry
            bridge_report_entry(active[0], entry)
        return entry, []
