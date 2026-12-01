"""浇筑送检核销应用服务：事务边界、根文档持久化，以及与砼浇筑/检测报告模块的同步。

存储沿用 ``app.store`` 的 SQLite + JSON 集合模式：核销领域整体保存在
``pour_inspection`` 集合的单个根文档里；每次写操作在一个 ``BEGIN IMMEDIATE``
事务内完成，并把浇筑单/签发结论同步回通用的 ``concrete``、``test_report`` 集合，
使原有工作台与新核销工作台看到同一份业务事实。
"""
from __future__ import annotations

import json
from contextlib import closing, contextmanager
from typing import Any, Iterator

from app.services import pour_domain as dom
from app.store import store

COLLECTION = "pour_inspection"

CONCRETE_FIELDS = ["浇筑部位", "浇筑方量", "配合比编号", "养护方式", "登记编号", "负责人", "附注"]
REPORT_FIELDS = ["报告编号", "检测项目", "检测结果", "检测日期", "登记编号", "负责人", "附注"]


# ---- 集合 IO --------------------------------------------------------------
def _upsert_collection(db: Any, name: str, rows: list[dict[str, Any]]) -> None:
    db.execute(
        "INSERT INTO modules(name, records) VALUES (?, ?) "
        "ON CONFLICT(name) DO UPDATE SET records=excluded.records",
        (name, json.dumps(rows, ensure_ascii=False)),
    )


def _read_collection(db: Any, name: str) -> list[dict[str, Any]]:
    return store.read(db, name)


def load_root(db: Any) -> dict[str, Any]:
    row = db.execute("SELECT records FROM modules WHERE name=?", (COLLECTION,)).fetchone()
    if not row:
        return dom.new_root()
    records = json.loads(row[0])
    if isinstance(records, list) and records and isinstance(records[0], dict) and "pours" in records[0]:
        root = records[0]
        fresh = dom.new_root()
        for key, value in fresh.items():
            root.setdefault(key, value)
        for key, value in fresh["seq"].items():
            root.setdefault("seq", {})
            root["seq"].setdefault(key, value)
        return root
    return dom.new_root()


def save_root(db: Any, root: dict[str, Any]) -> None:
    _upsert_collection(db, COLLECTION, [root])


@contextmanager
def domain_transaction() -> Iterator[Any]:
    """核销领域自己的写事务（与 Store.edit 同样的 IMMEDIATE 串行化语义）。"""
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


# ---- 同步到通用模块 --------------------------------------------------------
def _concrete_summary(snap: dict[str, Any]) -> str:
    c = snap["counts"]
    state = "可交付" if snap["deliverable"] else "未满足交付"
    return (
        f"欠件凭据 {snap['credential_no']}：当前 {snap['volume_text']}方/{snap['mix_ratio']} "
        f"按阈值需 {snap['required_groups']} 组；合格 {c['qualified']}、在办 {c['in_progress']}、"
        f"不合格 {c['failed']}；还能派 {c['remaining_slots']} 组、实际缺合格 {c['missing_qualified']} 组；{state}"
    )


