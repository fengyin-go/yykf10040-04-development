"""砼浇筑记录领域服务。

通用字段/状态骨架复用 BaseModuleService；本模块额外承担与“浇筑送检核销”
工作台的双向衔接：

* 通用登记砼浇筑时，若填写了可识别的浇筑编号（``浇筑编号`` 或 ``登记编号``）
  与数值方量、配合比，会在同一事务内自动建立核销浇筑单与欠件凭据；
* 对已关联核销单的砼浇筑记录，「确认浇筑」「办理交付」两个动作都必须通过
  欠件凭据的交付闸门（当前方量+配合比下各组独立合格报告齐备），
  未达标一律拒绝放行。
"""
from __future__ import annotations

from app.services import pour_domain as dom
from app.services.base import BaseModuleService
from app.store import store


class ConcreteService(BaseModuleService):
    MODULE = "concrete"
    ENTITY = "砼浇筑"
    OPERATION_TERM = "确认浇筑"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "浇筑部位", "浇筑方量", "配合比编号", "养护方式",
        "登记编号", "负责人", "附注", "浇筑编号",
    ]
    REQUIRED_FIELDS = ["浇筑部位", "浇筑方量", "配合比编号"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认浇筑": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict):
        entry, missing = super()._create_entry(values)
        if missing:
            return entry, missing
        active = store.active.get()
        if active is not None:
            # 与砼浇筑记录写入同一事务：桥接失败则整笔登记回滚。
            from app.services.pour_inspection import provision_from_concrete_entry
            provision_from_concrete_entry(active[0], entry)
        return entry, []

    def _deliver_linked(self, entry: dict):
        """在 generic 动作事务内调用核销交付闸门，并把结果回写到砼浇筑行。"""
        from app.services.pour_inspection import _concrete_summary, load_root, save_root

        active = store.active.get()
        db = active[0] if active else store.connect()
        root = load_root(db)
        outcome = dom.deliver_pour(
            root, int(entry["pour_inspection_pour_id"]),
            actor=entry.get("负责人") or "施工员",
        )
        if not outcome.get("ok"):
            return None, outcome["message"]
        save_root(db, root)
        snap = outcome.get("credential")
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["浇筑编号"] = snap["pour_no"] if snap else entry.get("浇筑编号")
        if snap:
            entry["附注"] = _concrete_summary(snap)
            entry["送检核销状态"] = "已交付"
        return entry, outcome["message"]

    def _run_action(self, entry_id: int, action: str):
        entry = store.find(self.MODULE, entry_id)

        if action == "办理交付":
            if entry is not None and entry.get("pour_inspection_pour_id"):
                return self._deliver_linked(entry)
            return None, (
                "该砼浇筑记录尚未建立浇筑编号与浇筑送检欠件凭据，不能凭凭据办理交付；"
                "请先在「浇筑送检核销」中按方量阈值办理送检登记"
            )

        # 关联了核销单的“确认浇筑”同样受合格报告闸门约束，避免从通用入口提前放行。
        if action == "确认浇筑" and entry is not None and entry.get("pour_inspection_pour_id"):
            return self._deliver_linked(entry)

        return super()._run_action(entry_id, action)
