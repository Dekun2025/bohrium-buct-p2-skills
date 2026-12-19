"""Read one real page at a time and compare actual exports without loading the entire plan into the conversation."""

import argparse
import hashlib
import json
from pathlib import Path


def check(folder):
    report = json.loads((folder / "review.json").read_text(encoding="utf8"))
    meta = json.loads((folder / "result.json").read_text(encoding="utf8"))
    if hashlib.sha256((folder / "deck.pptx").read_bytes()).hexdigest() != report["deck_sha256"]:
        raise ValueError(f"Changed deck in {folder}. Reinspect and export again.")
    return report, meta["artifact_hashes"]


def compare(old, new, n, hashes1, hashes2):
    from PIL import Image, ImageChops, ImageStat

    key = (
        f"native-{n}.png"
        if all((d / f"native-{n}.png").is_file() for d in (old, new))
        else f"page-{n}.png"
    )
    images = []
    for d, h in ((old, hashes1), (new, hashes2)):
        path = d / key
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != h.get(key):
            return {"preview": key, "error": "Missing or stale preview"}
        with Image.open(path) as img:
            images.append(img.convert("RGB"))
    if images[0].size != images[1].size:
        return {"preview": key, "error": "Different pixel dimensions"}
    diff = ImageChops.difference(*images)
    return {
        "preview": key,
        "changed_bbox": diff.getbbox(),
        "mean_abs": round(sum(ImageStat.Stat(diff).mean) / 3, 5),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--page", type=int, action="append", help="1-based. Repeat for several pages.")
    cli.add_argument("--before", type=Path)
    args = cli.parse_args()
    report, hashes = check(args.folder)
    if args.before:
        earlier, oldhashes = check(args.before)
        if earlier["case_id"] != report["case_id"] or len(earlier["pages"]) != len(report["pages"]):
            cli.error("Comparison requires same case and aligned page count")
    selected = args.page or range(1, len(report["pages"]) + 1)
    out = {k: report[k] for k in ("case_id", "deck_sha256", "actual", "issues")}
    out["pages"] = []
    for n in selected:
        if not 1 <= n <= len(report["pages"]):
            cli.error("Page outside deck")
        page = report["pages"][n - 1]
        if args.page:
            item = page.copy()
        else:
            item = {
                "page": n,
                "keys": [m["key"] for m in page["objects"]],
                "warnings": page["warnings"],
                "title": next(
                    (m["actual"].get("text") for m in page["objects"] if m["key"] == "title"), None
                ),
                "preview": (page["render"] or {}).get("preview"),
            }
        if args.before:
            item["comparison"] = compare(args.before, args.folder, n, oldhashes, hashes)
        out["pages"].append(item)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
