# -*- coding: utf-8 -*-
"""同轮对调核验：方式一切过去，松弛席/格床/余量/对照/净安/摘录必须同属当轮。

只依赖标准库：用桩替换二进制，验证轮的状态机与接口载荷口径。
    python3 -I -m unittest discover -s backend/tests -v
"""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.workspace import PadWorkspace  # noqa: E402

MODES = {
    "jacobi_safe": "同拍松",
    "harmonic_xy": "扫行松",
    "sor_safe": "加速松",
    "oob_drill": "扫行松",
    "residual_hot": "同拍松",
}


class StubWorkspace(PadWorkspace):
    """不调 cmake/g++，直接给出与 kv 输出同等形状的结果。"""

    def __init__(self) -> None:
        super().__init__(pathlib.Path(tempfile.mkdtemp()))
        self.calls: list[tuple[bool, str]] = []

    def ensure_builds(self, need_asan=None):  # 桩：不构建
        return {"普通编译": True, "净化编译": True}

    def _run_bin(self, asan: bool, case_id: str, time_limit_ms: float):
        self.calls.append((asan, case_id))
        mode = MODES.get(case_id, "扫行松")
        ok = case_id not in {"residual_hot", "oob_drill", "omega_hot"}
        r = {
            "工况编号": case_id,
            "工况标题": case_id,
            "松弛方式": mode,
            "总通过": ok,
            "余量": 1e-3,
            "余量通过": ok,
            "最大对照误差": 1e-3,
            "最大对照通过": ok,
            "二范对照误差": 1e-4,
            "二范对照通过": ok,
            "耗时毫秒": 5.0,
            "耗时通过": True,
            "迭代轮次": 50,
            "场抽样": [1.0, 2.0, 3.0, 4.0],
            "场抽样宽": 2,
            "场抽样高": 2,
            "横格": 10,
            "纵格": 10,
            "横步": 0.1,
            "纵步": 0.1,
            "格点数": 144,
            "摘要": "桩",
            "越界写": case_id == "oob_drill",
            "净化编译": asan,
            "原始退出码": 0,
            "进程异常": False,
        }
        r["安检净"] = (case_id != "oob_drill") if asan else None
        r["安检说明"] = "桩" if asan else "本次为普通编译，未跑净化净安"
        return r


class RoundBleedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = StubWorkspace()

    # 跑松弛 → 松弛席/格床/余量 同属当轮
    def test_solve_round_carries_field_and_gates(self) -> None:
        self.ws.solve("jacobi_safe", 20000)
        p = self.ws.round_payload("jacobi_safe", "同拍松")
        self.assertEqual(p["松弛方式"], "同拍松")
        self.assertTrue(p["方式一致"])
        self.assertEqual(p["最近求解"]["场抽样"], [1.0, 2.0, 3.0, 4.0])
        self.assertTrue(p["门闩"]["余量"]["通过"])
        self.assertTrue(p["门闩"]["最大对照"]["通过"])

    # 同拍松跑完立刻切到扫行松：不能还停在上一路的场上
    def test_switch_lane_does_not_bleed(self) -> None:
        self.ws.solve("jacobi_safe", 20000)
        p = self.ws.round_payload("harmonic_xy", "扫行松")
        self.assertIsNone(p["最近求解"])
        self.assertEqual(p["松弛方式"], "")
        self.assertIsNone(p["方式一致"])
        self.assertFalse(p["齐"])

    # 方式字样查到旧场：必须报“方式已经切了，场仍是上一路的”
    def test_mode_mismatch_is_red(self) -> None:
        self.ws.solve("harmonic_xy", 20000)
        p = self.ws.round_payload("harmonic_xy", "同拍松")
        self.assertFalse(p["方式一致"])
        self.assertEqual(p["同轮"]["摘要"], "方式已经切了，场仍是上一路的")

    # 净安并入同一轮才收口；重跑松弛会作废旧净安
    def test_asan_same_round_then_resolve_resets(self) -> None:
        self.ws.solve("harmonic_xy", 20000)
        first = self.ws.round_payload("harmonic_xy", "扫行松")
        self.assertFalse(first["齐"])
        self.ws.asan_run("harmonic_xy", 45000)
        joined = self.ws.round_payload("harmonic_xy", "扫行松")
        self.assertTrue(joined["净安同轮"])
        self.assertTrue(joined["齐"])
        self.ws.solve("harmonic_xy", 20000)
        again = self.ws.round_payload("harmonic_xy", "扫行松")
        self.assertFalse(again["净安同轮"])
        self.assertFalse(again["齐"])
        self.assertNotEqual(again["轮编号"], joined["轮编号"])

    # 没跑松弛先跑净安，不算本轮收口
    def test_asan_without_solve_is_not_done(self) -> None:
        self.ws.asan_run("coarse_mesh", 45000)
        p = self.ws.round_payload("coarse_mesh", "扫行松")
        self.assertIsNone(p["最近求解"])
        self.assertFalse(p["净安同轮"])
        self.assertFalse(p["齐"])

    # 旁路习阵不能冲掉主路径本轮
    def test_drill_bypass_keeps_main_round(self) -> None:
        self.ws.solve("harmonic_xy", 20000)
        before = self.ws.round_payload("harmonic_xy", "扫行松")
        view_before = self.ws.view_case
        self.ws.solve("oob_drill", 20000, store=False, view=False)
        self.ws.asan_run("oob_drill", 45000, store=False, view=False)
        after = self.ws.round_payload("harmonic_xy", "扫行松")
        self.assertEqual(before, after)
        self.assertEqual(self.ws.view_case, view_before)
        self.assertNotIn("oob_drill", self.ws._rounds)

    # 摘录按当轮工况与方式导出
    def test_export_is_scoped(self) -> None:
        self.ws.solve("sor_safe", 20000)
        txt = self.ws.export_text("sor_safe", "加速松")
        self.assertIn("工况编号=sor_safe", txt)
        self.assertIn("松弛方式=加速松", txt)
        self.assertIn("所选方式=加速松", txt)
        self.assertIn("方式一致=是", txt)
        self.assertNotIn("harmonic_xy", txt)

    # 切到没跑过的工况，摘录如实写未跑
    def test_export_unrun_lane(self) -> None:
        self.ws.solve("jacobi_safe", 20000)
        txt = self.ws.export_text("harmonic_xy", "扫行松")
        self.assertIn("松弛方式=未跑", txt)
        self.assertIn("方式一致=未跑", txt)
        self.assertNotIn("同拍松", txt)


if __name__ == "__main__":
    unittest.main()
