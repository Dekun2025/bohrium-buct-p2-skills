"""Build and render in new directories. Retry only reviewed page alternatives."""

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from deck import read, require, write


def revise(plan, report):
    changes = []
    for page, flags in report.get("render_issues", {}).items():
        slide = plan["slides"][int(page) - 1]
        if not slide.get("alternatives"):
            continue
        alt = slide["alternatives"][0]
        if not any(alt["when"] in flag for flag in flags):
            continue
        patch = alt["replace"]
        require(
            set(patch)
            <= {
                "title",
                "body",
                "labels",
                "notes",
                "caption",
                "mode",
                "figures",
                "citation",
            },
            "unsupported alternative",
        )
        slide["alternatives"].pop(0)
        changes.append(
            {
                "page": page,
                "reasons": flags,
                "old": {k: slide.get(k) for k in patch},
                "new": patch,
            }
        )
        slide.update(patch)
    return changes


def office(folder, timeout):
    script = """$ErrorActionPreference='Stop'
$app=New-Object -ComObject PowerPoint.Application
for($i=0; $i -lt 20 -and $null -eq $app.Presentations; $i++){Start-Sleep -Milliseconds 250}
$deck=$app.Presentations.Open((Join-Path $env:SLIDE_RUN 'deck.pptx'),-1,0,0)
try {$deck.SaveAs((Join-Path $env:SLIDE_RUN 'deck.pdf'),32); Write-Output "$($app.Version).$($app.Build)"} finally {$deck.Close()}"""
    return subprocess.check_output(
        [
            shutil.which("pwsh.exe") or "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ],
        env=dict(os.environ, SLIDE_RUN=str(folder.resolve())),
        timeout=timeout,
        text=True,
    ).strip()


def main():
    a = argparse.ArgumentParser()
    for key in ("source", "case", "template", "plan", "out"):
        a.add_argument("--" + key, type=Path, required=key != "template")
    a.add_argument("--powerpoint", action="store_true")
    a.add_argument("--seconds", type=int, default=270)
    args = a.parse_args()
    root = args.out
    root.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    plan = read(args.plan)
    log = []

    def remaining():
        return max(0.1, min(900, args.seconds) - (time.monotonic() - start))

    def run(tool, *params):
        subprocess.run(
            [sys.executable, "-B", Path(__file__).with_name(tool), *params],
            timeout=remaining(),
            check=True,
        )

    for i in range(3):
        d = root / f"round-{i}"
        d.mkdir()
        write(d / "plan.json", plan)
        entry = {"folder": d.name, "stage": "building"}
        log.append(entry)
        try:
            run(
                "deck.py",
                "--source",
                args.source,
                "--case",
                args.case,
                "--plan",
                d / "plan.json",
                "--out",
                d,
                *(["--template", args.template] if args.template else []),
            )
            entry.update(stage="built", preflight=read(d / "result.json")["preflight"])
            write(root / "history.json", log)
            renderer = (
                ["--exported-by", "PowerPoint " + office(d, remaining())]
                if args.powerpoint
                else []
            )
            run("preview.py", d, *renderer)
            report = read(d / "result.json")
            entry.update(
                stage="rendered",
                pending=report["pending"],
                errors=report["error_count"],
            )
            if i == 2 or remaining() < 35 or report.get("object_errors"):
                break
            changes = revise(plan, report)
            if not changes:
                break
            entry["changes"] = changes
        except Exception as exc:
            entry["failure"] = str(exc)
            raise
        finally:
            entry["elapsed_s"] = round(time.monotonic() - start, 2)
            write(root / "history.json", log)


if __name__ == "__main__":
    main()
