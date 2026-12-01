"""浇筑送检核销领域规则（纯函数，不接触存储与 HTTP）。

核心业务约定（任务 S11）：

* 送检组数按**当前浇筑方量**阈值办理：少于 50 方要求 1 组，从 50 方起要求 2 组
  （49 方 -> 1 组，50 方 -> 2 组）。
* 试块只能抵扣**同一浇筑编号 + 同一配合比**的送检名额；一支试块编号全局唯一，
  不能抵两组，也不能重复登记。
* 已由试验室接收但尚未签发的试块属于“在办占位”：占用一个名额，但**绝不能计作合格**。
* 只有“合格已签发”的独立试块组才计入实际合格数；“不合格已签发”释放所占名额，
  可由另一位送检人通过补送申请续领。
* 浇筑部位交付必须等当前（浇筑编号, 配合比, 方量阈值）下要求的各组都有
  不同试块编号的合格签发结论；重复提交同一份签发结论不得重复计数。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# ---- 方量阈值与组数 -------------------------------------------------------
VOLUME_THRESHOLD: float = 50.0
GROUPS_BELOW_THRESHOLD: int = 1
GROUPS_FROM_THRESHOLD: int = 2

RULE_TEXT = "浇筑方量 < 50 方需 1 组试块；≥ 50 方（含 50 方）需 2 组试块"

# ---- 试块送检登记状态 -----------------------------------------------------
BLOCK_REGISTERED = "已登记"        # 已办送检登记，实物尚未到试验室
BLOCK_RECEIVED = "已受理"          # 试验室已接收实物，试验在办
BLOCK_PENDING_SIGN = "待签发"      # 试验完成，等待签发结论
BLOCK_PASSED = "合格已签发"
BLOCK_FAILED = "不合格已签发"
BLOCK_VOID = "已作废"

# 占用名额的“活”状态：未出签发结论的登记都占位（可作待办跟踪）。
LIVE_STATUSES: frozenset[str] = frozenset({BLOCK_REGISTERED, BLOCK_RECEIVED, BLOCK_PENDING_SIGN})
ISSUED_STATUSES: frozenset[str] = frozenset({BLOCK_PASSED, BLOCK_FAILED})
# 计入合格的状态。
QUALIFIED_STATUSES: frozenset[str] = frozenset({BLOCK_PASSED})

# ---- 补送申请（名额不足时排队，释放后可续领） -----------------------------
REQUEST_WAITING = "等待名额"
REQUEST_CLAIMED = "已续领"
REQUEST_CANCELLED = "已取消"

# ---- 浇筑单状态 -----------------------------------------------------------
POUR_ACTIVE = "送检中"
POUR_DELIVERED = "已交付"
POUR_WITHDRAWN = "已撤回"

DELIVERY_ACTIONS = ("办理交付", "确认浇筑")


def now_text() -> str:
    """统一的本地时间戳格式，便于界面与流水阅读。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_volume(value: Any) -> float:
    """把 '48'、'52方'、'49.5 m³'、数字等解析为方量数值。

    无法识别时抛 ``ValueError``，由路由层转成 400。
    """
    if isinstance(value, bool):
        raise ValueError("浇筑方量必须是数值")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value if value is not None else "").strip()
    if not text:
        raise ValueError("浇筑方量不能为空")
    cleaned = text.replace(",", "")
    match = re.search(r"\d+(?:\.\d+)?", cleaned)
    if not match:
        raise ValueError(f"无法识别浇筑方量：{value!r}")
    return float(match.group(0))


def format_volume(volume: float) -> str:
    """48.0 -> '48'，52.5 -> '52.5'。"""
    if abs(volume - round(volume)) < 1e-9:
        return str(int(round(volume)))
    return f"{volume:g}"


def required_groups(volume: float) -> int:
    """按方量阈值返回要求的试块组数：<50 一组，>=50 两组。"""
    return GROUPS_FROM_THRESHOLD if volume >= VOLUME_THRESHOLD else GROUPS_BELOW_THRESHOLD


