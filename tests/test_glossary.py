"""한영 태그 사전(tools/glossary.py ↔ extension/engine/glossary.js) 임포트·3계층 병합·검색·CLI·확장 번들 테스트."""

from __future__ import annotations

import csv
import gzip
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from fixtures import ROOT, build, builder, core, overlay_rows
from tools import extension, glossary, tagcomplete

RUNNER = ROOT / "tests" / "extension" / "run_glossary.mjs"


def _write_sample_csv(path: Path) -> None:
    rows = [
        ["1girl", "0", "6421189",
         "[인물 → 인원수 및 관계] 여성 1명: 이미지에 여성 캐릭터가 한 명 등장하는 경우에 사용되는 태그입니다. / 키워드: 여자, 한명, 솔로"],
        ["smile", "0", "3103697",
         "[인물 → 상태 및 감정] 미소: 기쁨, 즐거움, 행복 등을 나타내는 표정입니다. / 키워드: 미소, 웃음, 스마일"],
        ["long_hair", "0", "4677240",
         "[패션 → 헤어] 장발: 머리카락 길이가 어깨를 넘어 허리까지 닿는 스타일입니다. / 키워드: 긴 머리, 장발, 롱헤어"],
        ["hatsune_miku", "4", "150000",
         "[출처 → 캐릭터] 하츠네 미쿠: 보컬로이드 캐릭터입니다. / 키워드: 미쿠, 보컬로이드"],
        ["obscure_tag", "0", "250",
         "[기타 → 기타] 추측: 불명확한 태그 설명입니다. / 키워드: 추측키워드, 미상"],
        ["blue_eyes", "0", "1887667",
         "[인물 → 신체 부위] 파란 눈: 파란색 눈동자를 가진 캐릭터에 사용되는 태그입니다. / 키워드: 벽안, 파란 눈, 눈동자"],
        ["virtual_youtuber", "0", "656987",
         "[출처 → 기타] 버츄얼 유튜버: 디지털 아바타로 활동하는 제작자입니다. / 키워드: 버튜버, VTuber, 가상 유튜버"],
        ["hakurei_reimu", "4", "101613",
         "[출처 → 캐릭터] 하쿠레이 레이무: 동방 프로젝트의 주인공입니다. / 키워드: 하쿠레이 레이무, 동방 프로젝트, 무녀"],
        ["yin_yang_orb", "0", "2617",
         "[사물 → 소품] 음양옥: 하쿠레이 레이무가 사용하는 구슬입니다. / 키워드: 음양, 구슬, 레이무"],
        ["silver_wolf_(honkai:_star_rail)", "4", "6150",
         "[출처 → 캐릭터] 은랑 (붕괴: 스타레일): 게임 '붕괴: 스타레일'의 해커 캐릭터입니다. / 키워드: 붕괴 스타레일, 은랑, 해커"],
        ["nijisanji", "3", "92390",
         "[출처 → 작품] 니지산지: 대형 버츄얼 유튜버 그룹입니다. / 키워드: 버튜버, 라이버"],
    ]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)