def sync_concrete(db: Any, root: dict[str, Any]) -> None:
    """把每张浇筑单镜像成一条 concrete 记录（供砼浇筑工作台与通用动作使用）。"""
    rows = _read_collection(db, "concrete")
    changed = False
    for pour in root["pours"]:
        snap = dom.credential_snapshot(root, pour)
        existing = next(
            (r for r in rows
             if r.get("pour_inspection_pour_id") == pour["id"]
             or (str(r.get("登记编号") or "") == pour["pour_no"] and r.get("浇筑编号") in (None, "", pour["pour_no"]))),
            None,
        )
        delivered = pour.get("status") == dom.POUR_DELIVERED
        summary = _concrete_summary(snap)
        if existing is None:
            next_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            row: dict[str, Any] = {
                "id": next_id,
                "status": "已确认" if delivered else "待确认",
                "pending": not delivered,
                "abnormal": snap["counts"]["failed"] > 0 and not delivered,
                "浇筑编号": pour["pour_no"],
                "浇筑部位": pour.get("location") or pour["pour_no"],
                "浇筑方量": f"{dom.format_volume(float(pour['volume']))}方",
                "配合比编号": pour["mix_ratio"],
                "养护方式": "标准养护",
                "登记编号": pour["pour_no"],
                "负责人": pour.get("owner") or "",
                "附注": summary,
                "pour_inspection_pour_id": pour["id"],
                "送检核销状态": "已交付" if delivered else f"缺{snap['counts']['missing_qualified']}组合格",
            }
            rows.append(row)
            changed = True
        else:
            existing.update({
                "浇筑编号": pour["pour_no"],
                "浇筑部位": pour.get("location") or existing.get("浇筑部位") or pour["pour_no"],
                "浇筑方量": f"{dom.format_volume(float(pour['volume']))}方",
                "配合比编号": pour["mix_ratio"],
                "登记编号": pour["pour_no"],
                "负责人": pour.get("owner") or existing.get("负责人") or "",
                "附注": summary,
                "pour_inspection_pour_id": pour["id"],
                "送检核销状态": "已交付" if delivered else f"缺{snap['counts']['missing_qualified']}组合格",
                "status": "已确认" if delivered else "待确认",
                "pending": not delivered,
                "abnormal": (snap["counts"]["failed"] > 0 and not delivered),
            })
            changed = True
    if changed:
        _upsert_collection(db, "concrete", rows)


def sync_test_reports(db: Any, root: dict[str, Any]) -> None:
    """把每组已签发试块镜像成一条 test_report 检测报告记录（按报告编号幂等）。"""
    rows = _read_collection(db, "test_report")
    changed = False
    for block in root["blocks"]:
        if block["status"] not in dom.ISSUED_STATUSES:
            continue
        report_no = block.get("report_no") or f"RPT-{block['block_no']}"
        existing = next(
            (r for r in rows
             if r.get("pour_inspection_block_id") == block["id"]
             or str(r.get("报告编号") or "") == report_no),
            None,
        )
        issued_date = (block.get("issued_at") or block.get("created_at") or "")[:10]
        base = {
            "报告编号": report_no,
            "检测项目": f"混凝土抗压试块检测（{block['pour_no']}/{block['mix_ratio']}）",
            "检测结果": block["result"],
            "检测日期": issued_date,
            "登记编号": block["pour_no"],
            "负责人": block.get("issuer") or block.get("sender") or "",
            "附注": (
                f"试块编号 {block['block_no']}；来源「{block.get('source', '登记')}」；"
                f"签发时间 {block.get('issued_at', '')}；{block.get('conclusion', '')}".rstrip("；")
            ),
            "试块编号": block["block_no"],
            "浇筑编号": block["pour_no"],
            "配合比编号": block["mix_ratio"],
            "pour_inspection_pour_id": block["pour_id"],
            "pour_inspection_block_id": block["id"],
            "status": "已确认",
            "pending": False,
            "abnormal": block["status"] == dom.BLOCK_FAILED,
        }
        if existing is None:
            next_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            base["id"] = next_id
            rows.append(base)
        else:
            existing.update(base)
        changed = True
    if changed:
        _upsert_collection(db, "test_report", rows)


def sync_generic(db: Any, root: dict[str, Any]) -> None:
    sync_concrete(db, root)
    sync_test_reports(db, root)


# ---- 通用模块写入口的桥接（在它们自己的事务连接上调用） --------------------
def provision_from_concrete_entry(db: Any, entry: dict[str, Any]) -> None:
    """通用砼浇筑登记（含数字方量+配合比+浇筑编号/登记编号）自动建立核销浇筑单。"""
    key = str(entry.get("浇筑编号") or entry.get("登记编号") or "").strip()
    if not key:
        return
    try:
        volume = dom.parse_volume(entry.get("浇筑方量"))
    except ValueError:
        return  # 样例数据或非数值方量，不进入核销流程
    mix = str(entry.get("配合比编号") or "").strip()
    if not mix:
        return
    root = load_root(db)
    pour = dom.find_pour(root, pour_no=key)
    if pour is None:
        pour, error = dom.create_pour(root, {
            "pour_no": key,
            "location": entry.get("浇筑部位") or key,
            "volume": volume,
            "mix_ratio": mix,
            "owner": entry.get("负责人"),
            "note": entry.get("附注"),
            "actor": entry.get("负责人"),
        })
        if error is not None:
            return
    entry["pour_inspection_pour_id"] = pour["id"]
    entry["浇筑编号"] = key
    entry["登记编号"] = key
    save_root(db, root)


