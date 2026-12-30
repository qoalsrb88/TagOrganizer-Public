"""퀵 세팅 그림 조작 위젯 — 크롭 틀(3D 목각 인형)과 방향·높이 다이얼.

확장(`extension/editor/stage.js`)과 같은 조작·시각 규칙을 PySide6 QPainter 로 구현한다.
- 크롭 칸: 고른 포즈·시선의 3D 목각 인형을 고른 카메라 방향·높이에서 투영해 그리고,
  위아래(누운 자세는 좌우) 손잡이를 끌어 `framing` 태그를 바꾼다.
- 방향 다이얼: 위에서 내려다본 원형 트랙(아래가 정면, 좌우 대칭). 클릭·끌기로 방향을 고르고,
  Ctrl/Shift+클릭으로 복수 방향을 토글하며, 가운데 피사체 아이콘을 누르면 방향 태그를 비운다.
- 높이 다이얼: 옆에서 본 반원 트랙(위 `from above`, 가운데 수평, 아래 `from below`).
- 점선·흐린 채움은 프롬프트에 원래 든 태그(자동 상태), 실선·강조색은 덮어쓰기 선택을 뜻한다.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolTip, QVBoxLayout, QWidget

from . import figure, theme

CROP_W, CROP_H = 100.0, 136.0
CROP_SCALE = 114.0
CROP_FIT_W, CROP_FIT_H = 88.0, 124.0
CROP_PAD = 3.0

DIR_W, DIR_H = 88, 88
DIR_CX, DIR_CY, DIR_R0, DIR_R1, DIR_CAM = 44.0, 44.0, 13.0, 31.0, 38.0

HEIGHT_W, HEIGHT_H = 52, 88
HEIGHT_CX, HEIGHT_CY, HEIGHT_R0, HEIGHT_R1, HEIGHT_CAM = 10.0, 44.0, 13.0, 31.0, 37.0


def _polar(cx: float, cy: float, r: float, angle_deg: float) -> Tuple[float, float]:
    """angle_deg=0 이 아래(정면), 시계 반대(오른쪽)으로 갈수록 커진다."""
    t = math.radians(angle_deg)
    return cx + r * math.sin(t), cy + r * math.cos(t)


def _sector_path(cx: float, cy: float, r0: float, r1: float, a0: float, a1: float) -> QPainterPath:
    outer = QRectF(cx - r1, cy - r1, r1 * 2.0, r1 * 2.0)
    inner = QRectF(cx - r0, cy - r0, r0 * 2.0, r0 * 2.0)
    path = QPainterPath()
    x0, y0 = _polar(cx, cy, r1, a0)
    path.moveTo(x0, y0)
    path.arcTo(outer, a0 - 90.0, a1 - a0)
    x2, y2 = _polar(cx, cy, r0, a1)
    path.lineTo(x2, y2)
    path.arcTo(inner, a1 - 90.0, -(a1 - a0))
    path.closeSubpath()
    return path


def _alpha(color_hex: str, ratio: float) -> QColor:
    c = QColor(color_hex)
    c.setAlphaF(max(0.0, min(1.0, ratio)))
    return c


def _pad_box(box: figure.Box, pad: float) -> figure.Box:
    return (
        max(2.0, box[0] - pad),
        max(2.0, box[1] - pad),
        min(CROP_W - 2.0, box[2] + pad),
        min(CROP_H - 2.0, box[3] + pad),
    )


class _CropCanvas(QWidget):
    """3D 목각 인형 + 크롭 틀/손잡이 캔버스."""

    def __init__(self, stage: QuickStage) -> None:
        super().__init__(stage)
        self._stage = stage
        self._hovered = False
        self._drag_edge: Optional[str] = None
        self.setFixedSize(int(CROP_W), int(CROP_H))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("크롭")
        self.setToolTip("틀의 손잡이를 끌어 크롭을 고릅니다.\n인형은 고른 포즈·시선을 선택한 방향·높이에서 본 모습입니다.\n"
                        "더블클릭 또는 Delete: 자동")

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        layout = self._stage._layout
        if layout is None:
            return
        pos = event.position()
        lo, hi = self._stage._crop_span()
        v = pos.x() if layout["axis"] == "x" else pos.y()
        self._drag_edge = "lo" if abs(v - lo) <= abs(v - hi) else "hi"
        self._apply_drag(pos)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_edge is not None:
            self._apply_drag(event.position())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_edge is not None:
            self._drag_edge = None
            self.update()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_edge = None
            self._stage.set_framing("")
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._stage.set_framing("")
            return
        covers = self._stage.covers["framing"]
        if not covers:
            super().keyPressEvent(event)
            return
        step = {
            Qt.Key.Key_Up: -1, Qt.Key.Key_Left: -1,
            Qt.Key.Key_Down: 1, Qt.Key.Key_Right: 1,
        }.get(key)
        if step is None and key not in (Qt.Key.Key_Home, Qt.Key.Key_End):
            super().keyPressEvent(event)
            return
        shown = self._stage.state["framing"] or self._stage.prompt_framing()
        now = covers.index(shown) if shown in covers else -1
        if key == Qt.Key.Key_Home:
            at = 0
        elif key == Qt.Key.Key_End:
            at = len(covers) - 1
        else:
            at = 0 if now < 0 else now + step
        if 0 <= at < len(covers):
            self._stage.set_framing(covers[at])

    def _apply_drag(self, pos: QPointF) -> None:
        layout = self._stage._layout
        if layout is None or self._drag_edge is None:
            return
        axis = layout["axis"]
        v = pos.x() if axis == "x" else pos.y()
        lo, hi = self._stage._crop_span()
        new_lo = min(v, hi) if self._drag_edge == "lo" else lo
        new_hi = max(v, lo) if self._drag_edge == "hi" else hi
        tag = figure.nearest_box(layout["boxes"], axis, new_lo, new_hi)
        if tag:
            self._stage.set_framing(tag)

    def paintEvent(self, _event) -> None:
        stage = self._stage
        t = theme.tokens()
        is_dark = theme.current() == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 살짝 들어간 뷰포트 바탕(다른 UI 영역과 시각 구분)
        rect = QRectF(0.5, 0.5, CROP_W - 1.0, CROP_H - 1.0)
        painter.setBrush(QColor(t["bg"]))
        border_color = t["accent"] if self.hasFocus() else t["border"]
        painter.setPen(QPen(QColor(border_color), 1.2 if self.hasFocus() else 1.0))
        painter.drawRoundedRect(rect, 6.0, 6.0)

        render = stage._compute_figure()
        if render is None:
            painter.end()
            return

        # 1) 3D 목각 인형 (먼 쪽부터)
        bone_base = QColor(t["muted"] if is_dark else t["fg"])
        for item in render["items"]:
            kind = item["kind"]
            if kind == "bone":
                c = QColor(bone_base)
                c.setAlphaF(item["opacity"] * (0.92 if is_dark else 0.72))
                pen = QPen(c, 4.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.drawLine(QPointF(*item["a"]), QPointF(*item["b"]))
            elif kind == "head":
                cx, cy = item["center"]
                r = item["r"]
                if item["back"]:
                    painter.setBrush(_alpha(t["muted"], 0.55))
                else:
                    painter.setBrush(QColor(t["bg"]))
                painter.setPen(QPen(bone_base, 2.0))
                painter.drawEllipse(QPointF(cx, cy), r, r)
            elif kind == "face":
                for eye in item["eyes"]:
                    if eye["seen"]:
                        if item["closed"]:
                            painter.setPen(QPen(QColor(t["fg"]), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                            painter.drawLine(QPointF(*eye["lid_a"]), QPointF(*eye["lid_b"]))
                        else:
                            painter.setPen(Qt.PenStyle.NoPen)
                            painter.setBrush(QColor(t["accent"] if item["contact"] else t["fg"]))
                            painter.drawEllipse(QPointF(*eye["pupil"]), 1.4, 1.4)
                if item["ray"] is not None:
                    ray_pen = QPen(QColor(t["accent"]), 1.2, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap)
                    ray_pen.setDashPattern([2.2, 2.2])
                    painter.setPen(ray_pen)
                    painter.drawLine(QPointF(*item["ray"][0]), QPointF(*item["ray"][1]))

        # 2) 크롭 틀 밖 어둡게/흐리게 덮기
        layout = render["layout"]
        boxes = layout["boxes"]
        axis = layout["axis"]
        full = layout["full"]
        framing = stage.state["framing"]
        picked_frame = framing if (framing and boxes.get(framing)) else ""
        prompt_frame = stage.prompt_framing()
        shown = picked_frame or prompt_frame
        frame = _pad_box(boxes[shown], CROP_PAD) if (shown and boxes.get(shown)) else None

        if frame is not None:
            dim_path = QPainterPath()
            dim_path.setFillRule(Qt.FillRule.OddEvenFill)
            dim_path.addRoundedRect(QRectF(1.0, 1.0, CROP_W - 2.0, CROP_H - 2.0), 5.0, 5.0)
            dim_path.addRoundedRect(QRectF(frame[0], frame[1], frame[2] - frame[0], frame[3] - frame[1]), 2.5, 2.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_alpha(t["bg"], 0.72 if is_dark else 0.68))
            painter.drawPath(dim_path)

        # 3) 프롬프트 원래 크롭(덮어쓰기 중일 때 점선 힌트)
        if picked_frame and prompt_frame and prompt_frame != picked_frame and boxes.get(prompt_frame):
            gb = _pad_box(boxes[prompt_frame], CROP_PAD - 1.0)
            gpen = QPen(QColor(t["muted"]), 1.0, Qt.PenStyle.DashLine)
            gpen.setDashPattern([2.0, 2.0])
            painter.setPen(gpen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(gb[0], gb[1], gb[2] - gb[0], gb[3] - gb[1]), 2.0, 2.0)

        # 4) 현재 크롭 틀
        edge = frame if frame is not None else _pad_box(full, CROP_PAD)
        if frame is not None:
            if picked_frame:
                fpen = QPen(QColor(t["accent"]), 1.8)
            else:
                fpen = QPen(QColor(t["muted"]), 1.5, Qt.PenStyle.DashLine)
                fpen.setDashPattern([4.0, 3.0])
            painter.setPen(fpen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(edge[0], edge[1], edge[2] - edge[0], edge[3] - edge[1]), 2.5, 2.5)

        # 5) 손잡이 (끌 축의 양 끝)
        cx = (edge[0] + edge[2]) / 2.0
        cy = (edge[1] + edge[3]) / 2.0
        spots = ((edge[0], cy), (edge[2], cy)) if axis == "x" else ((cx, edge[1]), (cx, edge[3]))
        hw, hh = (6.5, 22.0) if axis == "x" else (22.0, 6.5)
        h_alpha = 1.0 if (frame is not None or self._hovered or self.hasFocus() or self._drag_edge) else 0.35
        h_color = _alpha(t["accent"] if picked_frame else t["muted"], h_alpha)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(h_color)
        for sx, sy in spots:
            painter.drawRoundedRect(QRectF(sx - hw / 2.0, sy - hh / 2.0, hw, hh), 3.0, 3.0)

        self.setCursor(Qt.CursorShape.SizeHorCursor if axis == "x" else Qt.CursorShape.SizeVerCursor)
        painter.end()


class _DirectionDial(QWidget):
    """위에서 내려다본 원형 방향 다이얼(아래=정면, 좌우 대칭)."""

    def __init__(self, stage: QuickStage) -> None:
        super().__init__(stage)
        self._stage = stage
        self._dragging = False
        self._hover_tag: Optional[str] = None
        self._hover_center = False
        self.setFixedSize(DIR_W, DIR_H)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("방향")
        self.setToolTip("끌거나 눌러 카메라 방향을 고릅니다(아래가 정면, 좌우 대칭).\n"
                        "Ctrl/Shift+클릭: 방향 추가·해제 · 가운데 클릭/Delete: 방향 비우기")

    def _angle_and_dist(self, pos: QPointF) -> Tuple[float, float]:
        dx = pos.x() - DIR_CX
        dy = pos.y() - DIR_CY
        return math.degrees(math.atan2(dx, dy)), math.hypot(dx, dy)

    def leaveEvent(self, event) -> None:
        if self._hover_tag is not None or self._hover_center:
            self._hover_tag = None
            self._hover_center = False
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        angle, dist = self._angle_and_dist(event.position())
        if dist <= DIR_R0:
            self._stage.set_zone("direction", None)
            return
        if abs(angle) > 1.0:
            self._stage.side = 1 if angle >= 0 else -1
        mods = event.modifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            tag = figure.dial_zone(self._stage.dial["direction"], angle, mirrored=True)
            if tag:
                self._stage.set_zone("direction", tag, add=True)
            return
        self._dragging = True
        self._stage._drag_dir = angle
        self._stage.set_zone("direction", figure.dial_zone(self._stage.dial["direction"], angle, mirrored=True))
        self._stage.repaint_all()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        angle, dist = self._angle_and_dist(event.position())
        if self._dragging:
            if abs(angle) > 1.0:
                self._stage.side = 1 if angle >= 0 else -1
            self._stage._drag_dir = angle
            self._stage.set_zone("direction", figure.dial_zone(self._stage.dial["direction"], angle, mirrored=True))
            self._stage.repaint_all()
            return
        center = dist <= DIR_R0
        tag = None if center else figure.dial_zone(self._stage.dial["direction"], angle, mirrored=True)
        if tag != self._hover_tag or center != self._hover_center:
            self._hover_tag = tag
            self._hover_center = center
            self.update()
            if center:
                QToolTip.showText(event.globalPosition().toPoint(), "가운데 클릭: 방향 태그 비우기", self)
            elif tag:
                QToolTip.showText(event.globalPosition().toPoint(), tag, self)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._stage._drag_dir = None
            self._stage.repaint_all()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._stage._drag_dir = None
            self._stage.set_zone("direction", None)
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._stage.set_zone("direction", None)
            return
        tags = self._stage.axis_tags["direction"]
        if not tags:
            super().keyPressEvent(event)
            return
        step = {
            Qt.Key.Key_Up: -1, Qt.Key.Key_Left: -1,
            Qt.Key.Key_Down: 1, Qt.Key.Key_Right: 1,
        }.get(key)
        if step is None and key not in (Qt.Key.Key_Home, Qt.Key.Key_End):
            super().keyPressEvent(event)
            return
        base = self._stage.view_base()
        now = next((i for i, tag in enumerate(tags) if tag in base), -1)
        if key == Qt.Key.Key_Home:
            at = 0
        elif key == Qt.Key.Key_End:
            at = len(tags) - 1
        else:
            at = 0 if now < 0 else now + step
        if 0 <= at < len(tags):
            self._stage.set_zone("direction", tags[at])

    def paintEvent(self, _event) -> None:
        stage = self._stage
        t = theme.tokens()
        is_dark = theme.current() == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self.hasFocus():
            painter.setPen(QPen(QColor(t["accent"]), 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(0.5, 0.5, DIR_W - 1.0, DIR_H - 1.0), 6.0, 6.0)

        # 바깥 카메라 궤도 트랙
        painter.setPen(QPen(_alpha(t["border"], 0.9), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(DIR_CX, DIR_CY), DIR_CAM, DIR_CAM)

        view = stage.state["view"]
        picked = bool(view)
        tags = view if picked else stage.prompt_view()
        prompt_tags = stage.prompt_view()

        for zone in stage.dial["direction"]:
            tag = zone["tag"]
            z_from, z_to = float(zone["from"]), float(zone["to"])
            if z_from == 0.0:
                spans = [(-z_to, z_to)]
            elif z_to == 180.0:
                spans = [(z_from, 360.0 - z_from)]
            else:
                spans = [(z_from, z_to), (-z_to, -z_from)]
            is_on = tag in tags and picked
            is_det = tag in tags and not picked
            is_prompt = picked and tag in prompt_tags and tag not in tags
            is_hover = self._hover_tag == tag and not is_on

            if is_on:
                fill = _alpha(t["accent"], 0.42 if is_dark else 0.28)
                pen = QPen(QColor(t["accent"]), 1.1)
            elif is_det:
                fill = _alpha(t["muted"], 0.20)
                pen = QPen(QColor(t["muted"]), 1.0, Qt.PenStyle.DashLine)
                pen.setDashPattern([3.0, 2.0])
            elif is_prompt:
                fill = _alpha(t["accent"], 0.12) if is_hover else QColor(Qt.GlobalColor.transparent)
                pen = QPen(QColor(t["muted"]), 1.0, Qt.PenStyle.DashLine)
                pen.setDashPattern([2.0, 2.0])
            else:
                fill = _alpha(t["accent"], 0.14) if is_hover else QColor(Qt.GlobalColor.transparent)
                pen = QPen(QColor(t["border"]), 0.9)

            painter.setBrush(fill)
            painter.setPen(pen)
            for a0, a1 in spans:
                painter.drawPath(_sector_path(DIR_CX, DIR_CY, DIR_R0, DIR_R1, a0, a1))

        # 가운데 피사체 아이콘(머리 + 앞쪽 화살표)
        subj_pen = QPen(QColor(t["accent"] if self._hover_center else t["muted"]), 1.6,
                        Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(subj_pen)
        painter.setBrush(_alpha(t["accent"], 0.12) if self._hover_center else QColor(t["bg"]))
        painter.drawEllipse(QPointF(DIR_CX, DIR_CY), 6.0, 6.0)
        nose = QPainterPath()
        nose.moveTo(DIR_CX - 3.0, DIR_CY + 5.2)
        nose.lineTo(DIR_CX, DIR_CY + 9.2)
        nose.lineTo(DIR_CX + 3.0, DIR_CY + 5.2)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(nose)

        # 카메라 점
        dir_zones = [z for z in stage.dial["direction"] if z["tag"] in tags]
        if stage._drag_dir is not None:
            angles = [stage._drag_dir]
            solid = True
        else:
            angles = [float(z["at"]) * (stage.side if float(z["at"]) % 180.0 else 1.0) for z in dir_zones]
            solid = picked

        for a in angles:
            cx, cy = _polar(DIR_CX, DIR_CY, DIR_CAM, a)
            if solid:
                painter.setBrush(QColor(t["accent"]))
                painter.setPen(QPen(QColor(t["surface"]), 1.2))
            else:
                painter.setBrush(QColor(t["bg"]))
                cpen = QPen(QColor(t["muted"]), 1.5, Qt.PenStyle.DashLine)
                cpen.setDashPattern([2.0, 2.0])
                painter.setPen(cpen)
            painter.drawEllipse(QPointF(cx, cy), 4.6, 4.6)

        painter.end()


class _HeightDial(QWidget):
    """옆에서 본 반원 높이 다이얼(위=from above, 가운데=수평, 아래=from below)."""

    def __init__(self, stage: QuickStage) -> None:
        super().__init__(stage)
        self._stage = stage
        self._dragging = False
        self._hover_idx: Optional[int] = None
        self.setFixedSize(HEIGHT_W, HEIGHT_H)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("높이")
        self.setToolTip("끌거나 눌러 카메라 높이를 고릅니다.\n가운데는 수평(높이 태그 없음)입니다.")

    def _elevation(self, pos: QPointF) -> float:
        angle = math.degrees(math.atan2(-(pos.y() - HEIGHT_CY), pos.x() - HEIGHT_CX))
        return max(-90.0, min(90.0, angle))

    def _step_index_at(self, pos: QPointF) -> Optional[int]:
        dx = pos.x() - HEIGHT_CX
        dy = pos.y() - HEIGHT_CY
        dist = math.hypot(dx, dy)
        if dx < -2.0 or dist < HEIGHT_R0 * 0.6 or dist > HEIGHT_CAM + 8.0:
            return None
        e = self._elevation(pos)
        for i, zone in enumerate(self._stage.height_steps):
            if float(zone["from"]) <= e <= float(zone["to"]):
                return i
        return None

    def leaveEvent(self, event) -> None:
        if self._hover_idx is not None:
            self._hover_idx = None
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        e = self._elevation(event.position())
        self._dragging = True
        self._stage._drag_height = e
        self._stage.set_zone("height", figure.dial_zone(self._stage.dial["height"], e))
        self._stage.repaint_all()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            e = self._elevation(event.position())
            self._stage._drag_height = e
            self._stage.set_zone("height", figure.dial_zone(self._stage.dial["height"], e))
            self._stage.repaint_all()
            return
        idx = self._step_index_at(event.position())
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()
            if idx is not None:
                tag = self._stage.height_steps[idx]["tag"]
                QToolTip.showText(event.globalPosition().toPoint(), tag or "수평 (높이 태그 없음)", self)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._stage._drag_height = None
            self._stage.repaint_all()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._stage._drag_height = None
            self._stage.set_zone("height", None)
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._stage.set_zone("height", None)
            return
        steps = self._stage.height_steps
        if not steps:
            super().keyPressEvent(event)
            return
        step = {
            Qt.Key.Key_Up: -1, Qt.Key.Key_Left: -1,
            Qt.Key.Key_Down: 1, Qt.Key.Key_Right: 1,
        }.get(key)
        if step is None and key not in (Qt.Key.Key_Home, Qt.Key.Key_End):
            super().keyPressEvent(event)
            return
        base = self._stage.view_base()
        now = next((i for i, z in enumerate(steps) if z["tag"] and z["tag"] in base), -1)
        level = next((i for i, z in enumerate(steps) if not z["tag"]), 0)
        cur = level if now < 0 else now
        if key == Qt.Key.Key_Home:
            at = len(steps) - 1
        elif key == Qt.Key.Key_End:
            at = 0
        else:
            at = cur - step
        if 0 <= at < len(steps):
            self._stage.set_zone("height", steps[at]["tag"])

    def paintEvent(self, _event) -> None:
        stage = self._stage
        t = theme.tokens()
        is_dark = theme.current() == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self.hasFocus():
            painter.setPen(QPen(QColor(t["accent"]), 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(0.5, 0.5, HEIGHT_W - 1.0, HEIGHT_H - 1.0), 6.0, 6.0)

        view = stage.state["view"]
        picked = bool(view)
        tags = view if picked else stage.prompt_view()
        prompt_tags = stage.prompt_view()
        height_tags = set(stage.axis_tags["height"])

        for i, zone in enumerate(stage.height_steps):
            tag = zone["tag"]
            on = (tag in tags) if tag else not any(ht in tags for ht in height_tags)
            is_on = on and picked
            is_det = on and not picked
            is_prompt = picked and bool(tag) and tag in prompt_tags and tag not in tags
            is_hover = self._hover_idx == i and not is_on

            if is_on:
                fill = _alpha(t["accent"], 0.42 if is_dark else 0.28)
                pen = QPen(QColor(t["accent"]), 1.1)
            elif is_det:
                fill = _alpha(t["muted"], 0.20)
                pen = QPen(QColor(t["muted"]), 1.0, Qt.PenStyle.DashLine)
                pen.setDashPattern([3.0, 2.0])
            elif is_prompt:
                fill = _alpha(t["accent"], 0.12) if is_hover else QColor(Qt.GlobalColor.transparent)
                pen = QPen(QColor(t["muted"]), 1.0, Qt.PenStyle.DashLine)
                pen.setDashPattern([2.0, 2.0])
            else:
                fill = _alpha(t["accent"], 0.14) if is_hover else QColor(Qt.GlobalColor.transparent)
                pen = QPen(QColor(t["border"]), 0.9)

            painter.setBrush(fill)
            painter.setPen(pen)
            painter.drawPath(_sector_path(HEIGHT_CX, HEIGHT_CY, HEIGHT_R0, HEIGHT_R1,
                                          90.0 + float(zone["from"]), 90.0 + float(zone["to"])))

        # 옆에서 본 피사체 아이콘(머리 + 선 몸통)
        painter.setPen(QPen(QColor(t["muted"]), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(QColor(t["bg"]))
        painter.drawEllipse(QPointF(HEIGHT_CX, HEIGHT_CY - 7.0), 3.0, 3.0)
        painter.drawLine(QPointF(HEIGHT_CX, HEIGHT_CY - 4.0), QPointF(HEIGHT_CX, HEIGHT_CY + 10.0))

        # 카메라 점
        h_zone = next((z for z in stage.dial["height"] if z["tag"] in tags), None)
        elev = stage._drag_height if stage._drag_height is not None else (float(h_zone["at"]) if h_zone else 0.0)
        hx, hy = _polar(HEIGHT_CX, HEIGHT_CY, HEIGHT_CAM, 90.0 + elev)
        if picked or stage._drag_height is not None:
            painter.setBrush(QColor(t["accent"]))
            painter.setPen(QPen(QColor(t["surface"]), 1.2))
        else:
            painter.setBrush(QColor(t["bg"]))
            cpen = QPen(QColor(t["muted"]), 1.5, Qt.PenStyle.DashLine)
            cpen.setDashPattern([2.0, 2.0])
            painter.setPen(cpen)
        painter.drawEllipse(QPointF(hx, hy), 4.6, 4.6)

        painter.end()


class QuickStage(QWidget):
    """크롭 틀(3D 인형) + 방향·높이 다이얼 복합 위젯."""

    framing_changed = Signal(str)
    view_changed = Signal(list)

    def __init__(self, palette: Mapping[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.palette = palette
        self.frames: Dict[str, Sequence[float]] = dict(palette.get("framing_frame") or {})
        raw_dial = palette.get("view_dial") or {}
        self.dial: Dict[str, List[Dict[str, Any]]] = {
            axis: sorted((dict(z) for z in (raw_dial.get(axis) or ())), key=lambda z: float(z["from"]))
            for axis in figure.AXES
        }
        self.axis_tags: Dict[str, List[str]] = {
            axis: [str(z["tag"]) for z in self.dial[axis]] for axis in figure.AXES
        }
        self.covers = figure.stage_covers(palette)
        self.height_steps = self._build_height_steps()
        self.state: Dict[str, Any] = {
            "framing": "", "view": [], "pose": [], "gaze": [],
            "present": set(), "lifted": False,
        }
        self.side: int = 1
        self._drag_dir: Optional[float] = None
        self._drag_height: Optional[float] = None
        self._layout: Optional[Dict[str, Any]] = None
        self._build()
        self.repaint_all()

    def _build_height_steps(self) -> List[Dict[str, Any]]:
        steps: List[Dict[str, Any]] = []
        cur = -90.0
        for zone in self.dial["height"]:
            z_from, z_to = float(zone["from"]), float(zone["to"])
            if z_from > cur:
                steps.append({"tag": None, "from": cur, "to": z_from})
            steps.append(zone)
            cur = max(cur, z_to)
        if cur < 90.0:
            steps.append({"tag": None, "from": cur, "to": 90.0})
        return steps

    def _build(self) -> None:
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(theme.SPACE[2])

        # 왼쪽 열: 크롭
        crop_col = QVBoxLayout()
        crop_col.setContentsMargins(0, 0, 0, 0)
        crop_col.setSpacing(4)
        crop_head = QHBoxLayout()
        crop_head.setContentsMargins(0, 0, 0, 0)
        crop_head.setSpacing(4)
        crop_head.addStretch(1)
        crop_head.addWidget(theme.caption("크롭", "small"))
        self.crop_auto = QPushButton("자동")
        self.crop_auto.setProperty("chip", True)
        self.crop_auto.setProperty("mini", True)
        self.crop_auto.setCheckable(True)
        self.crop_auto.setChecked(True)
        self.crop_auto.setToolTip("크롭 덮어쓰기 해제 (프롬프트 그대로)")
        self.crop_auto.clicked.connect(lambda: self.set_framing(""))
        crop_head.addWidget(self.crop_auto)
        crop_head.addStretch(1)
        crop_col.addLayout(crop_head)

        self.crop_canvas = _CropCanvas(self)
        crop_col.addWidget(self.crop_canvas, 0, Qt.AlignmentFlag.AlignHCenter)

        self.crop_read = theme.caption("자동", "stageRead")
        self.crop_read.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.crop_read.setFixedWidth(104)
        self.crop_read.setWordWrap(True)
        self.crop_read.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        crop_col.addWidget(self.crop_read, 0, Qt.AlignmentFlag.AlignHCenter)
        crop_col.addStretch(1)
        root.addLayout(crop_col)

        # 오른쪽 열: 방향 · 높이 다이얼
        dial_col = QVBoxLayout()
        dial_col.setContentsMargins(0, 0, 0, 0)
        dial_col.setSpacing(4)
        dial_title = theme.caption("방향 · 높이", "small")
        dial_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dial_title.setMinimumHeight(20)
        dial_col.addWidget(dial_title)

        dial_row = QHBoxLayout()
        dial_row.setContentsMargins(0, 0, 0, 0)
        dial_row.setSpacing(4)
        self.dir_dial = _DirectionDial(self)
        self.height_dial = _HeightDial(self)
        dial_row.addWidget(self.dir_dial)
        dial_row.addWidget(self.height_dial)
        dial_col.addLayout(dial_row)

        self.dir_read = theme.caption("자동", "stageRead")
        self.dir_read.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dir_read.setFixedWidth(144)
        self.dir_read.setWordWrap(True)
        self.dir_read.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        self.height_read = theme.caption("자동", "stageRead")
        self.height_read.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.height_read.setFixedWidth(144)
        self.height_read.setWordWrap(True)
        self.height_read.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        dial_col.addWidget(self.dir_read, 0, Qt.AlignmentFlag.AlignHCenter)
        dial_col.addWidget(self.height_read, 0, Qt.AlignmentFlag.AlignHCenter)
        dial_col.addStretch(1)
        root.addLayout(dial_col)

    # ─── 상태 ─────────────────────────────────────────────────────

    def set_state(
        self,
        *,
        framing: str = "",
        view: Sequence[str] = (),
        pose: Sequence[str] = (),
        gaze: Sequence[str] = (),
        present: Optional[Set[str]] = None,
        lifted: bool = False,
    ) -> None:
        self.state = {
            "framing": framing,
            "view": list(view),
            "pose": list(pose),
            "gaze": list(gaze),
            "present": set(present) if present is not None else set(),
            "lifted": bool(lifted),
        }
        self.repaint_all()

    def prompt_framing(self) -> str:
        present = self.state["present"]
        return next((tag for tag in self.covers["framing"] if tag in present), "")

    def prompt_tags(self, group: str) -> List[str]:
        present = self.state["present"]
        return [tag for tag in (self.palette.get("quick", {}).get(group) or ()) if tag in present]

    def prompt_view(self) -> List[str]:
        return self.prompt_tags("view")

    def view_base(self) -> List[str]:
        return list(self.state["view"]) if self.state["view"] else self.prompt_view()

    def set_framing(self, tag: str) -> None:
        if tag != self.state["framing"]:
            self.state["framing"] = tag
            self.framing_changed.emit(tag)
            self.repaint_all()
        else:
            self._sync_reads()

    def set_zone(self, axis: str, tag: Optional[str], add: bool = False) -> None:
        nxt = figure.view_with_zone(
            self.palette, self.view_base(), self.axis_tags[axis], tag,
            add=add, lifted=self.state["lifted"],
        )
        if nxt != self.state["view"]:
            self.state["view"] = nxt
            self.view_changed.emit(nxt)
            self.repaint_all()

    # ─── 계산 & 그리기 ────────────────────────────────────────────

    def _camera(self, view_tags: Sequence[str]) -> Dict[str, float]:
        cam = figure.camera_from(view_tags, self.dial, self.side)
        if self._drag_dir is not None:
            cam["azimuth"] = self._drag_dir
        if self._drag_height is not None:
            cam["elevation"] = self._drag_height
        return cam

    def _has_look(self) -> bool:
        tags = self.state["gaze"] if self.state["gaze"] else self.prompt_tags("gaze")
        return any(t.startswith("looking") or t == "sideways glance" for t in tags)

    def _compute_figure(self) -> Optional[Dict[str, Any]]:
        view_tags = self.state["view"] if self.state["view"] else self.prompt_view()
        pose_tags = self.state["pose"] if self.state["pose"] else self.prompt_tags("pose")
        gaze_tags = self.state["gaze"] if self.state["gaze"] else self.prompt_tags("gaze")

        posture, _ = figure.resolve_pose(pose_tags)
        cam = figure.posture_camera(self._camera(view_tags), posture)
        has_dir = any(t in self.axis_tags["direction"] for t in view_tags) or self._drag_dir is not None
        if not has_dir and "facing away" in gaze_tags:
            cam["azimuth"] = 180.0

        joints = figure.posed_joints(pose_tags)
        look = figure.gaze_from(gaze_tags, joints, cam)
        proj = figure.projector(cam)
        samples = [{**s, "s": proj(s["p"])} for s in figure.body_samples(joints)]
        head_s = proj(joints["head"])
        full = figure.frame_box(samples, (0.0, 1.0), head_s, figure.HEAD_R)
        if full is None:
            return None

        fw = max(1e-6, full[2] - full[0])
        fh = max(1e-6, full[3] - full[1])
        scale = min(CROP_SCALE, CROP_FIT_W / fw, CROP_FIT_H / fh)
        ox = CROP_W / 2.0 - ((full[0] + full[2]) / 2.0) * scale
        oy = CROP_H / 2.0 - ((full[1] + full[3]) / 2.0) * scale

        def to_px(pt: Sequence[float]) -> Tuple[float, float]:
            return ox + pt[0] * scale, oy + pt[1] * scale

        def px_box(box: Optional[figure.Box]) -> Optional[figure.Box]:
            if box is None:
                return None
            x0, y0 = to_px((box[0], box[1]))
            x1, y1 = to_px((box[2], box[3]))
            return (x0, y0, x1, y1)

        def depth_opacity(d: float) -> float:
            return 0.4 + 0.45 * min(1.0, max(0.0, (d + 0.35) / 0.7))

        items: List[Dict[str, Any]] = []
        for a, b in figure.BONES:
            sa, sb = proj(joints[a]), proj(joints[b])
            items.append({
                "kind": "bone", "depth": (sa[2] + sb[2]) / 2.0,
                "a": to_px(sa), "b": to_px(sb), "opacity": depth_opacity((sa[2] + sb[2]) / 2.0),
            })
        neck_s = proj(joints["neck"])
        items.append({
            "kind": "bone", "depth": (neck_s[2] + head_s[2]) / 2.0,
            "a": to_px(neck_s), "b": to_px(head_s), "opacity": depth_opacity((neck_s[2] + head_s[2]) / 2.0),
        })

        # 얼굴·눈·시선 선 계산
        to_cam, _, _ = figure.camera_basis(cam)
        hd = look["head"]
        up0 = (joints["head"][0] - joints["neck"][0],
               joints["head"][1] - joints["neck"][1],
               joints["head"][2] - joints["neck"][2])
        k = up0[0] * hd[0] + up0[1] * hd[1] + up0[2] * hd[2]
        up_raw = (up0[0] - hd[0] * k, up0[1] - hd[1] * k, up0[2] - hd[2] * k)
        n = math.sqrt(up_raw[0] ** 2 + up_raw[1] ** 2 + up_raw[2] ** 2) or 1.0
        up_h = (up_raw[0] / n, up_raw[1] / n, up_raw[2] / n)
        right_h = (
            up_h[1] * hd[2] - up_h[2] * hd[1],
            up_h[2] * hd[0] - up_h[0] * hd[2],
            up_h[0] * hd[1] - up_h[1] * hd[0],
        )

        def at(a_k: float, b_k: float, c_k: float) -> figure.Vec3:
            jh = joints["head"]
            r = figure.HEAD_R
            return (
                jh[0] + r * (a_k * hd[0] + b_k * right_h[0] + c_k * up_h[0]),
                jh[1] + r * (a_k * hd[1] + b_k * right_h[1] + c_k * up_h[1]),
                jh[2] + r * (a_k * hd[2] + b_k * right_h[2] + c_k * up_h[2]),
            )

        facing = hd[0] * to_cam[0] + hd[1] * to_cam[1] + hd[2] * to_cam[2]
        head_r = figure.HEAD_R * scale
        eyes_info = []
        for side_k in (-1.0, 1.0):
            eye = at(0.8, 0.38 * side_k, 0.12)
            dvec = (eye[0] - joints["head"][0], eye[1] - joints["head"][1], eye[2] - joints["head"][2])
            seen = (dvec[0] * to_cam[0] + dvec[1] * to_cam[1] + dvec[2] * to_cam[2]) / figure.HEAD_R > 0.15
            ey_dir = look["eyes"]
            pupil = to_px(proj((
                eye[0] + figure.HEAD_R * 0.18 * ey_dir[0],
                eye[1] + figure.HEAD_R * 0.18 * ey_dir[1],
                eye[2] + figure.HEAD_R * 0.18 * ey_dir[2],
            )))
            lid_a = to_px(proj((
                eye[0] - figure.HEAD_R * 0.16 * right_h[0],
                eye[1] - figure.HEAD_R * 0.16 * right_h[1],
                eye[2] - figure.HEAD_R * 0.16 * right_h[2],
            )))
            lid_b = to_px(proj((
                eye[0] + figure.HEAD_R * 0.16 * right_h[0],
                eye[1] + figure.HEAD_R * 0.16 * right_h[1],
                eye[2] + figure.HEAD_R * 0.16 * right_h[2],
            )))
            eyes_info.append({"seen": seen, "pupil": pupil, "lid_a": lid_a, "lid_b": lid_b})

        ray_src = (
            joints["head"][0] + figure.HEAD_R * hd[0],
            joints["head"][1] + figure.HEAD_R * hd[1],
            joints["head"][2] + figure.HEAD_R * hd[2],
        )
        ray_dst = (
            ray_src[0] + 0.2 * look["eyes"][0],
            ray_src[1] + 0.2 * look["eyes"][1],
            ray_src[2] + 0.2 * look["eyes"][2],
        )
        fp, tp = to_px(proj(ray_src)), to_px(proj(ray_dst))
        show_ray = (not look["closed"]) and self._has_look() and math.hypot(tp[0] - fp[0], tp[1] - fp[1]) > head_r * 0.9

        items.append({"kind": "head", "depth": head_s[2] + 0.02, "center": to_px(head_s), "r": head_r, "back": facing < -0.25})
        items.append({
            "kind": "face", "depth": head_s[2] + 0.03,
            "eyes": eyes_info, "closed": look["closed"], "contact": look["contact"],
            "ray": (fp, tp) if show_ray else None,
        })
        items.sort(key=lambda it: it["depth"])

        boxes = {tag: px_box(figure.frame_box(samples, self.frames[tag], head_s, figure.HEAD_R))
                 for tag in self.covers["framing"]}
        self._layout = {"axis": figure.frame_axis(full), "boxes": boxes, "full": px_box(full)}
        return {"items": items, "layout": self._layout}

    def _crop_span(self) -> Tuple[float, float]:
        layout = self._layout
        assert layout is not None
        boxes = layout["boxes"]
        box = boxes.get(self.state["framing"]) or boxes.get(self.prompt_framing()) or layout["full"]
        return (box[0], box[2]) if layout["axis"] == "x" else (box[1], box[3])

    def _set_read(self, label: QLabel, text: str, active: bool) -> None:
        label.setText(text)
        if label.property("active") != active:
            label.setProperty("active", active)
            theme.repolish(label)

    def _sync_reads(self) -> None:
        framing = self.state["framing"]
        prompt_frame = self.prompt_framing()
        picked_frame = framing if (framing and framing in self.frames) else ""
        self.crop_auto.setChecked(not framing)
        self._set_read(self.crop_read, picked_frame or (prompt_frame if prompt_frame else "자동"), bool(picked_frame))

        view = self.state["view"]
        picked = bool(view)
        tags = view if picked else self.prompt_view()
        dir_zones = [z for z in self.dial["direction"] if z["tag"] in tags]
        h_zone = next((z for z in self.dial["height"] if z["tag"] in tags), None)
        dir_text = " + ".join(str(z["tag"]) for z in dir_zones)
        self._set_read(self.dir_read, dir_text or ("방향 태그 없음" if picked else "자동"), picked)
        self._set_read(self.height_read, str(h_zone["tag"]) if h_zone else ("수평" if (picked or tags) else "자동"), picked)

    def repaint_all(self) -> None:
        self._compute_figure()
        self._sync_reads()
        self.crop_canvas.update()
        self.dir_dial.update()
        self.height_dial.update()
