"""Draws the cases of the inspector evaluation: one sheet per animation, good ones and ones with a planted defect.

Usage: python evals/inspector/make_cases.py <folder>
Writes <folder>/<id>.png and <id>.txt (the request, what the inspector gets) and, in <folder>-key.json, what was planted.
The ids say nothing about the defect. Standard library only.
"""
from __future__ import annotations

import json
import math
import struct
import sys
import zlib
from pathlib import Path
from typing import Dict, List, Tuple

W, H, FRAMES = 160, 200, 6
GROUND = 180
SKIN, SHIRT, PANTS, SHOE, INK, PAPER = (236, 188, 150), (70, 120, 200), (60, 66, 84), (150, 60, 50), (24, 24, 30), (244, 244, 240)
Point = Tuple[float, float]
Pose = Dict[str, float]

# Angles in degrees: 0 points down, positive turns to the right (the way the figure looks). x and y move the hip.
# planted: both feet stay where they are and the legs follow the hip; their angles do not count.
STAND: Pose = dict(planted=1, x=0, y=0, trunk=4, arm_f=20, fore_f=80, arm_b=30, fore_b=100, leg_f=16, shin_f=4, leg_b=-16, shin_b=-24)
PUNCH: List[Pose] = [
    STAND,
    dict(STAND, x=-7, y=3, trunk=-8, arm_f=-40, fore_f=75, arm_b=45, fore_b=115, leg_f=24, shin_f=8, leg_b=-10, shin_b=-32),
    dict(STAND, x=0, y=5, trunk=4, arm_f=5, fore_f=85, arm_b=35, fore_b=110, leg_f=28, shin_f=4, leg_b=-20, shin_b=-36),
    dict(STAND, x=13, y=9, trunk=20, arm_f=82, fore_f=90, arm_b=5, fore_b=75, leg_f=40, shin_f=0, leg_b=-34, shin_b=-46),
    dict(STAND, x=9, y=6, trunk=14, arm_f=60, fore_f=100, arm_b=15, fore_b=90, leg_f=32, shin_f=2, leg_b=-26, shin_b=-38),
    dict(STAND, x=3, y=2, trunk=7, arm_f=32, fore_f=95, arm_b=26, fore_b=98, leg_f=21, shin_f=4, leg_b=-19, shin_b=-28),
]
WALK: List[Pose] = [
    dict(x=0, y=y, trunk=3, arm_f=-a * 0.8, fore_f=-a * 0.8 + 18, arm_b=a * 0.8, fore_b=a * 0.8 + 18,
         leg_f=a, shin_f=a - kf, leg_b=-a, shin_b=-a - kb)
    for a, y, kf, kb in ((26, 5, 2, 10), (12, 2, 6, 34), (-8, 1, 6, 40), (-26, 5, 10, 2), (-12, 2, 34, 6), (8, 1, 40, 6))]
WAVE: List[Pose] = [dict(STAND, arm_f=106, fore_f=f) for f in (128, 142, 156, 168, 156, 142)]

REQUESTS = {
    "punch": "A punch. Full movement: hips, trunk, both legs and both arms take part. Six frames, not a loop. "
             "First frame: the reference pose.",
    "walk": "A walk. Full movement: legs and arms swing, the hip goes up and down a little. Six frames, a loop.",
    "wave": "The figure waves. Retouch over the first frame: only the near arm moves. Six frames, a loop.",
}


