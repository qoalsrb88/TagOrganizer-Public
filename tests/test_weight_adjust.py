"""Ctrl+↑/↓ 가중치 조절 정본 모듈(JS weight.js ↔ Python tools/weight_adjust.py) 단위·교차 동등성 테스트."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from dataclasses import asdict

from fixtures import ROOT
from tools import weight_adjust as wa

RUNNER = ROOT / "tests" / "extension" / "run_weight.mjs"


def _run_js(cases):
    proc = subprocess.run(
        ["node", str(RUNNER)],
        input=json.dumps({"cases": cases}, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"run_weight.mjs 실패: {proc.stderr}")
    return json.loads(proc.stdout)


def _py_result(res):
    if res is None:
        return None
    return {
        "value": res.value,
        "selectionStart": res.selection_start,
        "selectionEnd": res.selection_end,
        "replaceStart": res.replace_start,
        "replaceEnd": res.replace_end,
        "replacement": res.replacement,
    }


class WeightAdjustUnitTests(unittest.TestCase):
    def test_webui_basic_step_and_unwrap(self):
        r1 = wa.adjust_prompt_weight("1girl, smile, blue sky", 9, 9, mode="webui", direction=1)
        self.assertEqual(r1.value, "1girl, (smile:1.1), blue sky")
        r2 = wa.adjust_prompt_weight(r1.value, r1.selection_start, r1.selection_end, mode="webui", direction=-1)
        self.assertEqual(r2.value, "1girl, smile, blue sky")

    def test_keep_default_weight_preserves_1_0(self):
        r1 = wa.adjust_prompt_weight("1girl, (smile:1.1)", 10, 10, mode="webui", direction=-1, keep_default_weight=True)
        self.assertEqual(r1.value, "1girl, (smile:1.0)")
        r2 = wa.adjust_prompt_weight("1girl, 1.1::smile ::", 12, 12, mode="novelai", direction=-1, keep_default_weight=True)
        self.assertEqual(r2.value, "1girl, 1.0::smile ::")
        # 다시 올리면 1.1로 복귀
        r3 = wa.adjust_prompt_weight(r2.value, r2.selection_start, r2.selection_end, mode="novelai", direction=1,
                                     keep_default_weight=True)
        self.assertEqual(r3.value, "1girl, 1.1::smile ::")

    def test_fine_step_0_05(self):
        r1 = wa.adjust_prompt_weight("1girl, smile", 9, 9, mode="novelai", direction=1, step=wa.FINE_WEIGHT_STEP)
        self.assertEqual(r1.value, "1girl, 1.05::smile ::")
        r2 = wa.adjust_prompt_weight(r1.value, r1.selection_start, r1.selection_end, mode="novelai", direction=1,
                                     step=wa.FINE_WEIGHT_STEP)
        self.assertEqual(r2.value, "1girl, 1.1::smile ::")

    def test_novelai_number_tail_and_nested(self):
        # 숫자로 끝나는 태그 공백 없는 닫기도 안전하게 인식하고 공백 포함해 출력
        r = wa.adjust_prompt_weight("1.1::year 2024::", 8, 8, mode="novelai", direction=1)
        self.assertEqual(r.value, "1.2::year 2024 ::")
        # 중첩 가중치 언래핑 정규화
        r2 = wa.adjust_prompt_weight("1.1::1.3::smile :: ::", 8, 8, mode="novelai", direction=1)
        self.assertEqual(r2.value, "1.2::smile ::")
        r3 = wa.adjust_prompt_weight("((smile:1.2):1.3)", 5, 5, mode="webui", direction=1)
        self.assertEqual(r3.value, "(smile:1.4)")

    def test_colon_inside_tag_and_escaped_parens(self):
        text = r"(honkai: star rail:1.2), (star \(symbol\):1.1)"
        spans = wa.tokenize_weights(text)
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0].core, "honkai: star rail")
        self.assertEqual(spans[1].core, r"star \(symbol\)")
        r = wa.adjust_prompt_weight(text, 5, 5, mode="webui", direction=1)
        self.assertEqual(r.value, r"(honkai: star rail:1.3), (star \(symbol\):1.1)")

    def test_natural_sentence_word_fallback(self):
        text = "A young girl standing quietly under the bright moonlight near a quiet river"
        pos = text.index("bright") + 2
        r = wa.adjust_prompt_weight(text, pos, pos, mode="webui", direction=1)
        self.assertIn("(bright:1.1)", r.value)
        self.assertTrue(r.value.startswith("A young girl"))

    def test_mixed_selection_and_v3_brackets(self):
        text = "1girl, (smile:1.2), blush"
        r = wa.adjust_prompt_weight(text, 7, len(text), mode="webui", direction=1)
        self.assertEqual(r.value, "1girl, (smile:1.3), (blush:1.1)")

        v3 = wa.adjust_prompt_weight("1girl, smile", 9, 9, mode="novelai-v3", direction=1)
        self.assertEqual(v3.value, "1girl, {smile}")
        v3_down = wa.adjust_prompt_weight("1girl, [smile]", 9, 9, mode="novelai-v3", direction=-1)
        self.assertEqual(v3_down.value, "1girl, [[smile]]")


class WeightAdjustParityTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node 가 없음")
    def test_python_and_js_parity(self):
        cases = [
            {"op": "tokenize", "text": r"(honkai: star rail:1.2), 1.1::year 2024::, {{sky}}, [[fog]], -0.5::blur ::"},
            {"op": "tokenize", "text": "((smile:1.2):1.3), 1.1::1.2::tag :: ::"},
            {"op": "detect", "text": "1.2::smile ::, 1girl", "fallback": "webui"},
            {"op": "detect", "text": "(smile:1.2), 1girl", "fallback": "novelai"},
            {"op": "detect", "text": "{{smile}}, 1girl", "fallback": "webui"},
            {"op": "detect", "text": "1girl, smile", "fallback": "novelai"},
            {"op": "runs", "text": "1.2::long hair,\n  blue eyes ::"},
            {"op": "validate", "text": r"(a \(b\):1.2)"},
            {"op": "validate", "text": "(a:1.2"},
            # adjust cases
            {"op": "adjust", "text": "1girl, smile, blush", "start": 9, "end": 9, "mode": "webui", "direction": 1, "step": 0.1},
            {"op": "adjust", "text": "1girl, (smile:1.1)", "start": 10, "end": 10, "mode": "webui", "direction": -1, "step": 0.1, "keepDefaultWeight": False},
            {"op": "adjust", "text": "1girl, (smile:1.1)", "start": 10, "end": 10, "mode": "webui", "direction": -1, "step": 0.1, "keepDefaultWeight": True},
            {"op": "adjust", "text": "1girl, 1.1::smile ::", "start": 12, "end": 12, "mode": "novelai", "direction": -1, "step": 0.1, "keepDefaultWeight": True},
            {"op": "adjust", "text": "1girl, 1.0::smile ::", "start": 12, "end": 12, "mode": "novelai", "direction": 1, "step": 0.05, "keepDefaultWeight": True},
            {"op": "adjust", "text": "1girl, smile", "start": 9, "end": 9, "mode": "novelai", "direction": -1, "step": 0.05, "keepDefaultWeight": False},
            {"op": "adjust", "text": "1girl, -0.1::blur ::", "start": 10, "end": 10, "mode": "novelai", "direction": -1, "step": 0.1},
            {"op": "adjust", "text": "1.1::year 2024::, 1girl", "start": 7, "end": 7, "mode": "novelai", "direction": 1, "step": 0.1},
            {"op": "adjust", "text": "1girl, (smile:1.2), blush", "start": 7, "end": 25, "mode": "webui", "direction": 1, "step": 0.1},
            {"op": "adjust", "text": "1girl, 1.1::smile ::, blush", "start": 0, "end": 27, "mode": "novelai", "direction": -1, "step": 0.1, "keepDefaultWeight": True},
            {"op": "adjust", "text": "1girl, {{smile}}", "start": 10, "end": 10, "mode": "novelai-v3", "direction": -1, "step": 0.1},
            {"op": "adjust", "text": "A young girl standing quietly under the bright moonlight near a quiet river", "start": 42, "end": 42, "mode": "webui", "direction": 1, "step": 0.1},
            {"op": "adjust", "text": "1girl, ", "start": 7, "end": 7, "mode": "webui", "direction": 1, "step": 0.1},
        ]
        js_results = _run_js(cases)
        for i, c in enumerate(cases):
            op = c["op"]
            if op == "tokenize":
                py = [asdict(s) for s in wa.tokenize_weights(c["text"])]
            elif op == "detect":
                py = wa.detect_weight_mode(c["text"], c["fallback"])
            elif op == "runs":
                py = wa.split_painted_runs(c["text"])
            elif op == "validate":
                py = wa.validate_parentheses(c["text"])
            else:
                py = _py_result(wa.adjust_prompt_weight(
                    c["text"], c["start"], c["end"],
                    mode=c["mode"], direction=c["direction"], step=c["step"],
                    keep_default_weight=bool(c.get("keepDefaultWeight")),
                ))
            self.assertEqual(py, js_results[i], f"case #{i} mismatch: {c}")


class GuiPreviewWeightShortcutTests(unittest.TestCase):
    def test_preview_input_ctrl_arrows_and_keep_default_weight(self):
        try:
            from PySide6.QtCore import Qt
            from PySide6.QtGui import QKeyEvent
            from PySide6.QtWidgets import QApplication
            from gui import ops
            from gui.store import Store
            from gui.work import PreviewPage
        except ImportError:
            self.skipTest("PySide6 가 없음")
        app = QApplication.instance() or QApplication([])
        page = PreviewPage(Store(), ops.Env())
        try:
            page.dialect.setCurrentIndex(page.dialect.findData("nai"))
            page.keep_default_weight.setChecked(True)
            page.input.setPlainText("1girl, smile")
            cur = page.input.textCursor()
            cur.setPosition(9)
            page.input.setTextCursor(cur)

            QApplication.sendEvent(page.input, QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Up, Qt.ControlModifier))
            self.assertEqual(page.input.toPlainText(), "1girl, 1.1::smile ::")
            QApplication.sendEvent(page.input, QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Down, Qt.ControlModifier | Qt.ShiftModifier))
            self.assertEqual(page.input.toPlainText(), "1girl, 1.05::smile ::")
            QApplication.sendEvent(page.input, QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Down, Qt.ControlModifier | Qt.ShiftModifier))
            self.assertEqual(page.input.toPlainText(), "1girl, 1.0::smile ::")
            self.assertTrue(page.options()["keep_default_weight"])
        finally:
            page.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