def bridge_report_entry(db: Any, entry: dict[str, Any]) -> None:
    """通用检测报告登记若能按报告编号/试块编号匹配到在办组，则驱动一次幂等签发。"""
    report_no = str(entry.get("报告编号") or "").strip()
    block_hint = str(entry.get("试块编号") or "").strip()
    result_text = str(entry.get("检测结果") or "")
    try:
        target = dom.normalize_result(result_text)
    except ValueError:
        return  # 普通样例报告或非结论性结果，不触碰核销状态
    root = load_root(db)
    block = None
    if report_no:
        block = next((b for b in root["blocks"] if b.get("report_no") == report_no), None)
    if block is None and block_hint:
        block = next((b for b in root["blocks"] if b["block_no"] == block_hint), None)
    if block is None and report_no:
        block = next((b for b in root["blocks"] if b["block_no"] == report_no), None)
    if block is None:
        return
    updated, error, _duplicated = dom.issue_block(
        root, block["id"], target,
        report_no=report_no or block.get("report_no"),
        actor=entry.get("负责人"),
        conclusion=result_text,
    )
    if error is None and updated is not None:
        entry["pour_inspection_block_id"] = updated["id"]
        entry["试块编号"] = updated["block_no"]
        entry["浇筑编号"] = updated["pour_no"]
        entry["配合比编号"] = updated["mix_ratio"]
        if updated["status"] in dom.ISSUED_STATUSES:
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = updated["status"] == dom.BLOCK_FAILED
        save_root(db, root)