def normalize_result(result: str) -> str:
    """把界面/接口传入的结论归一为 合格已签发 / 不合格已签发。"""
    text = str(result or "").strip()
    if text in ("合格", "合格已签发", "pass", "Pass", "PASS", "ok", "OK"):
        return BLOCK_PASSED
    if text in ("不合格", "不合格已签发", "fail", "Fail", "FAIL", "ng", "NG"):
        return BLOCK_FAILED
    if "不合格" in text:
        return BLOCK_FAILED
    if "合格" in text:
        return BLOCK_PASSED
    raise ValueError(f"检测结论只能是“合格”或“不合格”，收到：{result!r}")


# ---- 根文档结构 -----------------------------------------------------------
def new_root() -> dict[str, Any]:
    """核销工作台的唯一根文档（整体存在 pour_inspection 集合的一行里）。"""
    return {
        "seq": {"pour": 0, "block": 0, "request": 0, "event": 0},
        "pours": [],
        "blocks": [],
        "requests": [],
        "events": [],
    }


def add_event(
    root: dict[str, Any],
    kind: str,
    message: str,
    *,
    pour_id: int | None = None,
    block_id: int | None = None,
    request_id: int | None = None,
    actor: str | None = None,
    at: str | None = None,
) -> dict[str, Any]:
    root["seq"]["event"] += 1
    event = {
        "id": root["seq"]["event"],
        "at": at or now_text(),
        "kind": kind,
        "message": message,
        "pour_id": pour_id,
        "block_id": block_id,
        "request_id": request_id,
        "actor": actor or "",
    }
    root["events"].append(event)
    # 流水只保留最近 300 条，避免无限增长。
    if len(root["events"]) > 300:
        root["events"] = root["events"][-300:]
    return event


def find_pour(root: dict[str, Any], pour_id: int | None = None, pour_no: str | None = None) -> dict[str, Any] | None:
    if pour_id is not None:
        return next((p for p in root["pours"] if p["id"] == int(pour_id)), None)
    if pour_no is not None:
        key = str(pour_no).strip()
        return next((p for p in root["pours"] if str(p.get("pour_no")) == key), None)
    return None


def find_block(root: dict[str, Any], block_id: int) -> dict[str, Any] | None:
    return next((b for b in root["blocks"] if b["id"] == int(block_id)), None)


def find_request(root: dict[str, Any], request_id: int) -> dict[str, Any] | None:
    return next((r for r in root["requests"] if r["id"] == int(request_id)), None)


# ---- 凭据快照（读模型） ---------------------------------------------------
def _block_view(block: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": block["id"],
        "block_no": block["block_no"],
        "pour_id": block["pour_id"],
        "pour_no": block["pour_no"],
        "mix_ratio": block["mix_ratio"],
        "source": block.get("source", "登记"),
        "sender": block.get("sender", ""),
        "status": block["status"],
        "report_no": block.get("report_no", ""),
        "result": block.get("result", ""),
        "conclusion": block.get("conclusion", ""),
        "created_at": block.get("created_at", ""),
        "received_at": block.get("received_at") or "",
        "issued_at": block.get("issued_at") or "",
        "request_id": block.get("request_id"),
    }


