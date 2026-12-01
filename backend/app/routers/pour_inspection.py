"""浇筑送检核销接口：浇筑单、欠件凭据、试块登记/接收/签发、补送续领与交付。

所有业务规则在 ``app.services.pour_domain`` / ``pour_inspection_service`` 中，
路由只做参数承接与回执。规则类拒绝（名额满、未达标交付）按工作台约定返回
HTTP 200 + ``{ok: false, message, ...}``，与通用资源接口的 ActionResult 一致；
请求本身无法处理（编号不存在、方量不可解析）返回 4xx。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.pour_inspection import pour_inspection_service as service

router = APIRouter(prefix="/api/pour-inspection", tags=["浇筑送检核销"])


# ---- 请求契约 -------------------------------------------------------------
class PourCreatePayload(BaseModel):
    pour_no: str = Field(description="浇筑编号，例如 P32；同一编号的更正挂在同一单上")
    volume: Any = Field(description="当前浇筑方量（数值或带“方”的文本）")
    mix_ratio: str = Field(description="配合比编号，例如 M1、M2")
    location: str | None = None
    owner: str | None = None
    note: str | None = None
    reason: str | None = None
    actor: str | None = None


class CorrectPayload(BaseModel):
    volume: Any | None = None
    mix_ratio: str | None = None
    location: str | None = None
    reason: str | None = None
    actor: str | None = None


class BlockCreatePayload(BaseModel):
    pour_id: int | None = None
    pour_no: str | None = None
    block_no: str
    mix_ratio: str | None = None
    sender: str | None = None
    actor: str | None = None
    source: str | None = None
    report_no: str | None = None
    conclusion: str | None = None


class ReceivePayload(BaseModel):
    actor: str | None = None


class IssuePayload(BaseModel):
    result: str = Field(description="合格 或 不合格")
    report_no: str | None = None
    actor: str | None = None
    conclusion: str | None = None


class SupplementPayload(BaseModel):
    block_no: str | None = None
    sender: str | None = None
    actor: str | None = None
    mix_ratio: str | None = None


class ClaimPayload(BaseModel):
    block_no: str | None = None
    sender: str | None = None
    actor: str | None = None


class QuotaAssessPayload(BaseModel):
    pour_no: str
    mix_ratio: str | None = None


class QuotaClaimPayload(BaseModel):
    pour_no: str
    block_no: str
    mix_ratio: str | None = None
    actor: str | None = None
    sender: str | None = None
    report_no: str | None = None


class DeliverPayload(BaseModel):
    actor: str | None = None


def _fail_status(error: str) -> HTTPException:
    status = 404 if "不存在" in error else 400
    return HTTPException(status_code=status, detail=error)


# ---- 规则与总览 -----------------------------------------------------------
@router.get("/meta")
def get_meta() -> dict[str, Any]:
    return service.meta()


@router.get("/rule")
def get_rule(volume: str = Query(..., description="浇筑方量，例如 49、50")) -> dict[str, Any]:
    try:
        return service.rule_for(volume)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/overview")
def get_overview() -> dict[str, Any]:
    return service.overview()


# ---- 浇筑单与欠件凭据 ------------------------------------------------------
@router.get("/pours/by-no/{pour_no}")
def get_pour_by_no(pour_no: str) -> dict[str, Any]:
    payload, error = service.get_by_no(pour_no)
    if error:
        raise _fail_status(error)
    return {"ok": True, **payload}


@router.get("/pours/{pour_id}")
def get_pour(pour_id: int) -> dict[str, Any]:
    payload, error = service.get_pour(pour_id)
    if error:
        raise _fail_status(error)
    return {"ok": True, **payload}


@router.get("/pours/{pour_id}/credential")
def get_credential(pour_id: int) -> dict[str, Any]:
    payload, error = service.get_pour(pour_id)
    if error:
        raise _fail_status(error)
    return {"ok": True, "credential": payload["credential"], "pour": payload["pour"]}


@router.post("/pours")
def create_pour(payload: PourCreatePayload) -> dict[str, Any]:
    result, error = service.create_pour(payload.model_dump(exclude_none=True))
    if error:
        raise _fail_status(error)
    return {"ok": True, "message": f"浇筑单 {result['pour']['pour_no']} 已登记并生成欠件凭据", **result}


@router.post("/pours/{pour_id}/correct")
def correct_pour(pour_id: int, payload: CorrectPayload) -> dict[str, Any]:
    result, error = service.correct_pour(pour_id, payload.model_dump(exclude_none=True))
    if error:
        raise _fail_status(error)
    return {
        "ok": True,
        "message": f"浇筑单 {result['pour']['pour_no']} 已更正，送检规则按当前方量/配合比重算",
        **result,
    }


# ---- 试块登记 / 接收 / 签发 ----------------------------------------------
@router.post("/blocks")
def create_block(payload: BlockCreatePayload) -> dict[str, Any]:
    result, error = service.create_block(payload.model_dump(exclude_none=True))
    if error:
        raise _fail_status(error)
    return {"ok": True, "message": f"试块 {result['block']['block_no']} 送检登记已建立", **result}


@router.post("/blocks/{block_id}/receive")
def receive_block(block_id: int, payload: ReceivePayload | None = None) -> dict[str, Any]:
    actor = payload.actor if payload else None
    result, error, duplicated = service.receive_block(block_id, actor)
    if error:
        raise _fail_status(error)
    message = (
        f"试块 {result['block']['block_no']} 已受理（重复接收幂等）"
        if duplicated else f"试验室已接收试块 {result['block']['block_no']}，转入试验在办"
    )
    return {"ok": True, "duplicated": duplicated, "message": message, **result}


@router.post("/blocks/{block_id}/issue")
def issue_block(block_id: int, payload: IssuePayload) -> dict[str, Any]:
    result, error, duplicated = service.issue_block(block_id, payload.model_dump(exclude_none=True))
    if error:
        raise _fail_status(error)
    if duplicated:
        message = (
            f"试块 {result['block']['block_no']} 的签发结论已存在（{result['block']['result']}），"
            "重复提交按同一试块幂等处理，未重复计数"
        )
    else:
        message = f"试块 {result['block']['block_no']} 签发结论已提交：{result['block']['result']}"
    return {"ok": True, "duplicated": duplicated, "message": message, **result}


# ---- 两个送检入口：砼浇筑补送 / 检测报告领名额 -----------------------------
@router.post("/pours/{pour_id}/supplements")
def supplement(pour_id: int, payload: SupplementPayload) -> dict[str, Any]:
    return service.supplement(pour_id, payload.model_dump(exclude_none=True))


@router.post("/requests/{request_id}/claim")
def claim_request(request_id: int, payload: ClaimPayload) -> dict[str, Any]:
    result, error = service.claim_request(request_id, payload.model_dump(exclude_none=True))
    if error:
        return {"ok": False, "message": error}
    return {"ok": True, "message": f"补送申请 #{request_id} 已续领并登记试块 {result['block']['block_no']}", **result}


@router.post("/quota/assess")
def assess_quota(payload: QuotaAssessPayload) -> dict[str, Any]:
    result, error = service.assess(payload.model_dump(exclude_none=True))
    if error:
        raise _fail_status(error)
    return {"ok": True, **result}


@router.post("/quota/claim")
def claim_quota(payload: QuotaClaimPayload) -> dict[str, Any]:
    return service.claim_quota(payload.model_dump(exclude_none=True))


# ---- 交付 ----------------------------------------------------------------
@router.post("/pours/{pour_id}/deliver")
def deliver_pour(pour_id: int, payload: DeliverPayload | None = None) -> dict[str, Any]:
    actor = payload.actor if payload else None
    return service.deliver(pour_id, actor)
