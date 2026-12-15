"""Merge reviewed case-specific answers into evidence, preserving contract keys."""
import json
import sys
from pathlib import Path
from plot import fields, save


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def finalize(case_path, run_dir, review_path, destination):
    case = load(case_path)
    dest = Path(destination)
    run = Path(run_dir)
    base = load(run/"result.json")
    review = load(review_path)
    if case["case_id"] != base["case_id"]:
        raise ValueError("case mismatch")
    contract = case["output_contract"]
    keys = fields(contract)
    if base["output_contract"] != contract:
        raise ValueError("contract mismatch")
    prefix = run.resolve().relative_to(dest.resolve())
    result = dict(base)
    for k in ("figure", "pdf", "code"):
        if base.get(k):
            result[k] = (prefix/base[k]).as_posix()
    result["evidence"] = [(prefix/x).as_posix() for x in
                          ["result.json", *base.get("evidence", [])]]
    result.update(review)
    result.update(case_id=case["case_id"], output_contract=contract)
    for k in keys:
        result.setdefault(k, None)
    pending = [k for k in keys if result[k] is None]
    if review.get("status") == "ok":
        if pending or base["status"] == "failed" or not review.get("review_notes"):
            raise ValueError("missing fields, failed run or missing review")
        for k in ("figure", "pdf", "code"):
            if not (run/base[k]).is_file():
                raise ValueError("missing artifact " + k)
        if not base.get("caption") or not base.get("checks"):
            raise ValueError("incomplete render")
    else:
        result["status"] = "failed" if base["status"] == "failed" else "partial"
    result["pending_fields"] = pending
    result["run_record"] = (prefix/"result.json").as_posix()
    save(dest/"result.json",result)


if __name__ == "__main__":
    finalize(*sys.argv[1:])