def credential_snapshot(root: dict[str, Any], pour: dict[str, Any]) -> dict[str, Any]:
    """生成一份“浇筑送检欠件凭据”：规则、分组核销、名额与缺口。"""
    volume = float(pour["volume"])
    required = required_groups(volume)
    mix = str(pour["mix_ratio"]).strip()
    pour_id = int(pour["id"])

    current_blocks = [
        b for b in root["blocks"]
        if b["pour_id"] == pour_id and str(b.get("mix_ratio")) == mix and b["status"] != BLOCK_VOID
    ]
    qualified = [b for b in current_blocks if b["status"] in QUALIFIED_STATUSES]
    failed = [b for b in current_blocks if b["status"] == BLOCK_FAILED]
    in_progress = [b for b in current_blocks if b["status"] in LIVE_STATUSES]

    occupied_slots = len(qualified) + len(in_progress)
    remaining_slots = max(0, required - occupied_slots)
    missing_qualified = max(0, required - len(qualified))

    qualified_nos = [b["block_no"] for b in qualified]
    distinct_qualified = len(set(qualified_nos)) == len(qualified_nos)
    deliverable = len(qualified) >= required and distinct_qualified

    # 同一浇筑编号但配合比/方量已更正前的旧组：保留原结论，但不抵扣当前交付。
    superseded = [
        b for b in root["blocks"]
        if b["pour_id"] == pour_id
        and str(b.get("mix_ratio")) != mix
        and b["status"] != BLOCK_VOID
    ]
    waiting = [
        r for r in root["requests"]
        if r["pour_id"] == pour_id and str(r.get("mix_ratio")) == mix and r["status"] == REQUEST_WAITING
    ]

    blockers: list[str] = []
    notices: list[str] = []
    if not deliverable:
        if len(qualified) < required:
            blockers.append(
                f"当前 {format_volume(volume)} 方/{mix} 按规则需 {required} 组同配合比合格报告，"
                f"已确认合格 {len(qualified)} 组，实际还缺 {missing_qualified} 组合格报告"
            )
        if in_progress:
            detail = "、".join(f"{b['block_no']}（{b['status']}）" for b in in_progress)
            blockers.append(f"另有 {len(in_progress)} 组已受理/在办未签发：{detail}；未签发不能计合格")
    if failed:
        detail = "、".join(b["block_no"] for b in failed)
        notices.append(f"{len(failed)} 组试验不合格（{detail}），名额已释放，可由其他送检人补送或续领")
    if superseded:
        old_detail = "、".join(
            f"{b['block_no']}({b['mix_ratio']}/{b['status']})" for b in superseded
        )
        notices.append(f"旧配合比/旧方量试块 {len(superseded)} 组：{old_detail}，只能出原结论，不能抵扣更正后的 {mix}/{format_volume(volume)} 交付")

    assessment = (
        f"{pour['pour_no']} 核对：当前 {format_volume(volume)} 方、配合比 {mix}，"
        f"按阈值需 {required} 组；已受理/在办 {len(in_progress)} 组先占 {len(in_progress)} 个名额，"
        f"合格 {len(qualified)} 组，不合格释放 {len(failed)} 组；"
        f"施工员当前还能再派 {remaining_slots} 组，实际缺 {missing_qualified} 组合格报告。"
    )

    return {
        "credential_no": f"QZ-{pour['pour_no']}",
        "pour_id": pour_id,
        "pour_no": pour["pour_no"],
        "location": pour.get("location", ""),
        "owner": pour.get("owner", ""),
        "volume": volume,
        "volume_text": pour.get("volume_text", format_volume(volume)),
        "mix_ratio": mix,
        "revision": int(pour.get("revision", 1)),
        "rule": {
            "threshold": VOLUME_THRESHOLD,
            "required_groups": required,
            "rule_text": RULE_TEXT,
        },
        "required_groups": required,
        "counts": {
            "required": required,
            "qualified": len(qualified),
            "in_progress": len(in_progress),
            "failed": len(failed),
            "occupied_slots": occupied_slots,
            "remaining_slots": remaining_slots,
            "missing_qualified": missing_qualified,
            "waiting_requests": len(waiting),
            "superseded": len(superseded),
        },
        "deliverable": bool(deliverable),
        "blockers": blockers,
        "notices": notices,
        "assessment": assessment,
        "groups": [_block_view(b) for b in current_blocks],
        "superseded_groups": [_block_view(b) for b in superseded],
        "waiting_requests": [dict(r) for r in waiting],
        "delivery": pour.get("delivery"),
        "status": pour.get("status", POUR_ACTIVE),
    }


