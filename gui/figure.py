"""퀵 세팅 그림의 3D 목각 인형·카메라·다이얼 계산(Qt 의존 없음).

확장(`extension/editor/figure.js` · `stage.js`의 순수 계산 부분)과 동일한 좌표계·관절·투영 규칙을 따른다.
좌표: 키 1 인 사람, 발바닥 y=0. x 는 정면 카메라에서 본 오른쪽, y 위, z 앞(정면 카메라 쪽).
관절마다 '선 자세에서 정수리부터 잰 키의 비율'(FRACTION)이 정해져 있어, 크롭 태그의 범위(palette.framing_frame)를
어떤 자세에서든 몸의 같은 부위로 옮길 수 있다.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import bmk_tag_organizer_core as core

Vec3 = Tuple[float, float, float]
Box = Tuple[float, float, float, float]

HEAD_R = 0.065

FRACTION: Dict[str, float] = {
    "head": 0.065, "neck": 0.16, "pelvis": 0.48,
    "ls": 0.19, "rs": 0.19, "le": 0.36, "re": 0.36, "lh": 0.52, "rh": 0.52,
    "lhip": 0.5, "rhip": 0.5, "lk": 0.73, "rk": 0.73, "lf": 0.98, "rf": 0.98,
}

BONES: Tuple[Tuple[str, str], ...] = (
    ("neck", "pelvis"), ("ls", "neck"), ("neck", "rs"),
    ("ls", "le"), ("le", "lh"), ("rs", "re"), ("re", "rh"),
    ("lhip", "rhip"), ("lhip", "lk"), ("lk", "lf"), ("rhip", "rk"), ("rk", "rf"),
)

AXES: Tuple[str, str] = ("direction", "height")

# ─── 벡터 ─────────────────────────────────────────────────────────


def _add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mul(a: Vec3, k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _unit(a: Vec3) -> Vec3:
    n = math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])
    return _mul(a, 1.0 / n) if n > 1e-9 else (0.0, 0.0, 1.0)


def _rad(deg: float) -> float:
    return deg * math.pi / 180.0


def _turn_toward(src: Vec3, dst: Vec3, limit_deg: float) -> Vec3:
    """src 를 dst 쪽으로 최대 limit_deg 도까지 돌린 단위 벡터(고개가 몸을 넘어 다 돌지는 않는다)."""
    a = _unit(src)
    b = _unit(dst)
    angle = math.acos(max(-1.0, min(1.0, _dot(a, b))))
    if angle < 1e-6:
        return a
    t = min(1.0, _rad(limit_deg) / angle)
    if angle > math.pi - 1e-3:
        side = _unit(_cross(a, (0.0, 1.0, 0.0)))
    else:
        side = _unit(_sub(b, _mul(a, _dot(a, b))))
    theta = angle * t
    return _unit(_add(_mul(a, math.cos(theta)), _mul(side, math.sin(theta))))


# ─── 자세 ─────────────────────────────────────────────────────────


def _mirror(name: str, x: float, y: float, z: float) -> Dict[str, Vec3]:
    return {f"l{name}": (-x, y, z), f"r{name}": (x, y, z)}


STANDING: Dict[str, Vec3] = {
    "head": (0.0, 0.935, 0.0), "neck": (0.0, 0.84, 0.0), "pelvis": (0.0, 0.52, 0.0),
    **_mirror("s", 0.11, 0.81, 0.0),
    **_mirror("e", 0.135, 0.64, -0.01),
    **_mirror("h", 0.145, 0.48, 0.03),
    **_mirror("hip", 0.06, 0.5, 0.0),
    **_mirror("k", 0.065, 0.27, 0.015),
    **_mirror("f", 0.07, 0.02, 0.04),
}


def _upper(dy: float, dz: float = 0.0) -> Dict[str, Vec3]:
    keys = ("head", "neck", "ls", "rs", "le", "re", "lh", "rh")
    return {k: (STANDING[k][0], STANDING[k][1] - dy, STANDING[k][2] + dz) for k in keys}


def _laid(joints: Mapping[str, Vec3], front: str) -> Dict[str, Vec3]:
    """선 자세 좌표를 누운 자세로 옮긴다: 머리가 -X, 키 방향 -> X."""
    if front == "up":
        return {k: (0.5 - y, 0.07 + z, -x) for k, (x, y, z) in joints.items()}
    if front == "side":
        return {k: (0.5 - y, 0.16 + x, z) for k, (x, y, z) in joints.items()}
    return {k: (0.5 - y, 0.07 - z, x) for k, (x, y, z) in joints.items()}


POSTURES: Dict[str, Dict[str, Vec3]] = {
    "standing": STANDING,
    "standing on one leg": {
        **STANDING,
        "rk": (0.07, 0.36, 0.17), "rf": (0.07, 0.15, 0.1),
        "le": (-0.24, 0.74, 0.0), "lh": (-0.36, 0.78, 0.0),
        "re": (0.24, 0.74, 0.0), "rh": (0.36, 0.78, 0.0),
    },
    "contrapposto": {
        **STANDING,
        "head": (-0.01, 0.935, 0.0), "pelvis": (-0.01, 0.51, 0.0),
        "ls": (-0.11, 0.8, 0.0), "rs": (0.11, 0.825, 0.0),
        "lhip": (-0.06, 0.51, 0.0), "rhip": (0.065, 0.48, 0.0),
        "lk": (-0.055, 0.27, 0.0), "lf": (-0.045, 0.02, 0.02),
        "rk": (0.09, 0.25, 0.05), "rf": (0.13, 0.03, 0.06),
        "re": (0.2, 0.67, -0.03), "rh": (0.09, 0.53, 0.02),
    },
    "sitting": {
        **_upper(0.22, -0.03), "pelvis": (0.0, 0.3, -0.02),
        **_mirror("hip", 0.06, 0.29, 0.0), **_mirror("k", 0.07, 0.3, 0.24),
        **_mirror("f", 0.07, 0.02, 0.24), **_mirror("e", 0.14, 0.43, 0.02),
        **_mirror("h", 0.1, 0.32, 0.14),
    },
    "wariza": {
        **_upper(0.46), "pelvis": (0.0, 0.06, 0.0),
        **_mirror("hip", 0.06, 0.05, 0.0), **_mirror("k", 0.05, 0.03, 0.2),
        **_mirror("f", 0.2, 0.02, -0.02), **_mirror("e", 0.13, 0.2, 0.06),
        **_mirror("h", 0.08, 0.06, 0.14),
    },
    "seiza": {
        **_upper(0.38, -0.03), "pelvis": (0.0, 0.14, -0.04),
        **_mirror("hip", 0.06, 0.13, -0.03), **_mirror("k", 0.06, 0.03, 0.2),
        **_mirror("f", 0.05, 0.02, -0.08), **_mirror("e", 0.13, 0.28, 0.04),
        **_mirror("h", 0.08, 0.16, 0.15),
    },
    "lying": _laid(STANDING, "up"),
    "on back": _laid({**STANDING, "rk": (0.065, 0.36, 0.2), "rf": (0.07, 0.1, 0.12)}, "up"),
    "on side": _laid({
        **STANDING,
        "lk": (-0.065, 0.27, 0.09), "lf": (-0.07, 0.02, 0.06),
        "rk": (0.065, 0.28, 0.1), "rf": (0.07, 0.03, 0.04),
        "le": (-0.13, 0.97, 0.05), "lh": (-0.05, 0.99, 0.02),
    }, "side"),
    "on stomach": _laid({
        **STANDING,
        "head": (0.0, 0.935, -0.03),
        "le": (-0.13, 0.86, 0.07), "lh": (-0.08, 0.98, 0.07),
        "re": (0.13, 0.86, 0.07), "rh": (0.08, 0.98, 0.07),
        "rf": (0.07, 0.15, -0.2),
    }, "down"),
    "kneeling": {
        **_upper(0.27), "pelvis": (0.0, 0.25, 0.0),
        **_mirror("hip", 0.06, 0.25, 0.0), **_mirror("k", 0.065, 0.03, 0.02),
        **_mirror("f", 0.07, 0.02, -0.22),
    },
    "on one knee": {
        **_upper(0.25), "pelvis": (0.0, 0.27, 0.0),
        "lhip": (-0.06, 0.26, 0.0), "lk": (-0.065, 0.03, -0.02), "lf": (-0.07, 0.02, -0.24),
        "rhip": (0.06, 0.26, 0.0), "rk": (0.07, 0.27, 0.22), "rf": (0.07, 0.02, 0.24),
        "re": (0.15, 0.42, 0.1), "rh": (0.1, 0.3, 0.2),
    },
    "squatting": {
        "head": (0.0, 0.57, 0.06), "neck": (0.0, 0.48, 0.03), "pelvis": (0.0, 0.18, -0.08),
        **_mirror("s", 0.11, 0.46, 0.03), **_mirror("e", 0.14, 0.32, 0.12),
        **_mirror("h", 0.08, 0.26, 0.22), **_mirror("hip", 0.07, 0.18, -0.07),
        **_mirror("k", 0.12, 0.28, 0.14), **_mirror("f", 0.09, 0.02, 0.06),
    },
    "all fours": {
        "head": (0.0, 0.36, 0.24), "neck": (0.0, 0.3, 0.15), "pelvis": (0.0, 0.27, -0.18),
        **_mirror("s", 0.11, 0.3, 0.13), **_mirror("e", 0.11, 0.15, 0.14),
        **_mirror("h", 0.11, 0.01, 0.15), **_mirror("hip", 0.07, 0.27, -0.18),
        **_mirror("k", 0.07, 0.03, -0.16), **_mirror("f", 0.07, 0.02, -0.4),
    },
}

LEANS: Dict[str, float] = {"leaning forward": 30.0, "bent over": 82.0, "leaning back": -20.0}
UPRIGHT = frozenset({
    "standing", "standing on one leg", "contrapposto",
    "sitting", "wariza", "seiza",
    "kneeling", "on one knee", "squatting",
})
LYING = frozenset({"lying", "on back", "on side", "on stomach"})


def resolve_pose(tags: Sequence[str]) -> Tuple[str, float]:
    """포즈 태그들 → (posture, lean). 더 구체적인(뒤쪽) 자세를 쓰고 기울기는 선 자세에만 적용한다."""
    posture = "standing"
    lean = 0.0
    for tag in tags:
        if tag in POSTURES:
            posture = tag
        elif tag in LEANS:
            lean = LEANS[tag]
    return posture, (lean if posture in UPRIGHT else 0.0)


def posed_joints(tags: Sequence[str]) -> Dict[str, Vec3]:
    """포즈 태그들의 3D 관절 좌표."""
    posture, lean = resolve_pose(tags)
    joints = dict(POSTURES[posture])
    if not lean:
        return joints
    pivot = joints["pelvis"]
    t = _rad(lean)
    ct, st = math.cos(t), math.sin(t)
    for k in ("head", "neck", "ls", "rs", "le", "re", "lh", "rh"):
        x, y, z = _sub(joints[k], pivot)
        joints[k] = _add(pivot, (x, y * ct - z * st, y * st + z * ct))
    if lean > 60:
        for s in ("l", "r"):
            joints[f"{s}e"] = _add(joints[f"{s}s"], (0.0, -0.16, 0.02))
            joints[f"{s}h"] = _add(joints[f"{s}s"], (0.0, -0.31, 0.04))
    return joints


# ─── 카메라 ───────────────────────────────────────────────────────


def camera_from(view_tags: Sequence[str], dial: Mapping[str, Any], side: int = 1) -> Dict[str, float]:
    """시점 태그 → {azimuth, elevation, roll}(도)."""
    dirs = [z for z in (dial.get("direction") or ()) if z["tag"] in view_tags]
    height = next((z for z in (dial.get("height") or ()) if z["tag"] in view_tags), None)
    azimuth = sum(float(z["at"]) for z in dirs) / len(dirs) if dirs else 0.0
    az = azimuth * side if (azimuth % 180) else azimuth
    return {
        "azimuth": az,
        "elevation": float(height["at"]) if height else 0.0,
        "roll": 12.0 if "dutch angle" in view_tags else 0.0,
    }


def posture_camera(camera: Mapping[str, float], posture: str) -> Dict[str, float]:
    """누운 자세는 키가 x 축이라 옆 구간 방향을 90° 돌려 옆모습이 되게 한다."""
    az = float(camera["azimuth"])
    if posture not in LYING or abs(abs(az) - 90.0) >= 30.0:
        return dict(camera)
    sign = 1.0 if az >= 0 else -1.0
    return {**camera, "azimuth": az - sign * 90.0}


def camera_basis(camera: Mapping[str, float]) -> Tuple[Vec3, Vec3, Vec3]:
    """(to_camera, right, up) 직교 단위 벡터."""
    a = _rad(float(camera["azimuth"]))
    e = _rad(float(camera["elevation"]))
    to_cam: Vec3 = (math.sin(a) * math.cos(e), math.sin(e), math.cos(a) * math.cos(e))
    ref: Vec3 = (0.0, 0.0, -1.0) if abs(to_cam[1]) > 0.999 else (0.0, 1.0, 0.0)
    right = _unit(_cross(to_cam, ref) if abs(to_cam[1]) > 0.999 else _cross(ref, to_cam))
    return to_cam, right, _cross(to_cam, right)


def projector(camera: Mapping[str, float]) -> Callable[[Vec3], Vec3]:
    """3D 점 → 화면 (x, y(아래로), 깊이(카메라 쪽이 큼))."""
    to_cam, right, up = camera_basis(camera)
    r = _rad(float(camera.get("roll", 0.0)))
    cr, sr = math.cos(r), math.sin(r)

    def project(p: Vec3) -> Vec3:
        x = _dot(p, right)
        y = -_dot(p, up)
        return (x * cr - y * sr, x * sr + y * cr, _dot(p, to_cam))

    return project


# ─── 시선 ─────────────────────────────────────────────────────────

HEAD_TURN = 100.0


def gaze_from(tags: Sequence[str], joints: Mapping[str, Vec3], camera: Mapping[str, float]) -> Dict[str, Any]:
    """시선 태그 → {head, eyes, closed, contact}."""
    to_cam, screen_right, _ = camera_basis(camera)
    body_up = _unit(_sub(joints["neck"], joints["pelvis"]))
    body_right = _unit(_sub(joints["rs"], joints["ls"]))
    forward = _unit(_cross(body_right, body_up))
    head_up = _unit(_sub(joints["head"], joints["neck"]))

    targets: Dict[str, Vec3] = {
        "viewer": to_cam,
        "back": to_cam,
        "to the side": screen_right,
        "glance": screen_right,
        "ahead": forward,
        "up": _add(_mul(forward, math.cos(_rad(50.0))), _mul(head_up, math.sin(_rad(50.0)))),
        "down": _add(_mul(forward, math.cos(_rad(50.0))), _mul(head_up, -math.sin(_rad(50.0)))),
        "afar": _add(_mul(forward, math.cos(_rad(12.0))), _mul(head_up, math.sin(_rad(12.0)))),
        "away": _mul(to_cam, -1.0),
    }

    def word(tag: str) -> str:
        for prefix in ("looking at ", "looking ", "facing "):
            if tag.startswith(prefix):
                tag = tag[len(prefix):]
                break
        if tag.startswith("sideways "):
            tag = tag[len("sideways "):]
        return tag

    looks = [targets[w] for t in tags if (t.startswith("looking") or t == "sideways glance")
             for w in (word(t),) if w in targets]
    faces = [targets[w] for t in tags if t.startswith("facing")
             for w in (word(t),) if w in targets]

    def mean(vecs: Sequence[Vec3]) -> Vec3:
        acc: Vec3 = (0.0, 0.0, 0.0)
        for v in vecs:
            acc = _add(acc, _unit(v))
        return _unit(acc)

    eyes = mean(looks) if looks else None
    glance_only = "sideways glance" in tags and len(looks) == 1
    half = _add(forward, eyes) if eyes is not None else None
    follow = _unit(half) if (half is not None and math.sqrt(_dot(half, half)) > 0.3) else eyes
    if faces:
        wanted = mean(faces)
    elif eyes is not None and not glance_only:
        wanted = follow  # type: ignore[assignment]
    else:
        wanted = forward
    head = _turn_toward(forward, wanted, HEAD_TURN)
    return {
        "head": head,
        "eyes": eyes if eyes is not None else head,
        "closed": bool(faces) and not looks,
        "contact": eyes is not None and _dot(eyes, to_cam) > 0.9,
    }


# ─── 크롭 ─────────────────────────────────────────────────────────


def body_samples(joints: Mapping[str, Vec3], steps: int = 8) -> List[Dict[str, Any]]:
    """뼈를 따라 나눈 점들 [{p, f, head?}]. 머리는 정수리·턱도 포함한다."""
    out: List[Dict[str, Any]] = []
    for a, b in BONES:
        pa, pb = joints[a], joints[b]
        diff = _sub(pb, pa)
        fa, fb = FRACTION[a], FRACTION[b]
        for i in range(steps + 1):
            t = i / steps
            out.append({"p": _add(pa, _mul(diff, t)), "f": fa + (fb - fa) * t, "head": False})
    up = _unit(_sub(joints["head"], joints["neck"]))
    for k, f in ((1.0, 0.0), (0.0, FRACTION["head"]), (-1.0, 0.13)):
        out.append({"p": _add(joints["head"], _mul(up, HEAD_R * k)), "f": f, "head": True})
    return out


def frame_box(
    projected: Sequence[Mapping[str, Any]],
    span: Sequence[float],
    head_screen: Optional[Vec3] = None,
    head_r: float = 0.0,
) -> Optional[Box]:
    """화면 점들 중 크롭 범위 [top, bottom] 안의 것을 감싸는 상자 (x0, y0, x1, y1)."""
    top, bottom = float(span[0]), float(span[1])
    box: Optional[List[float]] = None

    def grow(x0: float, y0: float, x1: float, y1: float) -> None:
        nonlocal box
        if box is None:
            box = [x0, y0, x1, y1]
        else:
            box[0] = min(box[0], x0)
            box[1] = min(box[1], y0)
            box[2] = max(box[2], x1)
            box[3] = max(box[3], y1)

    for item in projected:
        s = item["s"]
        f = item["f"]
        if top - 1e-9 <= f <= bottom + 1e-9:
            grow(s[0], s[1], s[0], s[1])
        if item.get("head") and head_screen is not None and f == FRACTION["head"] and top <= 0.09:
            grow(head_screen[0] - head_r, head_screen[1] - head_r,
                 head_screen[0] + head_r, head_screen[1] + head_r)
    return (box[0], box[1], box[2], box[3]) if box is not None else None


def frame_axis(box: Optional[Box]) -> str:
    """크롭 틀을 끄는 축: 온몸 상자의 긴 쪽(누운 자세면 가로 'x', 아니면 세로 'y')."""
    return "x" if (box is not None and (box[2] - box[0]) > (box[3] - box[1])) else "y"


def nearest_box(boxes: Mapping[str, Optional[Box]], axis: str, lo: float, hi: float) -> Optional[str]:
    """틀의 그 축 구간에 가장 가까운 크롭 태그."""
    i, j = (0, 2) if axis == "x" else (1, 3)
    best: Optional[str] = None
    score = math.inf
    for tag, box in boxes.items():
        if box is None:
            continue
        s = abs(box[i] - lo) + abs(box[j] - hi)
        if s < score - 1e-9:
            best = tag
            score = s
    return best


# ─── 다이얼·커버 계산 ─────────────────────────────────────────────


def stage_covers(palette: Mapping[str, Any]) -> Dict[str, List[str]]:
    """그림이 맡는 태그: {framing: 틀 범위가 있는 크롭 태그, view: 다이얼 구간의 시점 태그}. 퀵 목록 순서."""
    frames = palette.get("framing_frame") or {}
    dial = palette.get("view_dial") or {}
    dial_tags = {zone["tag"] for axis in AXES for zone in (dial.get(axis) or ())}
    quick = palette.get("quick") or {}
    return {
        "framing": [tag for tag in (quick.get("framing") or ()) if tag in frames],
        "view": [tag for tag in (quick.get("view") or ()) if tag in dial_tags],
    }


def dial_zone(zones: Sequence[Mapping[str, Any]], angle: float, mirrored: bool = False) -> Optional[str]:
    """각도가 든 다이얼 구간의 태그. 빈 구간이면 None. 방향은 좌우 대칭이라 절댓값으로 본다."""
    a = min(abs(angle), 180.0) if mirrored else angle
    for zone in zones:
        if float(zone["from"]) <= a <= float(zone["to"]):
            return str(zone["tag"])
    return None


def view_with_zone(
    palette: Mapping[str, Any],
    selected: Sequence[str],
    axis_tags: Iterable[str],
    tag: Optional[str],
    *,
    add: bool = False,
    lifted: bool = False,
) -> List[str]:
    """다이얼로 한 축(axis_tags)을 tag 로 바꾼 새 시점 선택. 다른 축과 다이얼 밖 시점은 남긴다."""
    if add:
        return core.view_toggle(palette, selected, tag, lifted) if tag else list(selected)
    axis_set = set(axis_tags)
    base = [t for t in selected if t not in axis_set]
    return core.view_toggle(palette, base, tag, lifted) if tag else base
