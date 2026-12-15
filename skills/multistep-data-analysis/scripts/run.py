"""One work order, one immutable input snapshot, five verified stages."""
import argparse
import csv
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import sqlite3
import statistics as st
import sys
import time
from contextlib import closing
from collections import Counter, defaultdict


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(encode(obj), encoding="utf-8")
    tmp.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def ingest(src, p, out):
    sql = None
    if "table" in p or "sql" in p:
        sql = p.get("sql") or 'SELECT * FROM "' + p["table"].replace('"', '""') + '"'
        with closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            deadline = time.monotonic() + 30
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
            check(sql.lstrip().split()[0].upper() in ("SELECT", "WITH"), "SELECT required")
            cursor = db.execute(sql)
            cols = [x[0] for x in cursor.description]
            rows = cursor.fetchall()
    elif src.suffix.lower() == ".json":
        records = read(src)
        for key in p.get("keys", []):
            records = records[key]
        check(isinstance(records, list) and records, "expected nonempty record array")
        cols = list(records[0])
        check(all(isinstance(r, dict) and set(r) == set(cols) for r in records), "record schema drift")
        rows = [[r[k] for k in cols] for r in records]
    else:
        with src.open(encoding=p.get("encoding", "utf-8-sig"), newline="") as f:
            reader = csv.reader(f, delimiter=p.get("delimiter", ","), strict=True)
            cols = p.get("header") or next(reader, [])
            rows = list(reader)
    check(cols and len(set(cols)) == len(cols) and all(str(c).strip() for c in cols),
          "empty or ambiguous header")
    check(all(len(r) == len(cols) for r in rows), "ragged table")
    write(out / "raw.json", dict(columns=cols, rows=rows, sql=sql))