# ---- 浇筑单：登记 / 更正 ---------------------------------------------------
def create_pour(root: dict[str, Any], data: dict[str, Any], at: str | None = None) -> tuple[dict[str, Any] | None, str | None]:
    at = at or now_text()
    pour_no = str(data.get("pour_no") or "").strip()
    if not pour_no:
        return None, "浇筑编号不能为空（例如 P32）"
    if find_pour(root, pour_no=pour_no) is not None:
        return None, f"浇筑编号 {pour_no} 已存在，同一浇筑编号请用“更正”调整方量/配合比"
    try:
        volume = parse_volume(data.get("volume"))
    except ValueError as exc:
        return None, str(exc)
    mix = str(data.get("mix_ratio") or "").strip()
    if not mix:
        return None, "配合比编号不能为空（例如 M1、M2）"

    root["seq"]["pour"] += 1
    rev = {
        "revision": 1,
        "volume": volume,
        "volume_text": str(data.get("volume") or format_volume(volume)),
        "mix_ratio": mix,
        "reason": str(data.get("reason") or "原报登记"),
        "actor": str(data.get("actor") or data.get("owner") or "浇筑员"),
        "at": at,
    }
    pour = {
        "id": root["seq"]["pour"],
        "pour_no": pour_no,
        "location": str(data.get("location") or f"浇筑部位-{pour_no}").strip(),
        "volume": volume,
        "volume_text": rev["volume_text"],
        "mix_ratio": mix,
        "owner": str(data.get("owner") or "浇筑员").strip(),
        "note": str(data.get("note") or ""),
        "revision": 1,
        "revisions": [rev],
        "status": POUR_ACTIVE,
        "delivery": None,
        "created_at": at,
        "updated_at": at,
    }
    root["pours"].append(pour)
    add_event(
        root, "pour_created",
        f"浇筑单 {pour_no} 登记：{format_volume(volume)} 方、配合比 {mix}，"
        f"按方量阈值需 {required_groups(volume)} 组试块，生成浇筑送检欠件凭据 QZ-{pour_no}。",
        pour_id=pour["id"], actor=pour["owner"], at=at,
    )
    return pour, None


def correct_pour(root: dict[str, Any], pour_id: int, data: dict[str, Any], at: str | None = None) -> tuple[dict[str, Any] | None, str | None]:
    at = at or now_text()
    pour = find_pour(root, pour_id=pour_id)
    if pour is None:
        return None, f"浇筑单 {pour_id} 不存在"
    if pour.get("status") == POUR_DELIVERED:
        return None, f"浇筑单 {pour['pour_no']} 已办理交付，不能再更正方量/配合比"

    old_volume = float(pour["volume"])
    old_mix = str(pour["mix_ratio"])
    try:
        new_volume = parse_volume(data["volume"]) if data.get("volume") not in (None, "") else old_volume
    except ValueError as exc:
        return None, str(exc)
    new_mix = str(data.get("mix_ratio") or "").strip() or old_mix

    if abs(new_volume - old_volume) < 1e-9 and new_mix == old_mix:
        return None, "更正后的方量与配合比和当前一致，无需更正"

    root["seq"]["pour"] += 0  # 更正不新增浇筑单
    pour["revision"] = int(pour.get("revision", 1)) + 1
    record = {
        "revision": pour["revision"],
        "volume": new_volume,
        "volume_text": str(data.get("volume") or format_volume(new_volume)),
        "mix_ratio": new_mix,
        "reason": str(data.get("reason") or "浇筑员提交更正"),
        "actor": str(data.get("actor") or pour.get("owner") or "浇筑员"),
        "at": at,
        "prev_volume": old_volume,
        "prev_mix": old_mix,
        "required_before": required_groups(old_volume),
        "required_after": required_groups(new_volume),
    }
    pour["revisions"].append(record)
    pour["volume"] = new_volume
    pour["volume_text"] = record["volume_text"]
    pour["mix_ratio"] = new_mix
    pour["updated_at"] = at
    if data.get("location"):
        pour["location"] = str(data["location"]).strip()
    add_event(
        root, "pour_corrected",
        f"{pour['pour_no']} 第 {pour['revision']} 次更正："
        f"{format_volume(old_volume)}方/{old_mix}（需 {record['required_before']} 组）→ "
        f"{format_volume(new_volume)}方/{new_mix}（需 {record['required_after']} 组）；"
        f"更正前同编号旧配比试块只出原结论，不再抵扣更正后交付。原因：{record['reason']}",
        pour_id=pour["id"], actor=record["actor"], at=at,
    )
    return pour, None