class Canvas:
    def __init__(self, width: int, height: int):
        self.w, self.h = width, height
        self.px = [bytearray(PAPER * width) for _ in range(height)]

    def capsule(self, a: Point, b: Point, ra: float, rb: float, color) -> None:
        """A limb: a line from a to b whose radius goes from ra to rb."""
        r = max(ra, rb) + 1
        dx, dy = b[0] - a[0], b[1] - a[1]
        long2 = dx * dx + dy * dy or 1e-9
        for y in range(max(0, int(min(a[1], b[1]) - r)), min(self.h, int(max(a[1], b[1]) + r) + 2)):
            row = self.px[y]
            for x in range(max(0, int(min(a[0], b[0]) - r)), min(self.w, int(max(a[0], b[0]) + r) + 2)):
                t = min(1.0, max(0.0, ((x - a[0]) * dx + (y - a[1]) * dy) / long2))
                d = math.hypot(x - a[0] - t * dx, y - a[1] - t * dy) - (ra + (rb - ra) * t)
                if d < 1:
                    keep = max(0.0, d)
                    for c in range(3):
                        row[3 * x + c] = round(color[c] * (1 - keep) + row[3 * x + c] * keep)

    def png(self, scale: int = 1) -> bytes:
        rows = b"".join((b"\0" + b"".join(bytes(r[3 * x:3 * x + 3]) * scale for x in range(self.w))) * scale for r in self.px)

        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        size = struct.pack(">IIBBBBB", self.w * scale, self.h * scale, 8, 2, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", size) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")


def end(p: Point, angle: float, length: float) -> Point:
    return p[0] + math.sin(math.radians(angle)) * length, p[1] + math.cos(math.radians(angle)) * length


def figure(c: Canvas, left: int, pose: Pose, flaw: dict) -> None:
    """One frame. flaw changes how it is drawn: sizes, colors, order of the parts."""
    size = lambda part: flaw.get("size", {}).get(part, 1.0)
    hip = (left + 66 + pose["x"], 0.0)
    legs = {}
    for side in "bf":
        knee = end(hip, pose["leg_" + side], 36 * size("leg_" + side))
        legs[side] = knee, end(knee, pose["shin_" + side], 36 * size("leg_" + side))
    if pose.get("planted"):
        for side, foot_x in (("b", left + 46), ("f", left + 84)):
            dx, dy = foot_x - hip[0], 67 - pose["y"]
            bend = math.degrees(math.acos(min(1.0, math.hypot(dx, dy) / 72)))  # the knee goes forward
            aim = math.degrees(math.atan2(dx, dy))
            legs[side] = end(hip, aim + bend, 36), (float(foot_x), float(dy))
    lowest = max(foot[1] for _, foot in legs.values())
    drop = GROUND - 5 - lowest + flaw.get("lift", 0)  # the lowest foot stands on the ground
    move = lambda p: (p[0], p[1] + drop)
    hip = move(hip)
    legs = {s: (move(k), move(f)) for s, (k, f) in legs.items()}
    neck = end(hip, 180 - pose["trunk"], 48)
    shoulder = end(hip, 180 - pose["trunk"], 42)

    def limb(a, b, ra, rb, color, part):
        color = flaw.get("color", {}).get(part, color)
        if part not in flaw.get("no_outline", ()):
            c.capsule(a, b, ra + 2, rb + 2, INK)
        c.capsule(a, b, ra, rb, color)

    def leg(s):
        knee, foot = legs[s]
        limb(knee, foot, 7, 5, PANTS, "leg_" + s)
        limb(hip, knee, 9, 7, PANTS, "leg_" + s)
        limb((foot[0] - 1, foot[1] + 1), (foot[0] + 11, foot[1] + 1), 4, 4, SHOE, "foot_" + s)

    def arm(s):
        elbow = end(shoulder, pose["arm_" + s], 24 * size("arm_" + s))
        hand = end(elbow, pose["fore_" + s], 24 * size("arm_" + s))
        limb(elbow, hand, 5, 4, SKIN, "arm_" + s)
        limb(shoulder, elbow, 7, 6, SHIRT, "arm_" + s)
        r = 6.5 * size("hand_" + s)
        limb(hand, hand, r, r, SKIN, "hand_" + s)

    trunk = lambda: limb(hip, shoulder, 11, 13, SHIRT, "trunk")
    parts = {"arm_b": lambda: arm("b"), "leg_b": lambda: leg("b"), "leg_f": lambda: leg("f"), "trunk": trunk,
             "head": lambda: limb(end(neck, 180 - pose["trunk"], 12), end(neck, 180 - pose["trunk"], 14), 13, 13, SKIN, "head"),
             "arm_f": lambda: arm("f")}
    for name in flaw.get("order", ("arm_b", "leg_b", "leg_f", "trunk", "head", "arm_f")):
        parts[name]()