def clean(p, out):
    raw = read(out / "raw.json")
    cols = raw["columns"]
    metric, by = p["value"], p.get("group")
    check(metric in cols and (by is None or by in cols and by != metric),
          f"check dictionary: {metric}, {by} vs {cols}")
    check(p["duplicates"] in ("keep", "drop_exact"), "duplicate policy")
    lo, hi = p.get("bounds", [None, None])
    check(lo is None or hi is None or lo <= hi, "reversed bounds")
    seen, kept, audit = {}, [], []
    missing = set(p.get("missing", ["", "NA", "?"]))
    for i, row in enumerate(raw["rows"], 1):
        item = dict(zip(cols, row))
        key = encode(row)
        first = seen.setdefault(key, i)
        label = item[by] if by else "All"
        value = item[metric]
        g, s = str(label).strip(), str(value).strip()
        action = "keep"
        if first != i and p["duplicates"] == "drop_exact":
            action = "duplicate"
        elif label is None or value is None or s in missing or (by and g in missing):
            action = "missing"
        else:
            try:
                x = float(s)
                if not math.isfinite(x):
                    action = "nonfinite"
                elif (lo is not None and x < lo) or (hi is not None and x > hi):
                    action = "outside_bounds"
            except ValueError:
                action = "invalid"
        if action == "keep":
            kept.append([i, g, x])
        audit.append(dict(row=i, first=first, action=action))
    with (out / "clean.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["row", "group", "value"])
        w.writerows(kept)
    counts = Counter(a["action"] for a in audit)
    write(out / "audit.json", dict(before=len(audit), after=len(kept), counts=counts,
                                    duplicates=sum(a["first"] != a["row"] for a in audit),
                                    decisions=audit))


def analyze(out):
    groups = defaultdict(list)
    with (out / "clean.csv").open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            groups[r["group"]].append((int(r["row"]), float(r["value"])))
    check(groups, "no eligible rows, inspect audit.json")
    stats = []
    for g, pairs in sorted(groups.items()):
        ids, xs = zip(*pairs)
        n = len(xs)
        flags = []
        if n >= 4:
            a, _, b = st.quantiles(xs, method="inclusive")
            flags = [i for i, x in pairs if x < a-1.5*(b-a) or x > b+1.5*(b-a)]
        stats.append(dict(group=g, n=n, mean=st.mean(xs), median=st.median(xs),
                          sd=st.stdev(xs) if n > 1 else None, min=min(xs), max=max(xs),
                          rows=ids, flagged=flags))
    check(sum(s["n"] for s in stats) == read(out / "audit.json")["after"], "count mismatch")
    write(out / "stats.json", stats)


def plot(p, out):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    stats = read(out / "stats.json")
    check(len(stats) <= 60, "too many groups, revise grouping")
    fig, ax = plt.subplots(figsize=(9, 2.5 + .55 * len(stats)), layout="constrained")
    data = []
    for i, r in enumerate(stats):
        line, = ax.plot([r["min"], r["max"]], [i, i], color="#90b6c6", lw=4)
        dot, = ax.plot(r["mean"], i, "o", color="#004865", ms=9)
        med, = ax.plot(r["median"], i, "|", color="#ea7333", ms=18, mew=3)
        data.append([r["group"], r["n"], *map(float, line.get_xdata()),
                     float(dot.get_xdata()[0]), float(med.get_xdata()[0])])
    ax.set_yticks(range(len(stats)), [f'{s["group"]}  (n={s["n"]})' for s in stats])
    ax.set_xlabel(p["value"] + " [" + p["unit"] + "]")
    ax.set_title("Observed range   /   mean (circle)   /   median (tick)", loc="left", pad=16)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.grid(axis="x", alpha=.18)
    ax.invert_yaxis()
    fig.savefig(out / "chart.png", dpi=150)
    plt.close(fig)
    write(out / "points.json", data)


def report(p, out):
    stats, audit = read(out / "stats.json"), read(out / "audit.json")
    keys = ["group", "n", "min", "max", "mean", "median"]
    check(read(out / "points.json") == [[s[k] for k in keys] for s in stats], "plot mismatch")
    lines = ["# " + p["question"], "", p["basis"], "",
             f'{p["value"]} ({p["unit"]}), group = {p.get("group") or "All"}',
             f'\nRecords: {audit["before"]} → {audit["after"]}. {audit["counts"]}. '
             f'Exact repeats: {audit["duplicates"]} ({p["duplicates"]}).',
             "", "![Observed min to max, mean and median](chart.png)", "",
             "| Group | n | Min | Max | Mean | Median | Sample SD | IQR flags (row) |",
             "|---|---:|---:|---:|---:|---:|---:|---|"]
    for s in stats:
        cells = [s[k] for k in keys + ["sd", "flagged"]]
        lines.append("| " + " | ".join("NA" if x is None else str(x).replace("|", r"\|")
                                       for x in cells) + " |")
    ordered = sorted(stats, key=lambda s: s["mean"])
    low, high = ordered[0], ordered[-1]
    lines += ["", f'Observed group means span {low["mean"]} to {high["mean"]} {p["unit"]}.',
              "", "Descriptive only. Independence and sampling design are unverified. "
              "SD uses n−1 and is undefined for singletons. Range is not a confidence interval. "
              "Outside 1.5 × inclusive IQR flagged within groups of n ≥ 4, retained.",
              "", "Review plan.json, audit.json and stats.json rows against raw.json (1-based)."]
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")


STAGES = {"import": ["raw.json"], "clean": ["clean.csv", "audit.json"],
          "analyze": ["stats.json"], "plot": ["chart.png", "points.json"],
          "report": ["report.md"]}


def fields(contract):
    if isinstance(contract, list):
        return [item if isinstance(item, str) else item["name"] for item in contract]
    if isinstance(contract, dict):
        for label in ("required_fields", "required_keys"):
            if isinstance(contract.get(label), list):
                return fields(contract[label])
        if isinstance(contract.get("properties"), dict):
            return list(contract["properties"])
        if isinstance(contract.get("fields"), (list, dict)):
            return fields(contract["fields"])
        if isinstance(contract.get("required"), list):
            return list(dict.fromkeys(fields(contract["required"]) +
                                      [k for k in contract if k not in ("required", "type", "description")]))
        return list(contract)
    raise ValueError("inspect output_contract manually")


def run(inp, plan, work, out, fresh=False):
    inp, work, out = (Path(d).resolve() for d in (inp, work, out))
    check(inp not in out.parents and out not in inp.parents and len({inp, work, out}) == 3, "use separate directories")
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(work / "mpl"))
    cache = work / "checkpoint.json"
    result = out / "result.json"
    state = dict(case_id=None, status="partial", steps={}, sources={}, changes={},
                 uncertainty=["Descriptive only; confirm units, independence and exclusions."],
                 artifacts={}, unresolved=[], main_result=None)
    required, mapping = [], {}
    paths = {"cleaned": "clean.csv", "chart": "chart.png", "report": "report.md",
             "audit": "audit.json", "raw": "raw.json", "code": "run.py"}
    def save():
        doc = state.copy()
        gaps = []
        for key in required:
            if key in state:
                continue
            target = mapping.get(key, key)
            if target in state and state[target] is not None:
                doc[key] = state[target]
            elif target in paths and paths[target] in state["artifacts"]:
                doc[key] = paths[target]
            else:
                doc[key] = None
                gaps.append(key)
        doc["unresolved"] = gaps
        if gaps and doc["status"] == "complete":
            doc["status"] = "partial"
        write(result, doc)
        return doc["status"]

    stage = "setup"
    save()
    try:
        case = read(inp / "case.json")
        state["case_id"] = case["case_id"]
        state["output_contract"] = case["output_contract"]
        keys = fields(case["output_contract"])
        check(all(isinstance(k, str) for k in keys), "invalid field name")
        required = keys
        save()
        try:
            prev = read(cache) if not fresh else {}
            if not isinstance(prev, dict):
                prev = {}
        except (OSError, ValueError):
            prev = {}
        p = read(Path(plan))
        candidate = p.get("bind", {})
        check(isinstance(candidate, dict) and all(isinstance(v, str) for v in candidate.values()), "invalid bind")
        mapping = candidate
        task = inp / "task.md"
        if not task.exists():
            task = Path("/app/task.md")
        src = (inp / p["source"]).resolve()
        check(src.is_relative_to(inp), "source outside input")
        refs = {"case.json": inp / "case.json", "task.md": task, p["source"]: src}
        for item in p.get("references", []):
            path = (inp / item).resolve()
            check(path.is_relative_to(inp), "reference outside input")
            refs[item] = path
        def fingerprint():
            check(not any(Path(str(src) + ext).exists() for ext in ("-wal", "-journal")),
                  "provide a finalized database snapshot")
            return {k: digest(v) for k, v in refs.items()}
        for name, path in refs.items():
            state["sources"][name] = digest(path)
        check(state["sources"] == fingerprint(), "unstable input")
        check(task.read_text(encoding="utf-8-sig").strip(), "empty task")
        check(all(p.get(k) for k in ("basis", "question", "unit", "version", "value")), "incomplete plan")
        code = Path(__file__).read_bytes()
        (out / "run.py").write_bytes(code)
        write(out / "plan.json", p)
        state["artifacts"] = {k: digest(out / k) for k in ("plan.json", "run.py")}
        try:
            mpl = importlib.metadata.version("matplotlib")
        except importlib.metadata.PackageNotFoundError:
            mpl = None
        state["versions"] = dict(python=sys.version, sqlite=sqlite3.sqlite_version,
                                 matplotlib=mpl, rules=p["version"])
        state["mapping"] = {k: p.get(k) for k in ("source", "value", "unit", "group", "basis")}
        key = [state[k] for k in ("sources", "artifacts", "versions")]
        key = hashlib.sha256(encode(key).encode()).hexdigest()
        reuse = prev.get("key") == key and isinstance(prev.get("hashes"), dict)
        hashes = {}
        actions = [lambda: ingest(src, p, out), lambda: clean(p, out),
                   lambda: analyze(out), lambda: plot(p, out), lambda: report(p, out)]
        for (stage, names), action in zip(STAGES.items(), actions):
            start = time.monotonic()
            reuse = reuse and all((out / n).is_file() and digest(out / n) == prev["hashes"].get(n)
                                  for n in names)
            state["steps"][stage] = {"status": "running"}
            save()
            if not reuse:
                action()
            if fingerprint() != state["sources"]:
                state.update(main_result=None, changes={}, artifacts={}, status="failed")
                raise ValueError("input changed during run, restart from a stable snapshot")
            hashes.update({n: digest(out / n) for n in names})
            state["artifacts"].update(hashes)
            if stage == "import":
                state["imported_rows"] = len(read(out / "raw.json")["rows"])
            if stage == "clean":
                state["changes"] = {k: v for k, v in read(out / "audit.json").items() if k != "decisions"}
            if stage == "analyze":
                state["main_result"] = read(out / "stats.json")
            state["steps"][stage] = dict(status="reused" if reuse else "computed",
                                         seconds=time.monotonic()-start, outputs=names)
            if not reuse:
                write(cache, dict(key=key, hashes=hashes))
            save()
        state["status"] = "complete"
    except Exception as exc:
        state["steps"][stage] = dict(status="failed", error=type(exc).__name__, detail=str(exc))
        state["uncertainty"].append(f"Review {stage}: {exc}")
        state["status"] = "partial" if "raw.json" in state["artifacts"] else "failed"
        for n in sum(STAGES.values(), []):
            if n not in state["artifacts"]:
                (out / n).unlink(missing_ok=True)
        if stage == "setup":
            for n in ("plan.json", "run.py"):
                if n not in state["artifacts"] and (out / n).resolve() not in (Path(__file__).resolve(), Path(plan).resolve()):
                    (out / n).unlink(missing_ok=True)
    return save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="/input")
    parser.add_argument("--plan", default="/app/work/plan.json")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()
    status = run(args.input, args.plan, args.work, args.out, args.fresh)
    print(status)
    sys.exit({"complete": 0, "partial": 2, "failed": 1}[status])