# ---- 试块送检登记 ---------------------------------------------------------
def _quota_state(root: dict[str, Any], pour: dict[str, Any], mix: str) -> dict[str, int]:
    required = required_groups(float(pour["volume"]))
    live_or_qualified = [
        b for b in root["blocks"]
        if b["pour_id"] == pour["id"]
        and str(b.get("mix_ratio")) == mix
        and b["status"] in LIVE_STATUSES | QUALIFIED_STATUSES
    ]
    occupied = len(live_or_qualified)
    return {
        "required": required,
        "occupied": occupied,
        "remaining": max(0, required - occupied),
    }


def register_block(
    root: dict[str, Any],
    data: dict[str, Any],
    *,
    source: str = "登记",
    at: str | None = None,
    _quota_checked: bool = False,
) -> tuple[dict[str, Any] | None, str | None, dict[str, Any] | None]:
    """登记一组试块。返回 (block, error, quota_info)。

    名额已满时返回错误码信息（error 文案），由上层决定是否转成补送排队申请。
    """
    at = at or now_text()
    pour = find_pour(root, pour_id=data.get("pour_id") if data.get("pour_id") is not None else None,
                    pour_no=data.get("pour_no"))
    if pour is None:
        return None, "未找到对应的浇筑编号，请先登记浇筑单", None

    block_no = str(data.get("block_no") or "").strip()
    if not block_no:
        return None, "试块编号不能为空（一支试块对应一组）", None
    if any(b["block_no"] == block_no for b in root["blocks"]):
        return None, f"试块编号 {block_no} 已登记过；一支试块编号不能抵两组，也不能重复登记", None

    mix = str(data.get("mix_ratio") or pour["mix_ratio"]).strip()
    quota = _quota_state(root, pour, mix)
    if not _quota_checked and quota["remaining"] <= 0:
        return None, (
            f"浇筑单 {pour['pour_no']} 当前 {format_volume(float(pour['volume']))} 方/{mix} "
            f"按规则需 {quota['required']} 组，现有 {quota['occupied']} 组已占名额"
            f"（在办或已合格），送检名额已满；可等待不合格释放后由其他送检人续领"
        ), quota

    root["seq"]["block"] += 1
    block = {
        "id": root["seq"]["block"],
        "pour_id": pour["id"],
        "pour_no": pour["pour_no"],
        "block_no": block_no,
        "mix_ratio": mix,
        "volume_snapshot": float(pour["volume"]),
        "source": str(data.get("source") or source),
        "sender": str(data.get("sender") or data.get("actor") or "送检员").strip(),
        "status": BLOCK_REGISTERED,
        "report_no": str(data.get("report_no") or "").strip(),
        "result": "",
        "conclusion": str(data.get("conclusion") or ""),
        "request_id": data.get("request_id"),
        "created_at": at,
        "received_at": None,
        "issued_at": None,
        "issuer": "",
    }
    root["blocks"].append(block)
    add_event(
        root, "block_registered",
        f"试块 {block_no} 办理送检登记：{pour['pour_no']}/{mix}，来源「{block['source']}」，"
        f"送检人 {block['sender']}；当前名额 {quota['occupied'] + 1}/{quota['required']}。",
        pour_id=pour["id"], block_id=block["id"], actor=block["sender"], at=at,
    )
    return block, None, quota