def sheet(poses: List[Pose], flaws: Dict[int, dict]) -> Canvas:
    c = Canvas(W * FRAMES, H)
    for x in range(c.w):
        c.px[GROUND + 2][3 * x:3 * x + 3] = bytes((190, 190, 184))
    for i, pose in enumerate(poses):
        figure(c, W * i, pose, flaws.get(i, {}))
        if i:
            for y in range(0, H, 2):
                c.px[y][3 * W * i:3 * W * i + 3] = bytes((210, 210, 204))
    return c


def changed(poses: List[Pose], frame: int, **angles) -> List[Pose]:
    return [dict(p, **angles) if i == frame else p for i, p in enumerate(poses)]


def shifted(poses: List[Pose], amount: float) -> List[Pose]:
    """The same animation a little stronger or softer: a good variation."""
    return [{k: STAND[k] + (v - STAND[k]) * amount for k, v in p.items()} for p in poses]


def cases() -> List[Tuple[str, str, List[Pose], Dict[int, dict]]]:
    """(animation, planted defect or "", poses, flaws per frame)."""
    legs = ("x", "y", "trunk", "leg_f", "shin_f", "leg_b", "shin_b")
    stiff = [dict(p, **{k: STAND[k] for k in legs}) for p in PUNCH]
    return [
        ("punch", "", PUNCH, {}),
        ("punch", "", shifted(PUNCH, 0.88), {}),
        ("walk", "", WALK, {}),
        ("walk", "", [WALK[(i + 3) % FRAMES] for i in range(FRAMES)], {}),
        ("wave", "", WAVE, {}),
        ("wave", "", [dict(p, arm_f=98) for p in WAVE], {}),
        ("punch", "legs, hips and trunk are frozen in all frames; only the arms move", stiff, {}),
        ("punch", "frame 3: the near forearm and hand go into the trunk", changed(PUNCH, 2, arm_f=-6, fore_f=60),
         {2: {"order": ("arm_b", "leg_b", "leg_f", "arm_f", "trunk", "head")}}),
        ("punch", "frame 4: the near hand is far too big", PUNCH, {3: {"size": {"hand_f": 1.9}}}),
        ("punch", "frame 4: the near arm is much longer than in the other frames", PUNCH, {3: {"size": {"arm_f": 1.45}}}),
        ("punch", "frame 5: the far arm jumps up behind the head, with nothing before or after", changed(
            PUNCH, 4, arm_b=200, fore_b=215), {}),
        ("walk", "frame 2: the far knee bends forward, the wrong way", changed(WALK, 1, leg_b=-20, shin_b=38), {}),
        ("walk", "frame 3: the figure floats above the ground", WALK, {2: {"lift": -16}}),
        ("walk", "frame 5: the near leg has no outline", WALK, {4: {"no_outline": ("leg_f",)}}),
        ("wave", "frame 4: the trunk and head lean, although only the arm may move", changed(WAVE, 3, trunk=13), {}),
        ("wave", "frame 3: the trunk has another color", WAVE, {2: {"color": {"trunk": (92, 150, 190)}}}),
    ]


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    key = {}
    for i, (kind, defect, poses, flaws) in enumerate(cases()):
        name = f"case-{(i * 7 + 3) % 16:02d}"  # mixes good and bad; every run gives the same ids
        (folder / f"{name}.png").write_bytes(sheet(poses, flaws).png())
        (folder / f"{name}.txt").write_text(REQUESTS[kind] + "\n", encoding="utf-8")
        key[name] = defect
    Path(f"{folder}-key.json").write_text(json.dumps(dict(sorted(key.items())), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
