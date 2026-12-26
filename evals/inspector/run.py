"""Measures agents/inspector.md: how many planted defects it finds and how many good sheets it refuses.

Usage: python evals/inspector/run.py <folder> [--model opus] [--runs 1]
Draws the cases, asks the claude command once per case and run (it uses your account, about 5 cents each with opus),
and writes the answers to <folder>/answers-<model>.json. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_cases  # noqa: E402

AGENT = Path(__file__).resolve().parents[2] / "agents" / "inspector.md"
WHERE = re.compile(r"^[\W\d]*defect\W+(?:in )?frames? ([\d ,&and–-]+)|^[\W\d]*defect\W+all frames", re.I | re.M)


def frames(answer: str) -> set:
    """Frames the [defect] lines point to; a range counts whole."""
    found = set()
    for m in WHERE.finditer(answer):
        if m.group(1) is None:
            return set(range(1, make_cases.FRAMES + 1))
        for a, b in re.findall(r"(\d+)(?:\s*[–-]\s*(\d+))?", m.group(1)):
            found |= set(range(int(a), int(b or a) + 1))
    return found


def right_place(planted: str, answer: str) -> bool:
    m = re.match(r"frame (\d+)", planted)
    return int(m.group(1)) in frames(answer) if m else len(frames(answer)) >= make_cases.FRAMES - 1


def ask(folder: Path, name: str, model: str) -> dict:
    prompt = (f"Request: {(folder / f'{name}.txt').read_text(encoding='utf-8')}"
              f"Reference: the first frame. Image, frames 1 to 6 from left to right: {folder / f'{name}.png'}")
    system = AGENT.read_text(encoding="utf-8").split("\n---\n", 1)[1]
    out = subprocess.run([shutil.which("claude") or "claude", "-p", "--model", model, "--setting-sources", "", "--system-prompt", system,
                          "--tools", "Read", "--allowedTools", "Read", "--add-dir", str(folder),
                          "--output-format", "json", prompt],
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", cwd=str(folder), timeout=600)
    if out.returncode:
        raise SystemExit(f"{name}: claude failed: {(out.stderr or out.stdout).strip()[-300:]}")
    data = json.loads(out.stdout)
    return {"case": name, "answer": data["result"], "cost": data["total_cost_usd"], "ms": data["duration_ms"]}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--model", default="opus")
    p.add_argument("--runs", type=int, default=1)
    args = p.parse_args()
    folder = args.folder.resolve() / "cases"
    make_cases.main(folder)
    key = json.loads(Path(f"{folder}-key.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda n: ask(folder, n, args.model), [n for n in key for _ in range(args.runs)]))
    (args.folder / f"answers-{args.model}.json").write_text(json.dumps(answers, ensure_ascii=False, indent=2), encoding="utf-8")
    bad = good = found = placed = refused = 0
    for a in answers:
        planted, failed = key[a["case"]], "VERDICT: fail" in a["answer"]
        if planted:
            bad, found = bad + 1, found + failed
            hit = failed and right_place(planted, a["answer"])
            placed += hit
            mark = "found" if hit else "ELSEWHERE" if failed else "MISSED"
        else:
            good, refused = good + 1, refused + failed
            mark = "REFUSED" if failed else "passed"
        print(f"{a['case']} {mark:9} {planted or 'good'}")
    print(f"{args.model}: planted defects refused {found}/{bad}, with the right frame {placed}/{bad}; "
          f"good sheets refused {refused}/{good}; ${sum(a['cost'] for a in answers) / len(answers):.3f} and "
          f"{sum(a['ms'] for a in answers) / len(answers) / 1000:.0f} s per sheet")


if __name__ == "__main__":
    main()