def receive_block(root: dict[str, Any], block_id: int, actor: str | None = None, at: str | None = None) -> tuple[dict[str, Any] | None, str | None, bool]:
    at = at or now_text()
    block = find_block(root, block_id)
    if block is None:
        return None, f"试块登记 {block_id} 不存在", False
    if block["status"] == BLOCK_RECEIVED or block["status"] == BLOCK_PENDING_SIGN:
        return block, None, True  # 重复接收幂等
    if block["status"] in ISSUED_STATUSES:
        return None, f"试块 {block['block_no']} 已签发（{block['status']}），无需再接收", False
    if block["status"] == BLOCK_VOID:
        return None, f"试块 {block['block_no']} 已作废", False
    block["status"] = BLOCK_RECEIVED
    block["received_at"] = at
    block["receiver"] = str(actor or "试验室接收员").strip()
    add_event(
        root, "block_received",
        f"试验室已接收实物试块 {block['block_no']}（{block['pour_no']}/{block['mix_ratio']}），"
        f"转入试验在办；未签发前只作在办占位，不计合格。",
        pour_id=block["pour_id"], block_id=block["id"], actor=block.get("receiver"), at=at,
    )
    return block, None, False


def issue_block(
    root: dict[str, Any],
    block_id: int,
    result: str,
    *,
    report_no: str | None = None,
    actor: str | None = None,
    conclusion: str | None = None,
    at: str | None = None,
) -> tuple[dict[str, Any] | None, str | None, bool]:
    """试验室提交签发结论。重复提交同一结论幂等，不重复计数。"""
    at = at or now_text()
    block = find_block(root, block_id)
    if block is None:
        return None, f"试块登记 {block_id} 不存在", False
    try:
        target_status = normalize_result(result)
    except ValueError as exc:
        return None, str(exc), False

    if block["status"] in ISSUED_STATUSES:
        same = block["status"] == target_status or (report_no and block.get("report_no") == str(report_no).strip())
        if same:
            add_event(
                root, "report_resubmitted",
                f"重复提交首组/原报告 {block.get('report_no') or block['block_no']} 的签发结论"
                f"（{block['result']}），系统按同一试块编号幂等处理，不重复计数、不改变交付状态。",
                pour_id=block["pour_id"], block_id=block["id"], actor=actor or block.get("issuer"), at=at,
            )
            return block, None, True
        return None, (
            f"试块 {block['block_no']} 已签发为「{block['result']}」，同一试块不能改判为「{result}」；"
            f"如需纠正请按复检/新组流程办理"
        ), False

    if block["status"] not in LIVE_STATUSES:
        return None, f"试块 {block['block_no']} 当前状态为 {block['status']}，不能签发", False

    report = str(report_no or block.get("report_no") or f"RPT-{block['block_no']}").strip()
    block["status"] = target_status
    block["result"] = "合格" if target_status == BLOCK_PASSED else "不合格"
    block["report_no"] = report
    block["issued_at"] = at
    block["issuer"] = str(actor or "试验室签发员").strip()
    if conclusion is not None:
        block["conclusion"] = str(conclusion)

    if target_status == BLOCK_PASSED:
        message = (
            f"试验室签发：试块 {block['block_no']}（{block['pour_no']}/{block['mix_ratio']}）结论合格，"
            f"报告编号 {report}，计入该浇筑当前配合比的实际合格数。"
        )
        kind = "block_issued_pass"
    else:
        message = (
            f"试验室签发：试块 {block['block_no']}（{block['pour_no']}/{block['mix_ratio']}）结论不合格，"
            f"报告编号 {report}；该组所占送检名额立即释放，可由另一位送检人续领补送。"
        )
        kind = "block_issued_fail"
    add_event(root, kind, message, pour_id=block["pour_id"], block_id=block["id"],
              actor=block["issuer"], at=at)
    return block, None, False


