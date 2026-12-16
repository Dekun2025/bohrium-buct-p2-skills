"""Bind an independent visual read-back to a specific render."""
import json
import sys
from pathlib import Path
from labels import digest, require

def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def review(folder, record):
    report = load(folder/"checks.json")
    require(record["figure_sha256"] == report["figure_sha256"] == digest(folder/"figure.png"), "stale image")
    require(set(record["readback"]) == {a["id"] for a in report["labels"]}, "ID coverage")
    for row in report["labels"]:
        observed = record["readback"][row["id"]]
        require(observed["text"] == row["expected"], "readback mismatch " + row["id"])
        require(observed["order"] == report["order"], "wrong order")
        require(observed["note"].strip() and observed["passed"] is True, "unresolved review")
        row["visual"] = observed
    (folder/"reviewed.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf8")

if __name__ == "__main__":
    review(Path(sys.argv[1]),load(Path(sys.argv[2])))