class GlossaryTests(unittest.TestCase):
    def setUp(self):
        self.pack_data, _ = build()
        self.pack = core.TagPack(self.pack_data)

    def test_import_filters_and_3layer_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            csv_path = t / "autocomplete.csv"
            _write_sample_csv(csv_path)

            # 1) 기본(전체 수용) + 추측 플래그 확인 + 괄호 안 콜론 파싱 보존 확인
            entries, stats = glossary.parse_autocomplete_csv(csv_path, self.pack)
            self.assertEqual(stats["kept"], 11)
            self.assertEqual(stats["inference"], 1)
            self.assertTrue(entries["obscure tag"]["inference"])
            self.assertEqual(entries["long hair"]["ko"], "장발")
            self.assertIn("롱헤어", entries["long hair"]["kw"])
            self.assertEqual(entries["silver wolf (honkai: star rail)"]["ko"], "은랑 (붕괴: 스타레일)")
            self.assertIn("해커 캐릭터", entries["silver wolf (honkai: star rail)"]["desc"])

            # 기존 깨진 콜론 엔트리 무손실 복구 확인
            broken = {
                "silver wolf (honkai: star rail)": {
                    "ko": "은랑 (붕괴",
                    "desc": "스타레일): 게임 '붕괴: 스타레일'의 캐릭터입니다.",
                    "kw": ["은랑"],
                    "inference": False,
                },
                "2b (nier:automata)": {
                    "ko": "2B (니어",
                    "desc": "오토마타): '니어:오토마타'의 주인공입니다.",
                    "kw": ["2B"],
                    "inference": False,
                },
            }
            repaired, rep_count = glossary.repair_colon_entries(broken)
            self.assertEqual(rep_count, 2)
            self.assertEqual(repaired["silver wolf (honkai: star rail)"]["ko"], "은랑 (붕괴: 스타레일)")
            self.assertEqual(repaired["2b (nier:automata)"]["ko"], "2B (니어: 오토마타)")

            # 2) --min-count 및 --general-only 필터
            filtered, fstats = glossary.parse_autocomplete_csv(csv_path, self.pack, min_count=1000, general_only=True)
            self.assertNotIn("obscure tag", filtered)
            self.assertNotIn("hatsune miku", filtered)
            self.assertIn("smile", filtered)
            self.assertGreaterEqual(fstats["skipped_count"], 1)

            # 3) 3계층 병합: 공용 < 외부 임포트 < 사용자 로컬
            pub_dir = t / "public"
            pub_dir.mkdir()
            (pub_dir / "base.json").write_text(json.dumps({
                "entries": {
                    "smile": {"ko": "공용미소", "desc": "공용 설명", "kw": ["공용"], "inference": False},
                    "blush": {"ko": "홍조", "desc": "공용 홍조", "kw": ["볼빨간"], "inference": False},
                }
            }, ensure_ascii=False), encoding="utf-8")
            user_path = t / "user.json"
            user_path.write_text(json.dumps({
                "entries": {
                    "smile": {"ko": "내 미소", "desc": "사용자 설명", "kw": ["커스텀웃음"], "inference": False},
                }
            }, ensure_ascii=False), encoding="utf-8")

            out_pack = t / "glossary.json.gz"
            res = glossary.import_autocomplete_csv(
                csv_path, self.pack,
                public_dir=pub_dir, imported_path=t / "imported.json",
                user_path=user_path, out_path=out_pack,
            )
            self.assertTrue(out_pack.is_file())
            self.assertEqual(res["total"], 12)  # 11(csv) + blush(public)
            loaded = glossary.load_glossary_pack(out_pack)
            self.assertEqual(loaded["entries"]["blush"]["ko"], "홍조")       # 공용 유지
            self.assertEqual(loaded["entries"]["long hair"]["ko"], "장발")   # 임포트 적용
            self.assertEqual(loaded["entries"]["smile"]["ko"], "내 미소")    # 사용자 최우선

    def test_search_ranking_and_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "ac.csv"
            _write_sample_csv(csv_path)
            entries, _ = glossary.parse_autocomplete_csv(csv_path, self.pack)
            gl = glossary.build_glossary_pack(entries)

            # 한글명 정확/부분 검색
            hits = glossary.search_glossary("미소", self.pack, gl)
            self.assertEqual(hits[0]["key"], "smile")
            self.assertEqual(hits[0]["match"], "ko_exact")

            # 키워드 검색
            hits_kw = glossary.search_glossary("벽안", self.pack, gl)
            self.assertEqual(hits_kw[0]["key"], "blue eyes")
            self.assertEqual(hits_kw[0]["match"], "kw_exact")

            # 외래어 표기 완화(버추얼 ↔ 버츄얼) 및 공백 무시(버추얼유튜버)
            hits_vt = glossary.search_glossary("버추얼 유튜버", self.pack, gl)
            self.assertEqual(hits_vt[0]["key"], "virtual youtuber")
            self.assertEqual(hits_vt[0]["match"], "ko_fold_exact")
            hits_vt_cmp = glossary.search_glossary("버추얼유튜버", self.pack, gl)
            self.assertEqual(hits_vt_cmp[0]["key"], "virtual youtuber")

            # 한글명 단어 일치(ko_word)가 키워드 정확 일치(kw_exact)보다 우선
            hits_reimu = glossary.search_glossary("레이무", self.pack, gl)
            self.assertEqual(hits_reimu[0]["key"], "hakurei reimu")
            self.assertEqual(hits_reimu[0]["match"], "ko_word")

            # IME 조합 중간 자모 접두/부분 매칭(받침 도깨비불·겹받침 포함)
            self.assertEqual(glossary.search_glossary("버충", self.pack, gl)[0]["key"], "virtual youtuber")
            self.assertEqual(glossary.search_glossary("은ㄹ", self.pack, gl)[0]["key"], "silver wolf (honkai: star rail)")
            self.assertEqual(glossary.search_glossary("니지삱", self.pack, gl)[0]["key"], "nijisanji")
            self.assertEqual(glossary.search_glossary("레임", self.pack, gl)[0]["key"], "hakurei reimu")
            self.assertTrue(glossary.is_lone_jamo("ㄹ"))
            self.assertFalse(glossary.is_lone_jamo("은ㄹ"))

            # 정본 taxonomy 카테고리 필터 (외부 CSV 분류 대신 우리 taxonomy 사용)
            hits_hair = glossary.search_glossary("", self.pack, gl, category="body/hair")
            self.assertEqual([h["key"] for h in hits_hair], ["long hair"])
            self.assertIn("→", hits_hair[0]["category_label"])

            # 추측 제외 필터
            hits_all = glossary.search_glossary("추측키워드", self.pack, gl)
            self.assertEqual(len(hits_all), 1)
            hits_no_inf = glossary.search_glossary("추측키워드", self.pack, gl, exclude_inference=True)
            self.assertEqual(hits_no_inf, [])

    @unittest.skipUnless(shutil.which("node"), "Node 가 없음")
    def test_python_and_js_search_parity(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "ac.csv"
            _write_sample_csv(csv_path)
            entries, _ = glossary.parse_autocomplete_csv(csv_path, self.pack)
            gl = glossary.build_glossary_pack(entries)

            cases = [
                {"query": "smile"},
                {"query": "미소"},
                {"query": "벽안"},
                {"query": "롱헤어"},
                {"query": "파란 눈동자"},
                {"query": "버추얼 유튜버"},
                {"query": "버추얼유튜버"},
                {"query": "버충"},
                {"query": "레이무"},
                {"query": "레임"},
                {"query": "은ㄹ"},
                {"query": "은랑"},
                {"query": "니지삱"},
                {"query": "하쿠레이레이무"},
                {"query": "longhair"},
                {"query": "", "category": "body/hair"},
                {"query": "", "category": "subject"},
                {"query": "추측키워드", "exclude_inference": False},
                {"query": "추측키워드", "exclude_inference": True},
                {"query": "1girl", "max_rating": "g"},
            ]
            proc = subprocess.run(
                ["node", str(RUNNER)],
                input=json.dumps({"pack": self.pack_data, "glossary": gl, "cases": cases}, ensure_ascii=False),
                capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            js_results = json.loads(proc.stdout)
            for i, c in enumerate(cases):
                py = glossary.search_glossary(
                    c["query"], self.pack, gl,
                    category=c.get("category", ""),
                    max_rating=c.get("max_rating", "e"),
                    exclude_inference=bool(c.get("exclude_inference")),
                )
                self.assertEqual(py, js_results[i], f"case #{i} mismatch: {c}")

    def test_tagcomplete_with_glossary_and_extension_no_local_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            pack_path = t / "tagpack.json.gz"
            builder.write_pack(self.pack_data, pack_path)
            gl_path = t / "glossary.json.gz"
            gl = glossary.build_glossary_pack({
                "masterpiece": {"ko": "걸작", "desc": "최고 품질 표현", "kw": ["고품질", "명작"], "inference": False},
            })
            glossary.write_glossary_pack(gl, gl_path)

            # tagcomplete --with-glossary: 메모에 한글명, 별칭에 키워드 반영
            from fixtures import EXTRA
            rows = tagcomplete.rows_for(self.pack_data, EXTRA, glossary=gl)
            mp = [r for r in rows if r[0] == "masterpiece"]
            self.assertTrue(mp)
            self.assertIn("걸작", mp[0][2])
            self.assertIn("고품질", mp[0][3])

            # extension.write_data: glossary_path 전달 시 포함, None(--no-local) 시 기존 파일 제거
            ext_dir = t / "ext"
            extension.write_data(pack_path, extension=ext_dir, shared=t, glossary_path=gl_path)
            self.assertTrue((ext_dir / "data" / extension.GLOSSARY_NAME).is_file())
            cat1 = json.loads((ext_dir / "data" / extension.CATALOG_NAME).read_text(encoding="utf-8"))
            self.assertTrue(cat1["has_glossary"])

            extension.write_data(pack_path, extension=ext_dir, shared=t, glossary_path=None)
            self.assertFalse((ext_dir / "data" / extension.GLOSSARY_NAME).exists())
            cat2 = json.loads((ext_dir / "data" / extension.CATALOG_NAME).read_text(encoding="utf-8"))
            self.assertFalse(cat2["has_glossary"])

    def test_gui_store_search_and_evidence_glossary_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            csv_path = t / "ac.csv"
            _write_sample_csv(csv_path)
            entries, _ = glossary.parse_autocomplete_csv(csv_path, self.pack)
            gl_path = t / "glossary.json.gz"
            glossary.write_glossary_pack(glossary.build_glossary_pack(entries), gl_path)

            from test_gui import make_store
            from gui.store import Query, Store
            base_store, ov_path = make_store(tmp)
            store = Store(loader=base_store._loader, overlay_path=ov_path, committed=lambda: None,
                          extra_dir=base_store.extra_dir, glossary_path=gl_path)

            # 한글명·키워드 통합 검색 (한글 정확 일치 우선)
            res_ko = store.find(Query(text="미소", type=None))
            self.assertTrue(res_ko)
            self.assertEqual(res_ko[0].name, "smile")
            res_kw = store.find(Query(text="벽안", type=None))
            self.assertEqual([e.name for e in res_kw], ["blue_eyes"])
            self.assertEqual(store.glossary_of("long_hair")["ko"], "장발")

            # EvidencePanel 한글 사전 요약 카드 표시·숨김 및 TagListPage IME·기본값·한글명 컬럼·정렬 검증
            try:
                from PySide6.QtCore import Qt
                from PySide6.QtGui import QInputMethodEvent
                from PySide6.QtWidgets import QApplication
                from gui.evidence_panel import EvidencePanel
                from gui.models import COL_COUNT, COL_KO
                from gui.pages import TagListPage
            except ImportError:
                return
            app = QApplication.instance() or QApplication([])
            panel = EvidencePanel(store, path=t / "ev.json", get=lambda *a: None, delay=0)
            page = TagListPage(store)
            page_no_gl = TagListPage(base_store)
            try:
                panel.set_name("smile")
                self.assertFalse(panel.glossary_card.isHidden())
                self.assertIn("미소", panel.glossary_title.text())
                self.assertIn("표정", panel.glossary_desc.text())
                self.assertIn("웃음", panel.glossary_kw.text())

                panel.set_name("nonexistent_tag_xyz")
                self.assertTrue(panel.glossary_card.isHidden())

                # 1) 기본 필터가 최상단 '전체 종류(None)'인지 확인
                self.assertEqual(page.type_combo.currentIndex(), 0)
                self.assertEqual(page.type_combo.itemText(0), "전체 종류")
                self.assertIsNone(page.type_combo.currentData())

                # 2) 사전 유무에 따른 한글명 컬럼 표시/숨김
                self.assertFalse(page.view.isColumnHidden(COL_KO))
                self.assertTrue(page_no_gl.view.isColumnHidden(COL_KO))
                row_smile = page.model.row_of("smile")
                self.assertEqual(page.model.data(page.model.index(row_smile, COL_KO)), "미소")

                # 3) IME preedit 실시간 반영 및 단독 자모 1글자 깜빡임 방지
                before_count = page.model.rowCount()
                page.search.inputMethodEvent(QInputMethodEvent("ㅁ", []))
                self.assertEqual(page.search.effective_text(), "ㅁ")
                self.assertFalse(page._search_timer.isActive())  # 단독 자모 1글자는 직전 목록 유지
                self.assertEqual(page.model.rowCount(), before_count)

                page.search.inputMethodEvent(QInputMethodEvent("미소", []))
                self.assertEqual(page.search.effective_text(), "미소")
                self.assertTrue(page._search_timer.isActive())
                page._search_timer.stop()
                page.refresh(keep=False)
                self.assertEqual(page.model.entries[0].name, "smile")
                self.assertFalse(page.view.horizontalHeader().isSortIndicatorShown())  # 검색 중 관련도 순

                # 4) 검색 중 헤더 클릭 시 사용자 정렬 존중, 검색어 비우면 복귀
                page._on_header_clicked(COL_COUNT)
                self.assertTrue(page.view.horizontalHeader().isSortIndicatorShown())
                page.search.clear()
                page._search_timer.stop()
                page.refresh(keep=False)
                self.assertTrue(page.view.horizontalHeader().isSortIndicatorShown())
                self.assertEqual(page.model.rowCount(), before_count)
            finally:
                panel.close()
                page.close()
                page_no_gl.close()
                app.processEvents()


if __name__ == "__main__":
    unittest.main()