# ---- 补送申请与续领 -------------------------------------------------------
def submit_supplement(root: dict[str, Any], data: dict[str, Any], at: str | None = None) -> dict[str, Any]:
    """施工员发起补送（砼浇筑入口）。

    有名额：直接登记一组新试块；名额已满：留下一条“等待名额”的补送申请，
    待不合格释放后由其他送检人续领。
    """
    at = at or now_text()
    pour = find_pour(root, pour_id=data.get("pour_id"), pour_no=data.get("pour_no"))
    if pour is None:
        return {"ok": False, "message": "未找到对应的浇筑编号，请先登记浇筑单", "block": None, "request": None}

    block_no = str(data.get("block_no") or "").strip()
    sender = str(data.get("sender") or data.get("actor") or "送检员").strip()
    mix = str(data.get("mix_ratio") or pour["mix_ratio"]).strip()

    # 试块编号若已被正式登记占用，直接拒绝（不能用同一编号补送）。
    if block_no and any(b["block_no"] == block_no for b in root["blocks"]):
        return {"ok": False, "message": f"试块编号 {block_no} 已登记过，一支试块编号不能抵两组",
                "block": None, "request": None}

    quota = _quota_state(root, pour, mix)
    if quota["remaining"] > 0:
        block, error, _ = register_block(
            root,
            {"pour_id": pour["id"], "block_no": block_no or f"K-{pour['pour_no']}-{mix}-AUTO",
             "mix_ratio": mix, "sender": sender, "source": "补送"},
            source="补送", at=at, _quota_checked=True,
        )
        if error:
            return {"ok": False, "message": error, "block": None, "request": None}
        return {
            "ok": True,
            "message": f"补送登记成功：试块 {block['block_no']} 已占 {pour['pour_no']}/{mix} 的一个名额，"
                       f"当前名额 {quota['occupied'] + 1}/{quota['required']}，请尽快送试验室接收。",
            "block": block, "request": None,
        }

    # 名额已满：登记为等待中的补送申请（两位送检人同时操作时，只有一位能拿到名额）。
    root["seq"]["request"] += 1
    request = {
        "id": root["seq"]["request"],
        "pour_id": pour["id"],
        "pour_no": pour["pour_no"],
        "mix_ratio": mix,
        "proposed_block_no": block_no,
        "sender": sender,
        "status": REQUEST_WAITING,
        "reason": f"当前 {format_volume(float(pour['volume']))} 方/{mix} 需 {quota['required']} 组，"
                  f"已有 {quota['occupied']} 组占位/合格，补送时名额为 0",
        "created_at": at,
        "claimed_at": None,
        "block_id": None,
    }
    root["requests"].append(request)
    add_event(
        root, "supplement_waiting",
        f"送检人 {sender} 申请补送 {pour['pour_no']}/{mix}（拟用试块编号 {block_no or '待编'}），"
        f"因名额已满进入待领队列；待在办组签发不合格释放名额后可续领。",
        pour_id=pour["id"], request_id=request["id"], actor=sender, at=at,
    )
    return {
        "ok": False,
        "message": f"补送未占用名额：{request['reason']}。已登记补送申请 #{request['id']}（{sender}），"
                   f"有名额释放时可由该送检人续领。",
        "block": None,
        "request": request,
    }


def claim_request(root: dict[str, Any], request_id: int, data: dict[str, Any], at: str | None = None) -> tuple[dict[str, Any] | None, str | None]:
    """另一位送检人对等待中的补送申请办理续领（不合格释放名额后）。"""
    at = at or now_text()
    request = find_request(root, request_id)
    if request is None:
        return None, f"补送申请 {request_id} 不存在"
    if request["status"] != REQUEST_WAITING:
        return None, f"补送申请 #{request_id} 当前状态为 {request['status']}，不能续领"
    pour = find_pour(root, pour_id=request["pour_id"])
    if pour is None:
        return None, "补送申请关联的浇筑单不存在"

    mix = str(request.get("mix_ratio") or pour["mix_ratio"]).strip()
    quota = _quota_state(root, pour, mix)
    if quota["remaining"] <= 0:
        return None, (
            f"暂无可续领名额：{pour['pour_no']}/{mix} 需 {quota['required']} 组，"
            f"已有 {quota['occupied']} 组占位/合格；请等待不合格结论释放名额"
        )

    block_no = str(data.get("block_no") or request.get("proposed_block_no") or "").strip()
    if not block_no:
        block_no = f"K-{pour['pour_no']}-{mix}-R{request['id']}"
    if any(b["block_no"] == block_no for b in root["blocks"]):
        return None, f"试块编号 {block_no} 已登记过，不能用于续领"

    sender = str(data.get("sender") or request.get("sender") or "送检员").strip()
    block, error, _ = register_block(
        root,
        {"pour_id": pour["id"], "block_no": block_no, "mix_ratio": mix,
         "sender": sender, "source": "续领", "request_id": request["id"]},
        source="续领", at=at, _quota_checked=True,
    )
    if error:
        return None, error

    request["status"] = REQUEST_CLAIMED
    request["claimed_at"] = at
    request["block_id"] = block["id"]
    request["sender"] = sender
    add_event(
        root, "request_claimed",
        f"送检人 {sender} 续领释放名额，补送申请 #{request['id']} 转为试块登记 {block_no}"
        f"（{pour['pour_no']}/{mix}，来源「续领」）。",
        pour_id=pour["id"], block_id=block["id"], request_id=request["id"], actor=sender, at=at,
    )
    return block, None