# ---- 应用服务 -------------------------------------------------------------
class PourInspectionService:
    MODULE = COLLECTION

    # -- 读模型 -------------------------------------------------------------
    def meta(self) -> dict[str, Any]:
        return {
            "threshold": dom.VOLUME_THRESHOLD,
            "groups_below_threshold": dom.GROUPS_BELOW_THRESHOLD,
            "groups_from_threshold": dom.GROUPS_FROM_THRESHOLD,
            "rule_text": dom.RULE_TEXT,
            "volume_boundary_examples": [
                {"volume": 49, "required_groups": dom.required_groups(49.0)},
                {"volume": 50, "required_groups": dom.required_groups(50.0)},
            ],
            "block_statuses": [
                dom.BLOCK_REGISTERED, dom.BLOCK_RECEIVED, dom.BLOCK_PENDING_SIGN,
                dom.BLOCK_PASSED, dom.BLOCK_FAILED, dom.BLOCK_VOID,
            ],
            "request_statuses": [dom.REQUEST_WAITING, dom.REQUEST_CLAIMED, dom.REQUEST_CANCELLED],
            "pour_statuses": [dom.POUR_ACTIVE, dom.POUR_DELIVERED, dom.POUR_WITHDRAWN],
        }

    def rule_for(self, volume: Any) -> dict[str, Any]:
        value = dom.parse_volume(volume)
        return {
            "volume": value,
            "volume_text": dom.format_volume(value),
            "threshold": dom.VOLUME_THRESHOLD,
            "required_groups": dom.required_groups(value),
            "rule_text": dom.RULE_TEXT,
            "basis": "少于 50 方要求一组；从 50 方起（含 50 方）要求两组",
        }

    def overview(self) -> dict[str, Any]:
        with domain_transaction() as db:
            root = load_root(db)
            pours = [dom.credential_snapshot(root, p) for p in root["pours"]]
            blocks = [dom._block_view(b) for b in root["blocks"]]
            requests = [dict(r) for r in root["requests"]]
            waiting = [r for r in requests if r["status"] == dom.REQUEST_WAITING]
            events = list(reversed(root["events"][-80:]))
            stats = {
                "pour_total": len(root["pours"]),
                "delivered": sum(1 for p in root["pours"] if p.get("status") == dom.POUR_DELIVERED),
                "block_total": len(root["blocks"]),
                "qualified_total": sum(1 for b in root["blocks"] if b["status"] in dom.QUALIFIED_STATUSES),
                "in_progress_total": sum(1 for b in root["blocks"] if b["status"] in dom.LIVE_STATUSES),
                "failed_total": sum(1 for b in root["blocks"] if b["status"] == dom.BLOCK_FAILED),
                "waiting_total": len(waiting),
                "missing_qualified_total": sum(
                    dom.credential_snapshot(root, p)["counts"]["missing_qualified"]
                    for p in root["pours"]
                ),
            }
            return {"pours": pours, "blocks": blocks, "requests": requests,
                    "waiting_requests": waiting, "events": events, "stats": stats}

    def get_pour(self, pour_id: int) -> tuple[dict[str, Any] | None, str | None]:
        with domain_transaction() as db:
            root = load_root(db)
            pour = dom.find_pour(root, pour_id=pour_id)
            if pour is None:
                return None, f"浇筑单 {pour_id} 不存在"
            snap = dom.credential_snapshot(root, pour)
            events = [e for e in reversed(root["events"]) if e.get("pour_id") == pour_id][-60:]
            return {"pour": pour, "credential": snap, "events": events}, None

    def get_by_no(self, pour_no: str) -> tuple[dict[str, Any] | None, str | None]:
        with domain_transaction() as db:
            root = load_root(db)
            pour = dom.find_pour(root, pour_no=pour_no)
            if pour is None:
                return None, f"浇筑编号 {pour_no} 不存在"
            return {"pour": pour, "credential": dom.credential_snapshot(root, pour)}, None

    # -- 浇筑单 -------------------------------------------------------------
    def create_pour(self, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        with domain_transaction() as db:
            root = load_root(db)
            pour, error = dom.create_pour(root, data)
            if error:
                return None, error
            save_root(db, root)
            sync_generic(db, root)
            return {"pour": pour, "credential": dom.credential_snapshot(root, pour)}, None

    def correct_pour(self, pour_id: int, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        with domain_transaction() as db:
            root = load_root(db)
            pour, error = dom.correct_pour(root, pour_id, data)
            if error:
                return None, error
            save_root(db, root)
            sync_generic(db, root)
            return {"pour": pour, "credential": dom.credential_snapshot(root, pour)}, None

    # -- 试块 ---------------------------------------------------------------
    def create_block(self, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        with domain_transaction() as db:
            root = load_root(db)
            block, error, _quota = dom.register_block(root, data, source=data.get("source") or "登记")
            if error:
                return None, error
            save_root(db, root)
            sync_generic(db, root)
            pour = dom.find_pour(root, pour_id=block["pour_id"])
            return {"block": dom._block_view(block),
                    "credential": dom.credential_snapshot(root, pour)}, None

    def receive_block(self, block_id: int, actor: str | None) -> tuple[dict[str, Any] | None, str | None, bool]:
        with domain_transaction() as db:
            root = load_root(db)
            block, error, duplicated = dom.receive_block(root, block_id, actor)
            if error:
                return None, error, False
            save_root(db, root)
            sync_generic(db, root)
            pour = dom.find_pour(root, pour_id=block["pour_id"])
            return {"block": dom._block_view(block),
                    "credential": dom.credential_snapshot(root, pour)}, None, duplicated

    def issue_block(self, block_id: int, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None, bool]:
        with domain_transaction() as db:
            root = load_root(db)
            block, error, duplicated = dom.issue_block(
                root, block_id, data.get("result") or "",
                report_no=data.get("report_no"), actor=data.get("actor"),
                conclusion=data.get("conclusion"),
            )
            if error:
                return None, error, False
            save_root(db, root)
            sync_generic(db, root)
            pour = dom.find_pour(root, pour_id=block["pour_id"])
            return {"block": dom._block_view(block),
                    "credential": dom.credential_snapshot(root, pour)}, None, duplicated

    # -- 两个送检入口 -------------------------------------------------------
    def supplement(self, pour_id: int, data: dict[str, Any]) -> dict[str, Any]:
        with domain_transaction() as db:
            root = load_root(db)
            outcome = dom.submit_supplement(root, {**data, "pour_id": pour_id})
            save_root(db, root)
            sync_generic(db, root)
            pour = dom.find_pour(root, pour_id=pour_id)
            outcome["credential"] = dom.credential_snapshot(root, pour) if pour else None
            if outcome.get("block"):
                outcome["block"] = dom._block_view(outcome["block"])
            if outcome.get("request"):
                outcome["request"] = dict(outcome["request"])
            return outcome

    def claim_request(self, request_id: int, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        with domain_transaction() as db:
            root = load_root(db)
            block, error = dom.claim_request(root, request_id, data)
            if error:
                return None, error
            save_root(db, root)
            sync_generic(db, root)
            pour = dom.find_pour(root, pour_id=block["pour_id"])
            return {"block": dom._block_view(block),
                    "credential": dom.credential_snapshot(root, pour)}, None

    def assess(self, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        with domain_transaction() as db:
            root = load_root(db)
            pour = dom.find_pour(root, pour_no=data.get("pour_no"))
            if pour is None:
                return None, f"浇筑编号 {data.get('pour_no')} 不存在"
            snap = dom.credential_snapshot(root, pour)
            if data.get("mix_ratio") and str(data["mix_ratio"]).strip() != snap["mix_ratio"]:
                # 允许核对其它配合比下的名额（历史/更正场景），按该配合比即时计算。
                mix = str(data["mix_ratio"]).strip()
                relevant = [b for b in root["blocks"]
                            if b["pour_id"] == pour["id"] and str(b.get("mix_ratio")) == mix
                            and b["status"] != dom.BLOCK_VOID]
                q = sum(1 for b in relevant if b["status"] in dom.QUALIFIED_STATUSES)
                live = sum(1 for b in relevant if b["status"] in dom.LIVE_STATUSES)
                failed = sum(1 for b in relevant if b["status"] == dom.BLOCK_FAILED)
                quota = dom._quota_state(root, pour, mix)
                snap = {**snap, "mix_ratio": mix,
                        "counts": {**snap["counts"], "qualified": q, "in_progress": live, "failed": failed,
                                    "occupied_slots": quota["occupied"], "remaining_slots": quota["remaining"],
                                    "missing_qualified": max(0, quota["required"] - q)},
                        "groups": [dom._block_view(b) for b in relevant]}
            return {"assessment": snap["assessment"], "credential": snap}, None

    def claim_quota(self, data: dict[str, Any]) -> dict[str, Any]:
        """检测报告入口：试验员从检测报告侧领取新的送检名额（同样按当前方量/配合比核对）。"""
        with domain_transaction() as db:
            root = load_root(db)
            pour = dom.find_pour(root, pour_no=data.get("pour_no"))
            if pour is None:
                return {"ok": False, "message": f"浇筑编号 {data.get('pour_no')} 不存在", "credential": None}
            block, error, _quota = dom.register_block(
                root,
                {
                    "pour_id": pour["id"],
                    "block_no": data.get("block_no"),
                    "mix_ratio": data.get("mix_ratio") or pour["mix_ratio"],
                    "sender": data.get("actor") or data.get("sender") or "试验员",
                    "source": "报告领取",
                    "report_no": data.get("report_no"),
                },
                source="报告领取",
            )
            snap = dom.credential_snapshot(root, pour)
            if error:
                return {"ok": False, "message": error, "block": None, "credential": snap}
            save_root(db, root)
            sync_generic(db, root)
            return {"ok": True,
                    "message": f"试验员已从检测报告侧领取名额并登记试块 {block['block_no']}，"
                               f"该组已占 {pour['pour_no']}/{block['mix_ratio']} 的一个送检名额。",
                    "block": dom._block_view(block), "credential": snap}

    # -- 交付 ---------------------------------------------------------------
    def deliver(self, pour_id: int, actor: str | None) -> dict[str, Any]:
        with domain_transaction() as db:
            root = load_root(db)
            outcome = dom.deliver_pour(root, pour_id, actor=actor)
            if outcome.get("ok"):
                save_root(db, root)
                sync_generic(db, root)
            return outcome


pour_inspection_service = PourInspectionService()
