# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Stats:
    solve_count: int = 0
    asan_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_solve_ms: float = 0.0
    last_asan_ms: float = 0.0


@dataclass
class LaneRound:
    """一轮：某个工况（即某种松弛方式）的一次松弛 + 该轮内的净安。

    求解与净安必须落在同一轮里才算收口；换工况重跑会另起一轮，
    旧轮不会挂到新方式上。"""
    case_id: str
    seq: int
    relax_zh: str = ""
    title_zh: str = ""
    solve: dict[str, Any] | None = None
    asan: dict[str, Any] | None = None


@dataclass
class PadWorkspace:
    root: Path
    solve_ms_limit: float = 20000.0
    asan_ms_limit: float = 45000.0
    stats: Stats = field(default_factory=Stats)
    _rounds: dict[str, LaneRound] = field(default_factory=dict)
    _view_case: str | None = None
    _next_seq: int = 0
    _lock: threading.RLock = field(default_factory=threading.RLock)
    _last_solve: dict[str, Any] | None = None
    _last_asan: dict[str, Any] | None = None
    _bin_normal: Path | None = None
    _bin_asan: Path | None = None

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.data = self.root / "data-run"
        self.data.mkdir(parents=True, exist_ok=True)
        self.cpp = self.root / "cpp"
        self.build_n = self.cpp / "build-normal"
        self.build_a = self.cpp / "build-asan"

    # ---- 构建 -------------------------------------------------------------

    def _src_mtime(self) -> float:
        latest = 0.0
        roots = [
            self.cpp / "CMakeLists.txt",
            self.cpp / "apps",
            self.cpp / "include",
            self.cpp / "src",
        ]
        for root in roots:
            if root.is_file():
                try:
                    latest = max(latest, root.stat().st_mtime)
                except OSError:
                    pass
                continue
            if not root.is_dir():
                continue
            for p in root.rglob("*"):
                if not p.is_file():
                    continue
                if p.suffix.lower() not in {".cpp", ".hpp", ".h", ".txt", ".cmake"}:
                    continue
                try:
                    latest = max(latest, p.stat().st_mtime)
                except OSError:
                    pass
        return latest

    def ensure_builds(self, need_asan: bool | None = None) -> dict[str, bool]:
        """need_asan=None 两者都确保；False 只要普通；True 只要净化。"""
        ok_n = True
        ok_a = True
        if need_asan is not True:
            ok_n = self._cmake_build(self.build_n, asan=False)
            self._bin_normal = self.build_n / "laplacepad_run"
        if need_asan is not False:
            ok_a = self._cmake_build(self.build_a, asan=True)
            self._bin_asan = self.build_a / "laplacepad_run"
        return {"普通编译": ok_n, "净化编译": ok_a}

    def _cmake_build(self, build_dir: Path, asan: bool) -> bool:
        build_dir.mkdir(parents=True, exist_ok=True)
        bin_path = build_dir / "laplacepad_run"
        # 源未变且二进制在：跳过 cmake，避免每次点按钮卡十几秒
        if bin_path.exists():
            try:
                if bin_path.stat().st_mtime >= self._src_mtime():
                    return True
            except OSError:
                pass
        cmake = [
            "cmake",
            "-S",
            str(self.cpp),
            "-B",
            str(build_dir),
            f"-DLAPLACEPAD_ASAN={'ON' if asan else 'OFF'}",
        ]
        r1 = subprocess.run(cmake, capture_output=True, text=True)
        if r1.returncode != 0:
            return False
        r2 = subprocess.run(
            ["cmake", "--build", str(build_dir), "-j"],
            capture_output=True,
            text=True,
        )
        return r2.returncode == 0 and bin_path.exists()

    def tool_status(self) -> dict[str, bool]:
        gpp = subprocess.run(["g++", "--version"], capture_output=True, text=True)
        cmake = subprocess.run(["cmake", "--version"], capture_output=True, text=True)
        self._bin_normal = self.build_n / "laplacepad_run"
        self._bin_asan = self.build_a / "laplacepad_run"
        if not (self._bin_normal.exists() and self._bin_asan.exists()):
            self.ensure_builds()
        return {
            "编译器": gpp.returncode == 0,
            "构建器": cmake.returncode == 0,
            "普通二进制": bool(self._bin_normal and self._bin_normal.exists()),
            "净化二进制": bool(self._bin_asan and self._bin_asan.exists()),
        }

    # ---- 解析 -------------------------------------------------------------

    def _parse_kv(self, text: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for line in text.splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
        yes = lambda s: s == "是"
        samples: list[float] = []
        raw = out.get("场抽样", "")
        if raw:
            samples = [float(x) for x in raw.split(",") if x != ""]
        return {
            "工况编号": out.get("工况编号", ""),
            "工况标题": out.get("工况标题", ""),
            "总通过": yes(out.get("总通过", "否")),
            "松弛方式": out.get("松弛方式", ""),
            "横格": int(float(out.get("横格") or 0)),
            "纵格": int(float(out.get("纵格") or 0)),
            "横步": float(out.get("横步") or 0),
            "纵步": float(out.get("纵步") or 0),
            "迭代轮次": int(float(out.get("迭代轮次") or 0)),
            "余量": float(out.get("余量") or 0),
            "余量通过": yes(out.get("余量通过", "否")),
            "最大对照误差": float(out.get("最大对照误差") or 0),
            "最大对照通过": yes(out.get("最大对照通过", "否")),
            "二范对照误差": float(out.get("二范对照误差") or 0),
            "二范对照通过": yes(out.get("二范对照通过", "否")),
            "耗时毫秒": float(out.get("耗时毫秒") or 0),
            "耗时通过": yes(out.get("耗时通过", "否")),
            "净化编译": yes(out.get("净化编译", "否")),
            "越界写": yes(out.get("越界写", "否")),
            "格点数": int(float(out.get("格点数") or 0)),
            "摘要": out.get("摘要", ""),
            "场抽样": samples,
            "场抽样宽": int(float(out.get("场抽样宽") or 0)),
            "场抽样高": int(float(out.get("场抽样高") or 0)),
            "原始退出码": None,
        }

    def _run_bin(self, asan: bool, case_id: str, time_limit_ms: float) -> dict[str, Any]:
        self.ensure_builds(need_asan=asan)
        bin_path = self._bin_asan if asan else self._bin_normal
        assert bin_path is not None
        env = os.environ.copy()
        if asan:
            env["ASAN_OPTIONS"] = "halt_on_error=1:abort_on_error=1:detect_leaks=0"
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                [
                    str(bin_path),
                    "--case",
                    case_id,
                    "--format",
                    "kv",
                    "--time-limit-ms",
                    str(time_limit_ms),
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=max(5.0, time_limit_ms / 1000.0 + 8.0),
            )
        except subprocess.TimeoutExpired:
            self.stats.process_faults += 1
            return {
                "工况编号": case_id,
                "总通过": False,
                "摘要": "求解超时",
                "耗时毫秒": (time.perf_counter() - t0) * 1000,
                "余量通过": False,
                "最大对照通过": False,
                "二范对照通过": False,
                "耗时通过": False,
                "安检净": False,
                "进程异常": True,
                "场抽样": [],
                "场抽样宽": 0,
                "场抽样高": 0,
            }
        except OSError:
            self.stats.process_faults += 1
            return {
                "工况编号": case_id,
                "总通过": False,
                "摘要": "进程未能启动",
                "耗时毫秒": (time.perf_counter() - t0) * 1000,
                "余量通过": False,
                "最大对照通过": False,
                "二范对照通过": False,
                "耗时通过": False,
                "安检净": False,
                "进程异常": True,
                "场抽样": [],
                "场抽样宽": 0,
                "场抽样高": 0,
            }

        ms = (time.perf_counter() - t0) * 1000
        text = (proc.stdout or "") + "\n" + (proc.stderr or "")
        asan_hit = bool(re.search(r"ERROR: AddressSanitizer|AddressSanitizer:", text))
        # ASan abort often yields returncode 1 / 134 / negative; treat as hit when asan build
        if asan and asan_hit:
            pass
        elif asan and proc.returncode not in (0, 1) and "越界写=是" in (proc.stdout or ""):
            asan_hit = True

        parsed = self._parse_kv(proc.stdout or "")
        if not parsed.get("工况编号"):
            parsed["工况编号"] = case_id
        parsed["耗时毫秒"] = round(ms, 3)
        parsed["原始退出码"] = proc.returncode
        # 预期内的净安击中不算进程异常
        unexpected = proc.returncode < 0 and not asan_hit
        parsed["进程异常"] = unexpected
        if unexpected:
            self.stats.process_faults += 1

        if asan:
            clean = (not asan_hit) and ("AddressSanitizer" not in text)
            if "越界写=是" in (proc.stdout or "") and (asan_hit or proc.returncode != 0):
                clean = False
            # 无 stdout 时仍给出说明
            if not parsed.get("摘要"):
                parsed["摘要"] = "净安进程已返回"
            parsed["安检净"] = bool(clean)
            parsed["安检说明"] = "内存净检未报非法访问" if clean else "内存净检发现异常或进程非正常结束"
            if asan_hit or not clean:
                parsed["总通过"] = False
                if "净安红" not in (parsed.get("摘要") or ""):
                    parsed["摘要"] = (parsed.get("摘要") or "") + "；净安红"
        else:
            parsed["安检净"] = None
            parsed["安检说明"] = "本次为普通编译，未跑净化净安"

        return parsed

    # ---- 轮（按工况/方式隔开） -------------------------------------------

    def solve(
        self,
        case_id: str,
        time_limit_ms: float,
        *,
        store: bool = True,
        view: bool = True,
    ) -> dict[str, Any]:
        """跑一轮松弛。store=True 时该结果成为该工况的新一轮，并作废该工况旧净安。

        store=False 供习阵旁路使用：只计数，不碰本轮，也不改当前场。"""
        r = self._run_bin(False, case_id, time_limit_ms)
        with self._lock:
            self.stats.solve_count += 1
            self.stats.last_solve_ms = float(r.get("耗时毫秒") or 0)
            if not store:
                r["轮编号"] = None
                return r
            self._next_seq += 1
            lane = LaneRound(
                case_id=case_id,
                seq=self._next_seq,
                relax_zh=str(r.get("松弛方式") or ""),
                title_zh=str(r.get("工况标题") or ""),
                solve=r,
                asan=None,
            )
            # 同一工况重跑即另起一轮：旧净安不属于这一轮，必须丢掉。
            self._rounds[case_id] = lane
            r["轮编号"] = lane.seq
            self._last_solve = r
            if view:
                self._view_case = case_id
        return r

    def asan_run(
        self,
        case_id: str,
        time_limit_ms: float,
        *,
        store: bool = True,
        view: bool = True,
    ) -> dict[str, Any]:
        """跑净安。store=True 时并入该工况当前这一轮；没有松弛的轮不会自动算收口。"""
        r = self._run_bin(True, case_id, time_limit_ms)
        with self._lock:
            self.stats.asan_count += 1
            self.stats.last_asan_ms = float(r.get("耗时毫秒") or 0)
            if not store:
                r["轮编号"] = None
                return r
            lane = self._rounds.get(case_id)
            if lane is None:
                self._next_seq += 1
                lane = LaneRound(case_id=case_id, seq=self._next_seq)
                self._rounds[case_id] = lane
            lane.asan = r
            if not lane.relax_zh:
                lane.relax_zh = str(r.get("松弛方式") or "")
            if not lane.title_zh:
                lane.title_zh = str(r.get("工况标题") or "")
            r["轮编号"] = lane.seq
            self._last_asan = r
            if view:
                self._view_case = case_id
        return r

    def gates_from(
        self, solve: dict[str, Any] | None, asan: dict[str, Any] | None
    ) -> dict[str, Any]:
        """门闩只按传入的同一轮松弛/净安算，绝不去取别的工况的最近结果。"""
        s = solve or {}
        a = asan
        faults = self.stats.process_faults
        solve_ms = float(s.get("耗时毫秒") or 0)
        asan_ms = float((a or {}).get("耗时毫秒") or 0) if a else 0.0
        asan_clean = (a or {}).get("安检净")
        return {
            "进程异常": {
                "通过": faults == 0,
                "实际": faults,
                "上限": 0,
                "说明": "松弛/净安不得异常退出",
            },
            "余量": {
                "通过": bool(s.get("余量通过")),
                "实际": s.get("余量"),
                "说明": "余量须落在门内",
            },
            "最大对照": {
                "通过": bool(s.get("最大对照通过")),
                "实际": s.get("最大对照误差"),
                "说明": "与参考场最大误差须落在门内",
            },
            "二范对照": {
                "通过": bool(s.get("二范对照通过")),
                "实际": s.get("二范对照误差"),
                "说明": "与参考场二范误差须落在门内",
            },
            "求解耗时": {
                "通过": solve_ms <= self.solve_ms_limit if s else False,
                "实际毫秒": round(solve_ms, 2),
                "上限毫秒": self.solve_ms_limit,
                "说明": "单次松弛耗时",
            },
            "内存净安": {
                "通过": bool(asan_clean) if asan_clean is not None else False,
                "实际": "净" if asan_clean else ("未跑" if asan_clean is None else "红"),
                "说明": "净化编译下不得非法访问",
            },
            "净安耗时": {
                "通过": (asan_ms <= self.asan_ms_limit) if a else False,
                "实际毫秒": round(asan_ms, 2) if a else None,
                "上限毫秒": self.asan_ms_limit,
                "说明": "单次净安耗时",
            },
        }

    def _payload(
        self,
        case_id: str,
        lane: LaneRound | None,
        expected_mode: str | None,
    ) -> dict[str, Any]:
        solve = lane.solve if lane else None
        asan = lane.asan if lane else None
        mode = str((solve or {}).get("松弛方式") or (lane.relax_zh if lane else "") or "")
        title = str(
            (solve or {}).get("工况标题")
            or (asan or {}).get("工况标题")
            or (lane.title_zh if lane else "")
            or ""
        )
        expected = expected_mode or mode

        # 同轮核验：这一轮的方式/场是否就是当前所选方式。
        if solve is None:
            aligned: bool | None = None
            summary = "本轮尚未跑松弛，格床与余量屏留空"
        elif (solve.get("工况编号") or case_id) != case_id or (
            mode and expected and mode != expected
        ):
            aligned = False
            summary = "方式已经切了，场仍是上一路的"
        else:
            aligned = True
            summary = "各方式各自收口，彼此分得开"

        gates = self.gates_from(solve, asan)
        done = bool(solve and solve.get("总通过") and asan and asan.get("安检净"))
        seq = lane.seq if lane else 0
        return {
            "工况编号": case_id,
            "工况标题": title,
            "松弛方式": mode,
            "所选方式": expected,
            "方式一致": aligned,
            "轮编号": seq or None,
            "场记号": f"{case_id}#{seq}" if solve and seq else None,
            "有松弛": bool(solve),
            "有净安": bool(asan),
            "净安同轮": bool(solve and asan),
            "最近求解": solve,
            "最近净安": asan,
            "门闩": gates,
            "齐": done,
            "同轮": {"一致": aligned, "摘要": summary},
        }

    def round_payload(
        self, case_id: str, expected_mode: str | None = None
    ) -> dict[str, Any]:
        with self._lock:
            lane = self._rounds.get(case_id)
            return self._payload(case_id, lane, expected_mode)

    @property
    def view_case(self) -> str | None:
        with self._lock:
            return self._view_case

    # ---- 摘录 -------------------------------------------------------------

    def export_text(
        self, case_id: str | None = None, expected_mode: str | None = None
    ) -> str:
        with self._lock:
            cid = case_id or self._view_case or ""
            lane = self._rounds.get(cid) if cid else None
            payload = self._payload(cid, lane, expected_mode)
            s = payload["最近求解"] or {}
            a = payload["最近净安"]
            lines = [
                "稳网·网况摘录",
                f"工况编号={payload['工况编号'] or '未选'}",
                f"工况标题={payload['工况标题'] or '未选'}",
                f"轮编号={payload['轮编号'] if payload['轮编号'] else '未跑'}",
                f"场记号={payload['场记号'] or '未跑'}",
                f"松弛方式={payload['松弛方式'] or '未跑'}",
                f"所选方式={payload['所选方式'] or '未跑'}",
                f"方式一致="
                + ("未跑" if payload["方式一致"] is None else ("是" if payload["方式一致"] else "否")),
                f"同轮摘要={payload['同轮']['摘要']}",
                f"余量={s.get('余量') if s else '未跑'}",
                f"余量通过={'是' if s.get('余量通过') else '否'}" if s else "余量通过=未跑",
                f"最大对照={s.get('最大对照误差') if s else '未跑'}",
                f"二范对照={s.get('二范对照误差') if s else '未跑'}",
                f"总通过={'是' if s.get('总通过') else '否'}" if s else "总通过=未跑",
                f"净安={'净' if a and a.get('安检净') else ('红' if a else '未跑')}",
                f"本轮齐={'是' if payload['齐'] else '否'}",
                f"求解次数={self.stats.solve_count}",
                f"净安次数={self.stats.asan_count}",
                f"习阵次数={self.stats.drill_count}",
                f"进程异常={self.stats.process_faults}",
            ]
            if s:
                lines.append(f"摘要={s.get('摘要')}")
            if a:
                lines.append(f"净安说明={a.get('安检说明')}")
            return "\n".join(lines) + "\n"