# ---- 交付 ---------------------------------------------------------------
def deliver_pour(root: dict[str, Any], pour_id: int, actor: str | None = None, at: str | None = None) -> dict[str, Any]:
    """凭欠件凭据办理砼浇筑部位交付；未满足两组独立合格结论一律放行失败。"""
    at = at or now_text()
    pour = find_pour(root, pour_id=pour_id)
    if pour is None:
        return {"ok": False, "message": f"浇筑单 {pour_id} 不存在", "credential": None}
    snap = credential_snapshot(root, pour)

    if pour.get("status") == POUR_DELIVERED and pour.get("delivery"):
        return {
            "ok": True,
            "already": True,
            "message": f"浇筑单 {pour['pour_no']} 已凭 {snap['credential_no']} 办理交付，"
                       f"重复办理不提前放行、不重复计算。",
            "pour": pour,
            "delivery": pour.get("delivery"),
            "credential": snap,
        }

    if not snap["deliverable"]:
        reasons = "；".join(snap["blockers"] + snap["notices"])
        return {
            "ok": False,
            "message": f"浇筑单 {pour['pour_no']} 暂不能交付：{reasons}",
            "credential": snap,
        }

    qualified_groups = [b for b in root["blocks"]
                        if b["pour_id"] == pour["id"]
                        and str(b.get("mix_ratio")) == str(pour["mix_ratio"])
                        and b["status"] in QUALIFIED_STATUSES]
    delivery = {
        "delivered_at": at,
        "actor": str(actor or pour.get("owner") or "施工员").strip(),
        "credential_no": snap["credential_no"],
        "required_groups": snap["required_groups"],
        "qualified_block_ids": [b["id"] for b in qualified_groups],
        "block_nos": [b["block_no"] for b in qualified_groups],
        "report_nos": [b.get("report_no") or f"RPT-{b['block_no']}" for b in qualified_groups],
        "mix_ratio": pour["mix_ratio"],
        "volume": float(pour["volume"]),
    }
    pour["status"] = POUR_DELIVERED
    pour["delivery"] = delivery
    pour["updated_at"] = at
    add_event(
        root, "pour_delivered",
        f"砼浇筑 {pour['pour_no']}（{pour['location']}，{format_volume(float(pour['volume']))}方/{pour['mix_ratio']}）"
        f"凭 {snap['credential_no']} 办理部位交付：{len(qualified_groups)} 组独立同配比合格试块 "
        f"（{'、'.join(delivery['block_nos'])}）全部确认。",
        pour_id=pour["id"], actor=delivery["actor"], at=at,
    )
    return {"ok": True, "already": False,
            "message": f"浇筑单 {pour['pour_no']} 已凭欠件凭据 {snap['credential_no']} 办理交付"
                       f"（{len(qualified_groups)} 组 M{pour['mix_ratio']} 合格结果）。",
            "pour": pour, "credential": credential_snapshot(root, pour), "delivery": delivery}
