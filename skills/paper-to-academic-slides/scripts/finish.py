"""Bind human review to the exact rendered files. Re-running preview invalidates sign-off."""

import argparse
from hashlib import sha256
from pathlib import Path

from deck import read, write


def finish(folder, case, review):
    r = read(folder / "result.json")
    pending = []
    expected = {
        r["deck"]: r["deck_sha256"],
        r["pdf"]: r["pdf_sha256"],
        **r["preview_hashes"],
    }
    for name, digest in expected.items():
        f = folder / name
        if not f.is_file() or sha256(f.read_bytes()).hexdigest() != digest:
            pending.append("rerender " + name)
    for k in ("deck_sha256", "pdf_sha256"):
        if review.get(k) != r[k]:
            pending.append("review version " + k)
    for key in ("object_errors", "render_issues", "text_review"):
        if r[key]:
            pending.append(key)
    for i, s in enumerate(r["slides"], 1):
        record = review.get("pages", {}).get(str(i), {})
        for key in ["visual", "science"] + (["conflict"] if s.get("conflicts") else []):
            if not isinstance(record.get(key), str) or not record[key].strip():
                pending.append(f"p{i} {key}")
        pending.extend(f"p{i} {x}" for x in record.get("open", []))
    contract = case["output_contract"]
    if isinstance(contract, dict):
        contract = contract.get("required", contract.get("properties", contract))
    pending.extend("missing " + k for k in contract if r.get(k) is None)
    if r["case_id"] != case["case_id"] or not review.get("contract"):
        pending.append("contract review")
    r.update(
        pending=pending, status="partial" if pending else "complete", review=review
    )
    write(folder / "result.json", r)
    return pending


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("folder", type=Path)
    a.add_argument("--case", type=Path, required=True)
    a.add_argument("--review", type=Path, required=True)
    args = a.parse_args()
    print(finish(args.folder, read(args.case), read(args.review)))
