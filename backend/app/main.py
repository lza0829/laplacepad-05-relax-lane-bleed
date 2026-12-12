# -*- coding: utf-8 -*-
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .catalog import CASES, DRILLS
from .workspace import PadWorkspace

ROOT = Path(
    os.environ.get("稳网目录")
    or os.environ.get("LAPLACEPAD_ROOT")
    or str(Path(__file__).resolve().parents[2])
)
SOLVE_MS_LIMIT = float(os.environ.get("求解耗时上限毫秒") or 20000)
ASAN_MS_LIMIT = float(os.environ.get("净安耗时上限毫秒") or 45000)

app = FastAPI(title="稳网")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ws = PadWorkspace(ROOT, solve_ms_limit=SOLVE_MS_LIMIT, asan_ms_limit=ASAN_MS_LIMIT)

_CASE_BY_ID = {c["编号"]: c for c in CASES}


class CaseBody(BaseModel):
    编号: str = Field(min_length=1)


class DrillBody(BaseModel):
    编号: str = Field(min_length=1)


def _expect_mode(case_id: str) -> str | None:
    c = _CASE_BY_ID.get(case_id)
    return c["松弛"] if c else None


def _shifts() -> dict[str, int]:
    return {
        "求解次数": ws.stats.solve_count,
        "净安次数": ws.stats.asan_count,
        "习阵次数": ws.stats.drill_count,
    }


@app.on_event("startup")
def _startup() -> None:
    ws.ensure_builds()


@app.get("/api/health")
def health():
    return {"状态": "正常", "服务": "稳网"}


@app.get("/api/status")
def status():
    tools = ws.tool_status()
    return {
        **_shifts(),
        "进程异常": ws.stats.process_faults,
        "工况数": len(CASES),
        "编译器就绪": tools["编译器"],
        "构建器就绪": tools["构建器"],
        "普通二进制就绪": tools["普通二进制"],
        "净化二进制就绪": tools["净化二进制"],
        "说明": "稳网实验台运行中。顶栏切面，左卷宗选工况，右格床看场，底条看裁决与摘录。",
    }


@app.get("/api/catalog")
def catalog():
    return {"工况": CASES, "习阵": DRILLS}


@app.get("/api/round")
def round_state(编号: str):
    """按所选工况读回这一轮；不会拿别的工况的最近结果充数。"""
    if 编号 not in _CASE_BY_ID:
        raise HTTPException(400, "未知工况")
    return {"本轮": ws.round_payload(编号, _expect_mode(编号)), "班次": _shifts()}


@app.post("/api/solve")
def solve(body: CaseBody):
    if body.编号 not in _CASE_BY_ID:
        raise HTTPException(400, "未知工况")
    ws.solve(body.编号, SOLVE_MS_LIMIT, store=True, view=True)
    payload = ws.round_payload(body.编号, _expect_mode(body.编号))
    return {"本轮": payload, "结果": payload["最近求解"], "门闩": payload["门闩"], "班次": _shifts()}


@app.post("/api/asan")
def asan(body: CaseBody):
    if body.编号 not in _CASE_BY_ID:
        raise HTTPException(400, "未知工况")
    ws.asan_run(body.编号, ASAN_MS_LIMIT, store=True, view=True)
    payload = ws.round_payload(body.编号, _expect_mode(body.编号))
    return {"本轮": payload, "结果": payload["最近净安"], "门闩": payload["门闩"], "班次": _shifts()}


@app.post("/api/drill")
def drill(body: DrillBody):
    d = next((x for x in DRILLS if x["编号"] == body.编号), None)
    if not d:
        raise HTTPException(400, "未知习阵")
    case_id = d["工况"]
    # 习阵走旁路：只计数、只出核对，绝不并入主路径的轮，也不改当前场。
    solve_r = ws.solve(case_id, SOLVE_MS_LIMIT, store=False, view=False)
    asan_r = None
    if d.get("要净安"):
        asan_r = ws.asan_run(case_id, ASAN_MS_LIMIT, store=False, view=False)
    ws.stats.drill_count += 1

    checks: list[dict[str, Any]] = []
    overall = True

    def add(name: str, ok: bool) -> None:
        nonlocal overall
        checks.append({"项": name, "通过": bool(ok)})
        if not ok:
            overall = False

    expect_mode = _expect_mode(case_id)
    got_mode = str(solve_r.get("松弛方式") or "")
    add("方式一致", bool(expect_mode) and got_mode == expect_mode)
    add("本轮工况", (solve_r.get("工况编号") or case_id) == case_id)

    if d.get("期望余量红"):
        add("余量应红", not bool(solve_r.get("余量通过")))
    if d.get("期望净安净") is True:
        add("净安应净", bool((asan_r or {}).get("安检净")))
    if d.get("期望净安净") is False:
        add("净安应红", not bool((asan_r or {}).get("安检净")))

    if d.get("要净安"):
        add(
            "习阵总取向",
            bool(solve_r.get("总通过")) and bool((asan_r or {}).get("安检净"))
            if d.get("期望净安净") is not False
            else not bool((asan_r or {}).get("安检净")),
        )
    else:
        add("习阵总取向", bool(solve_r.get("总通过")) == bool(d.get("期望总通过")))
        if d.get("期望总通过"):
            # 对照合取：余量与两路范数对照须同一轮一起绿，少一项不算。
            add("余量", bool(solve_r.get("余量通过")))
            add("最大对照", bool(solve_r.get("最大对照通过")))
            add("二范对照", bool(solve_r.get("二范对照通过")))

    return {
        "习阵": d,
        "工况编号": case_id,
        "松弛方式": got_mode,
        "场记号": f"{case_id}·旁路",
        "习阵通过": overall,
        "核对": checks,
        "结果": solve_r,
        "净安": asan_r,
        "门闩": ws.gates_from(solve_r, asan_r),
        "班次": _shifts(),
    }


@app.get("/api/last")
def last():
    cid = ws.view_case
    if not cid:
        return {"本轮": ws.round_payload("", None), "最近求解": None, "最近净安": None}
    payload = ws.round_payload(cid, _expect_mode(cid))
    return {
        "本轮": payload,
        "最近求解": payload["最近求解"],
        "最近净安": payload["最近净安"],
        "门闩": payload["门闩"],
    }


@app.get("/api/export")
def export(编号: str | None = None):
    cid = 编号 or ws.view_case or ""
    if cid and cid not in _CASE_BY_ID:
        raise HTTPException(400, "未知工况")
    return {
        "工况编号": cid,
        "文本": ws.export_text(cid, _expect_mode(cid) if cid else None),
    }
