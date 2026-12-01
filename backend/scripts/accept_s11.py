#!/usr/bin/env python3
"""S11 浇筑送检核销 —— 端到端验收脚本（仅用标准库）。

完整复现任务书的验收顺序：

1. 分别录 49 / 50 方，核对阈值（<50 一组、>=50 两组），并验证 49 方一组即可交付、
   50 方未齐两组被拦截；
2. P32 原报 48 方/M1，首组 M1 先被试验室接收；
3. 浇筑员更正 P32 为 52 方/M2；M1 组仍出原结论但不得抵扣更正后交付；
4. 现场送来的 P32/M2 首组已受理、未签发；核对名额判断（先占一组、还能派一组）；
5. 第一组 M2 结果未出时，两位送检人并发补送：恰好一人拿到名额，另一人进入待领队列；
   检测报告入口在名额满时同样被规则拦截；
6. 原 M2 样品签发不合格 -> 名额释放；第二位送检人续领排队申请；
7. 先只出一组 M2 合格 -> 交付仍被拦截（未提前放行）；
8. 两组独立 M2（补送李甲 + 续领王乙）均合格 -> 凭欠件凭据交付；
9. 重复提交首组/原报告结论、重复登记同编号报告 -> 不提前放行、不多算。

用法：
    .venv/bin/python scripts/accept_s11.py                # 自动起临时库服务
    BASE_URL=http://127.0.0.1:8000 .venv/bin/python scripts/accept_s11.py  # 打已有服务
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(cond), detail))
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"\n         -> {detail}" if detail and not cond else ""))


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def call(self, method: str, path: str, body=None, query: dict | None = None):
        url = f"{self.base}{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {"detail": raw}
            return exc.code, payload

    def get(self, path, query=None):
        return self.call("GET", path, query=query)

    def post(self, path, body=None):
        return self.call("POST", path, body=body or {})


def wait_health(client: Client, timeout: float = 40.0) -> None:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            status, data = client.get("/api/health")
            if status == 200 and data.get("ok"):
                return
            last = str(data)
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f"后端健康检查超时：{last}")


def start_server():
    db_path = Path(tempfile.mkdtemp(prefix="s11-accept-")) / "workbench.sqlite3"
    port = free_port()
    log_path = Path("/tmp/s11-accept-server.log")
    log = log_path.open("w", encoding="utf-8")
    env = os.environ.copy()
    env["WORKBENCH_DB"] = str(db_path)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND_DIR), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    client = Client(f"http://127.0.0.1:{port}")
    wait_health(client)
    return client, proc, log, db_path


def main() -> int:
    external = os.environ.get("BASE_URL")
    proc = log = db_path = None
    if external:
        client = Client(external)
        wait_health(client)
        print(f"== 对已有服务运行验收：{external}")
    else:
        print("== 启动临时后端（独立 SQLite）")
        client, proc, log, db_path = start_server()

    try:
        run_scenario(client)
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
            if log is not None:
                log.close()
        if db_path is not None:
            try:
                import shutil
                shutil.rmtree(db_path.parent, ignore_errors=True)
            except OSError:
                pass

    passed = sum(1 for _, ok, _ in CHECKS if ok)
    total = len(CHECKS)
    print(f"\n== 验收结果：{passed}/{total} 通过")
    if passed != total:
        print("失败项：")
        for name, ok, detail in CHECKS:
            if not ok:
                print(f"  - {name}: {detail}")
        if log is not None:
            print(f"服务日志见 /tmp/s11-accept-server.log")
        return 1
    print("全部场景断言通过 ✅")
    return 0


def run_scenario(c: Client) -> None:
    pi = "/api/pour-inspection"

    print("\n-- 步骤 1：49 / 50 方阈值核对 --")
    s, rule49 = c.get(f"{pi}/rule", query={"volume": "49"})
    check("49 方规则返回 1 组", s == 200 and rule49.get("required_groups") == 1, str(rule49))
    s, rule50 = c.get(f"{pi}/rule", query={"volume": "50"})
    check("50 方规则返回 2 组", s == 200 and rule50.get("required_groups") == 2, str(rule50))

    s, p49 = c.post(f"{pi}/pours", {"pour_no": "P49", "location": "49方阈值核对部位",
                                     "volume": 49, "mix_ratio": "M9", "owner": "浇筑员-周工"})
    check("登记 P49（49 方，低于 50 阈值）成功", s == 200 and p49.get("ok"), str(p49)[:300])
    p49_id = p49["pour"]["id"]
    check("P49 凭据要求 1 组", p49["credential"]["required_groups"] == 1, str(p49["credential"]["counts"]))

    s, p50 = c.post(f"{pi}/pours", {"pour_no": "P50", "location": "50方阈值核对部位",
                                     "volume": "50方", "mix_ratio": "M9", "owner": "浇筑员-周工"})
    check("登记 P50(50 方，文本带方字) 成功", s == 200 and p50.get("ok"), str(p50)[:300])
    p50_id = p50["pour"]["id"]
    check("P50 凭据要求 2 组（含 50 边界）", p50["credential"]["required_groups"] == 2, str(p50["credential"]["counts"]))

    s, d50 = c.post(f"{pi}/pours/{p50_id}/deliver", {"actor": "施工员-张工"})
    check("P50 零合格时交付被拦截", s == 200 and d50.get("ok") is False and "缺 2 组" in d50.get("message", ""),
          str(d50)[:300])

    # P49 一组完整合格 -> 可交付（验证少于 50 方一组路径）
    s, b49 = c.post(f"{pi}/blocks", {"pour_no": "P49", "block_no": "K-P49-M9-01",
                                     "sender": "送检员-赵一", "source": "首组"})
    check("P49 首组登记成功", s == 200 and b49.get("ok"), str(b49)[:300])
    b49_id = b49["block"]["id"]
    s, _ = c.post(f"{pi}/blocks/{b49_id}/receive", {"actor": "试验室-钱接收"})
    check("P49 首组试验室接收", s == 200, _)
    s, iss49 = c.post(f"{pi}/blocks/{b49_id}/issue",
                      {"result": "合格", "report_no": "RPT-P49-M9-01", "actor": "试验室-钱签发"})
    check("P49 首组合格签发", s == 200 and iss49["block"]["status"] == "合格已签发", str(iss49)[:300])
    s, d49 = c.post(f"{pi}/pours/{p49_id}/deliver", {"actor": "施工员-张工"})
    check("P49 一组合格即交付成功", s == 200 and d49.get("ok") is True, str(d49)[:300])
    s, conc = c.get("/api/concrete", query={"登记编号": "P49"})
    p49_conc = next((r for r in conc.get("items", []) if r.get("登记编号") == "P49"), None)
    check("P49 同步到砼浇筑记录且状态已确认", p49_conc is not None and p49_conc.get("status") == "已确认",
          str(p49_conc)[:300])

    print("\n-- 步骤 2-3：P32 原报 48/M1，M1 首组先接收 --")
    s, p32 = c.post(f"{pi}/pours", {"pour_no": "P32", "location": "2#楼承台 P32 部位",
                                     "volume": 48, "mix_ratio": "M1", "owner": "浇筑员-周工"})
    check("P32 原报 48 方/M1 登记成功", s == 200 and p32.get("ok"), str(p32)[:300])
    pid = p32["pour"]["id"]
    check("P32 原报(48)要求 1 组", p32["credential"]["required_groups"] == 1, str(p32["credential"]))

    s, b1 = c.post(f"{pi}/blocks", {"pour_no": "P32", "block_no": "K-P32-M1-01",
                                    "mix_ratio": "M1", "sender": "送检员-赵一", "source": "首组"})
    check("P32/M1 首组实物送检登记", s == 200 and b1.get("ok"), str(b1)[:300])
    b1_id = b1["block"]["id"]
    s, r1 = c.post(f"{pi}/blocks/{b1_id}/receive", {"actor": "试验室-钱接收"})
    check("M1 首组已由试验室接收（在办）", s == 200 and r1["block"]["status"] == "已受理", str(r1)[:300])
    s, cred = c.get(f"{pi}/pours/{pid}/credential")
    cc = cred["credential"]["counts"]
    check("更正前凭据：M1 在办 1 组占位、还能派 0、缺合格 1",
          cc["in_progress"] == 1 and cc["remaining_slots"] == 0 and cc["missing_qualified"] == 1, str(cc))

    s, dup = c.post(f"{pi}/blocks", {"pour_no": "P32", "block_no": "K-P32-M1-01",
                                     "sender": "有人重复登记"})
    check("同一试块编号重复登记被拒（一支编号不抵两组）",
          s == 400 and "已登记" in dup.get("detail", ""), f"status={s} body={dup}")

    print("\n-- 步骤 4：更正 P32 为 52 方/M2 --")
    s, corr = c.post(f"{pi}/pours/{pid}/correct",
                     {"volume": 52, "mix_ratio": "M2", "reason": "实测浇筑方量更正并调整配合比",
                      "actor": "浇筑员-周工"})
    check("P32 更正为 52/M2 成功", s == 200 and corr.get("ok"), str(corr)[:300])
    cred2 = corr["credential"]
    check("更正后按 52 方/M2 要求 2 组", cred2["required_groups"] == 2 and cred2["mix_ratio"] == "M2"
          and cred2["volume"] == 52.0, str(cred2["rule"]))
    cc2 = cred2["counts"]
    check("更正后当前 M2 名额全部重置：在办0/合格0/还能派2/缺2",
          cc2["in_progress"] == 0 and cc2["qualified"] == 0 and cc2["remaining_slots"] == 2
          and cc2["missing_qualified"] == 2, str(cc2))
    check("M1 旧组被列为不可抵扣的历史组",
          len(cred2["superseded_groups"]) == 1
          and cred2["superseded_groups"][0]["block_no"] == "K-P32-M1-01"
          and cred2["superseded_groups"][0]["status"] == "已受理", str(cred2["superseded_groups"]))
    revisions = corr["pour"]["revisions"]
    check("更正历史保留原报 48/M1", len(revisions) == 2 and revisions[0]["volume"] == 48.0
          and revisions[0]["mix_ratio"] == "M1" and revisions[1]["volume"] == 52.0
          and revisions[1]["mix_ratio"] == "M2", str(revisions))

    print("\n-- 步骤 5：M1 出原结论（不抵扣）；现场 M2 首组已受理未签发 --")
    s, i1 = c.post(f"{pi}/blocks/{b1_id}/issue",
                   {"result": "合格", "report_no": "RPT-P32-M1-01", "actor": "试验室-钱签发",
                    "conclusion": "原 48 方/M1 批次抗压结论合格"})
    check("M1 组仍正常出原合格结论", s == 200 and i1["block"]["status"] == "合格已签发"
          and i1.get("duplicated") is False, str(i1)[:300])
    s, cred = c.get(f"{pi}/pours/{pid}/credential")
    check("M1 合格不计入更正后 M2 合格数", cred["credential"]["counts"]["qualified"] == 0
          and cred["credential"]["deliverable"] is False, str(cred["credential"]["counts"]))
    check("交付拦截/提示包含旧配合比 M1 不可抵扣",
          any("M1" in b and "不能抵扣" in b for b in
              cred["credential"]["blockers"] + cred["credential"].get("notices", [])),
          str(cred["credential"]["blockers"] + cred["credential"].get("notices", [])))
    s, reps = c.get("/api/test_report", query={"报告编号": "RPT-P32-M1-01"})
    m1_report = next((r for r in reps.get("items", []) if r.get("报告编号") == "RPT-P32-M1-01"), None)
    check("M1 签发同步为检测报告（合格、关联试块编号）",
          m1_report is not None and m1_report.get("检测结果") == "合格"
          and m1_report.get("试块编号") == "K-P32-M1-01", str(m1_report)[:300])

    s, b2 = c.post(f"{pi}/blocks", {"pour_no": "P32", "block_no": "K-P32-M2-01",
                                     "sender": "送检员-孙二", "source": "现场首组"})
    check("现场 P32/M2 首组登记", s == 200 and b2.get("ok"), str(b2)[:300])
    b2_id = b2["block"]["id"]
    s, r2 = c.post(f"{pi}/blocks/{b2_id}/receive", {"actor": "试验室-钱接收"})
    check("M2 首组实物已受理、签发未完成", s == 200 and r2["block"]["status"] == "已受理", str(r2)[:300])

    s, assess = c.post(f"{pi}/quota/assess", {"pour_no": "P32"})
    ac = assess["credential"]["counts"]
    check("名额判断：已受理 M2 先占 1 组、施工员还能再派 1 组、实际缺 2 合格",
          ac["in_progress"] == 1 and ac["occupied_slots"] == 1 and ac["remaining_slots"] == 1
          and ac["missing_qualified"] == 2, str(ac))
    check("判断文案明确“先占 1 个名额/还能再派 1 组”",
          "先占 1 个名额" in assess["assessment"] and "还能再派 1 组" in assess["assessment"],
          assess.get("assessment", ""))

    print("\n-- 步骤 6：第一组 M2 未出结果，两位送检人并发补送 --")
    barrier = threading.Barrier(2)

    def supplement(name: str, block_no: str) -> dict:
        barrier.wait()
        status, data = c.post(f"{pi}/pours/{pid}/supplements",
                              {"block_no": block_no, "sender": name})
        data["_http_status"] = status
        return data

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(supplement, "送检员-李甲", "K-P32-M2-02")
        fut_b = pool.submit(supplement, "送检员-王乙", "K-P32-M2-03")
        res_a, res_b = fut_a.result(timeout=60), fut_b.result(timeout=60)
    results = [res_a, res_b]
    successes = [r for r in results if r.get("ok")]
    waiting = [r for r in results if not r.get("ok")]
    check("并发补送恰好 1 人拿到名额", len(successes) == 1,
          json.dumps(results, ensure_ascii=False)[:800])
    # 并发下哪一位线程先拿到名额是调度决定的，脚本按实际胜者/排队者跟踪，不写死姓名。
    win_block = successes[0]["block"] if successes else None
    wait_req = waiting[0]["request"] if waiting else None
    check("拿到名额的补送组为独立新试块编号且处于已登记占位",
          win_block is not None and win_block["source"] == "补送"
          and win_block["status"] == "已登记"
          and win_block["block_no"] in ("K-P32-M2-02", "K-P32-M2-03"), str(win_block))
    check("另 1 人补送被规则拦截并生成等待申请（含拟用编号与送检人）",
          wait_req is not None and wait_req["status"] == "等待名额"
          and wait_req["sender"] in ("送检员-李甲", "送检员-王乙")
          and wait_req["proposed_block_no"] in ("K-P32-M2-02", "K-P32-M2-03")
          and wait_req["proposed_block_no"] != win_block["block_no"],
          json.dumps(waiting, ensure_ascii=False)[:500])
    win_id = win_block["id"]
    win_no = win_block["block_no"]
    win_report = f"RPT-{win_no}"
    wait_req_id = wait_req["id"] if wait_req else None
    loser_no = wait_req["proposed_block_no"] if wait_req else None
    loser_sender = wait_req["sender"] if wait_req else None

    s, cred = c.get(f"{pi}/pours/{pid}/credential")
    cc = cred["credential"]["counts"]
    check("并发后名额占满：在办 2（M2-01+M2-02）、还能派 0、待领申请 1",
          cc["in_progress"] == 2 and cc["remaining_slots"] == 0 and cc["waiting_requests"] == 1, str(cc))

    s, claim_full = c.post(f"{pi}/quota/claim",
                           {"pour_no": "P32", "block_no": "K-P32-M2-99", "actor": "试验员-冯领取"})
    check("检测报告入口领名额同样按规则拦截（名额满）",
          s == 200 and claim_full.get("ok") is False and "名额" in claim_full.get("message", ""),
          str(claim_full)[:300])

    s, early = c.post(f"{pi}/pours/{pid}/deliver", {"actor": "施工员-张工"})
    check("仅有在办件时交付被拦截（未提前放行）",
          early.get("ok") is False and "还缺 2 组" in early.get("message", ""), str(early)[:300])

    print("\n-- 步骤 7：原 M2 样品不合格，释放名额，王乙续领 --")
    s, fail2 = c.post(f"{pi}/blocks/{b2_id}/issue",
                      {"result": "不合格", "report_no": "RPT-P32-M2-01", "actor": "试验室-钱签发",
                       "conclusion": "抗压强度不达标"})
    check("原 M2 首组签发不合格", s == 200 and fail2["block"]["status"] == "不合格已签发", str(fail2)[:300])
    s, cred = c.get(f"{pi}/pours/{pid}/credential")
    cc = cred["credential"]["counts"]
    check("不合格释放名额：失败1/在办1(M2-02)/占用1/还能派1/仍缺2合格",
          cc["failed"] == 1 and cc["in_progress"] == 1 and cc["occupied_slots"] == 1
          and cc["remaining_slots"] == 1 and cc["missing_qualified"] == 2, str(cc))
    s, reps = c.get("/api/test_report", query={"报告编号": "RPT-P32-M2-01"})
    m2_fail = next((r for r in reps.get("items", []) if r.get("报告编号") == "RPT-P32-M2-01"), None)
    check("不合格结论同步检测报告并标记异常",
          m2_fail is not None and m2_fail.get("检测结果") == "不合格" and m2_fail.get("abnormal") is True,
          str(m2_fail)[:300])
    s, conc = c.get("/api/concrete", query={"登记编号": "P32"})
    p32_conc = next((r for r in conc.get("items", []) if r.get("登记编号") == "P32"), None)
    check("砼浇筑交付待办同步为未交付且注明缺 2 组合格",
          p32_conc is not None and p32_conc.get("status") == "待确认"
          and "缺2组合格" in str(p32_conc.get("送检核销状态", "")), str(p32_conc)[:400])
    s, blocked = c.post(f"{pi}/pours/{pid}/deliver", {"actor": "施工员-张工"})
    check("不合格后零合格仍不能交付", blocked.get("ok") is False, str(blocked)[:300])

    # 续领时不覆盖送检人：排队申请属于另一位送检人，由其续领释放出的名额。
    s, claimed = c.post(f"{pi}/requests/{wait_req_id}/claim", {})
    check("排队的另一位送检人对等待申请办理续领成功", s == 200 and claimed.get("ok") is True
          and claimed["block"]["block_no"] == loser_no
          and claimed["block"]["sender"] == loser_sender
          and claimed["block"]["source"] == "续领", str(claimed)[:400])
    cont_b_id = claimed["block"]["id"] if claimed.get("block") else None
    cont_b_no = claimed["block"]["block_no"] if claimed.get("block") else None
    cont_b_report = f"RPT-{cont_b_no}"
    s, overview = c.get(f"{pi}/overview")
    req_now = next((r for r in overview["requests"] if r["id"] == wait_req_id), None)
    check("等待申请状态转为已续领并关联新组", req_now is not None and req_now["status"] == "已续领"
          and req_now.get("block_id") == cont_b_id, str(req_now))
    s, cred = c.get(f"{pi}/pours/{pid}/credential")
    cc = cred["credential"]["counts"]
    check("续领后两个在办组（并发胜者 + 续领组）占满 2 名额、还能派 0",
          cc["in_progress"] == 2 and cc["remaining_slots"] == 0 and cc["waiting_requests"] == 0, str(cc))
    s, reclaimed = c.post(f"{pi}/requests/{wait_req_id}/claim", {})
    check("同一申请重复续领被拒", reclaimed.get("ok") is False, str(reclaimed)[:200])

    print("\n-- 步骤 8：先出一组 M2 合格仍拦截；两组独立 M2 合格后交付 --")
    # 第一份合格：并发抢名额成功的那组（可能是 M2-02 或 M2-03）。
    s, _ = c.post(f"{pi}/blocks/{win_id}/receive", {"actor": "试验室-钱接收"})
    s, p3 = c.post(f"{pi}/blocks/{win_id}/issue",
                   {"result": "合格", "report_no": win_report, "actor": "试验室-钱签发"})
    check(f"并发补送胜者 {win_no} 合格签发", s == 200 and p3["block"]["status"] == "合格已签发", str(p3)[:300])
    s, cred = c.get(f"{pi}/pours/{pid}/credential")
    check("仅 1 组 M2 合格时缺 1、不可交付",
          cred["credential"]["counts"]["qualified"] == 1
          and cred["credential"]["counts"]["missing_qualified"] == 1
          and cred["credential"]["deliverable"] is False, str(cred["credential"]["counts"]))
    s, one_pass = c.post(f"{pi}/pours/{pid}/deliver", {"actor": "施工员-张工"})
    check("只有一组合格时交付被拦截（未提前放行）",
          one_pass.get("ok") is False and "还缺 1 组" in one_pass.get("message", ""), str(one_pass)[:300])

    # 第二份合格：不合格释放名额后由另一位送检人续领的独立组。
    s, _ = c.post(f"{pi}/blocks/{cont_b_id}/receive", {"actor": "试验室-钱接收"})
    s, p4 = c.post(f"{pi}/blocks/{cont_b_id}/issue",
                   {"result": "合格", "report_no": cont_b_report, "actor": "试验室-钱签发"})
    check(f"续领组 {cont_b_no} 合格签发（第二份独立结果）",
          s == 200 and p4["block"]["status"] == "合格已签发", str(p4)[:300])
    s, cred = c.get(f"{pi}/pours/{pid}/credential")
    final_cred = cred["credential"]
    qualified_groups = [g for g in final_cred["groups"] if g["status"] == "合格已签发"]
    qualified_nos = sorted(g["block_no"] for g in qualified_groups)
    expected_nos = sorted([win_no, cont_b_no])
    check("P32 当前 M2 恰有两份不同试块编号合格结果（补送胜者 + 续领组）",
          final_cred["counts"]["qualified"] == 2 and qualified_nos == expected_nos
          and len(set(qualified_nos)) == 2 and set(qualified_nos) != {"K-P32-M2-01"},
          f"qualified={qualified_nos} expected={expected_nos} counts={final_cred['counts']}")
    check("凭据判定可交付且无拦截项", final_cred["deliverable"] is True and final_cred["blockers"] == [],
          str(final_cred["blockers"]))

    s, delivered = c.post(f"{pi}/pours/{pid}/deliver", {"actor": "施工员-张交接"})
    check("凭欠件凭据办理 P32 交付成功", s == 200 and delivered.get("ok") is True
          and delivered.get("already") is False, str(delivered)[:400])
    check("交付快照锁定两组独立 M2 报告（编号与报告一一对应）",
          sorted(delivered["delivery"]["block_nos"]) == expected_nos
          and sorted(delivered["delivery"]["report_nos"]) == sorted([win_report, cont_b_report]),
          str(delivered.get("delivery")))
    s, conc = c.get("/api/concrete", query={"登记编号": "P32"})
    p32_conc = next((r for r in conc.get("items", []) if r.get("登记编号") == "P32"), None)
    check("砼浇筑记录同步为已确认/已交付待办清零",
          p32_conc is not None and p32_conc.get("status") == "已确认"
          and p32_conc.get("送检核销状态") == "已交付", str(p32_conc)[:400])
    cid = p32_conc["id"]
    s, act1 = c.post(f"/api/concrete/{cid}/actions", {"action": "办理交付"})
    check("通用砼浇筑入口“办理交付”走同一闸门且幂等成功", s == 200 and act1.get("ok") is True, str(act1)[:300])
    s, act2 = c.post(f"/api/concrete/{cid}/actions", {"action": "确认浇筑"})
    check("通用“确认浇筑”对关联单同样受凭据约束且成功", s == 200 and act2.get("ok") is True, str(act2)[:300])

    print("\n-- 步骤 9：重复提交首组报告，核对不提前放行/不多算 --")
    s, re_fail = c.post(f"{pi}/blocks/{b2_id}/issue",
                         {"result": "不合格", "report_no": "RPT-P32-M2-01", "actor": "试验室-钱签发"})
    check("重复提交原 M2 首组(不合格)结论幂等", s == 200 and re_fail.get("duplicated") is True, str(re_fail)[:300])
    s, re_m1 = c.post(f"{pi}/blocks/{b1_id}/issue",
                       {"result": "合格", "report_no": "RPT-P32-M1-01", "actor": "试验室-钱签发"})
    check("重复提交 M1 首组报告幂等且仍不抵扣 M2", s == 200 and re_m1.get("duplicated") is True, str(re_m1)[:300])
    s, re_pass = c.post(f"{pi}/blocks/{win_id}/issue",
                        {"result": "合格", "report_no": win_report, "actor": "试验室-钱签发"})
    check(f"重复提交终验组 {win_no} 合格报告幂等", s == 200 and re_pass.get("duplicated") is True, str(re_pass)[:300])

    s, dup_report = c.post("/api/test_report", {"values": {
        "报告编号": win_report, "检测项目": f"混凝土抗压试块检测（P32/M2）",
        "检测结果": "合格", "检测日期": "2026-12-01", "登记编号": "P32",
        "负责人": "钱签发", "附注": "验收脚本重复提交首组报告核对"}})
    check("通过检测报告通用接口重复提交同编号报告仍被接收登记",
          s == 200 and dup_report.get("ok") is True, str(dup_report)[:300])
    s, reps = c.get("/api/test_report", query={"报告编号": win_report})
    dup_count = len([r for r in reps.get("items", []) if r.get("报告编号") == win_report])
    check("同编号检测报告在报告列表中确有重复行（报告层不去重）", dup_count >= 2, f"count={dup_count}")

    s, cred = c.get(f"{pi}/pours/{pid}/credential")
    check("重复提交后 P32 合格数仍为 2（未多算）、交付仍成立",
          cred["credential"]["counts"]["qualified"] == 2
          and cred["credential"]["deliverable"] is True
          and cred["credential"]["delivery"] is not None, str(cred["credential"]["counts"]))
    s, again = c.post(f"{pi}/pours/{pid}/deliver", {"actor": "施工员-张交接"})
    check("交付重复办理返回已交付且快照仍为两组",
          again.get("ok") is True and again.get("already") is True
          and len(again["delivery"]["block_nos"]) == 2, str(again)[:400])
    s, ov = c.get(f"{pi}/overview")
    stats = ov["stats"]
    check("全局统计：合格试块 4 组（P49×1 + P32-M1×1 + P32-M2 终验×2），不合格 1 组，待领 0",
          stats["qualified_total"] == 4 and stats["failed_total"] == 1 and stats["waiting_total"] == 0
          and stats["delivered"] == 2, str(stats))


if __name__ == "__main__":
    raise SystemExit(main())
