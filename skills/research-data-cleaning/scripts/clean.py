"""Auditable long-table cleaning. Python 3.10+, standard library."""
import argparse
import csv
import hashlib
import io
import json
import platform
import re
import shutil
from collections import Counter, defaultdict
from decimal import Decimal, Inexact, localcontext
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    require(len(dict(pairs)) == len(pairs), "duplicate JSON key")
    return dict(pairs)


def load(path):
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique)


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", "utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def number(s):
    if not isinstance(s, str) or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", s):
        raise ValueError("expected decimal string")
    d = Decimal(s)
    require(abs(d.as_tuple().exponent) <= 1000 and len(d.as_tuple().digits) <= 500, "precision limit")
    return d


def validate(r, header):
    require(set(r) <= set("source encoding delimiter key metric value unit qc metrics collapse missing_keys trim".split()), "unknown option")
    require(r["source"] and r["metrics"], "cite dictionary and work order")
    roles = [r[k] for k in ("metric", "value", "unit", "qc")]
    key = r["key"]
    require(isinstance(key, list) and key and len(set(key)) == len(key), "invalid key")
    require(len(set(roles)) == 4 and not set(roles[1:]).intersection(key), "ambiguous roles")
    require(header and all(header) and len(header) == len(set(header)), "empty or duplicate header")
    require(set(roles + key) <= set(header), "missing column")
    for k in ("collapse", "trim"):
        require(type(r.get(k, False)) is bool, "expected boolean")
    for m, spec in r["metrics"].items():
        require(m and spec["ref"] and spec["target"], "missing metric citation or target")
        require(set(spec) <= set("ref target factors flags tokens min max limits".split()), "unknown metric option")
        require(set(spec["flags"].values()) <= {"pass", "invalid", "review"}, "bad QC")
        require(set(spec["tokens"].values()) <= {"missing", "invalid", "nd", "below_limit"}, "bad token")
        require(spec["tokens"].get("") == "missing", "declare blank missing")
        require(type(spec.get("limits", False)) is bool, "limits must be boolean")
        for unit, factor in spec["factors"].items():
            require(unit and number(factor) > 0, "bad factor")
        require(number(spec["factors"][spec["target"]]) == 1, "target factor must equal one")
        require(number(spec.get("min", "-1e1000")) <= number(spec.get("max", "1e1000")), "bad bounds")


def process(folder):
    r = load(folder / "rules.json")
    buf = (folder / "source.bin").read_bytes().decode(r.get("encoding", "utf-8-sig"))
    require(not any(c in buf for c in ("\x00", "\ufffd")), "damaged text")
    reader = csv.reader(io.StringIO(buf, newline=""), delimiter=r.get("delimiter", ","), strict=True)
    header = next(reader, [])
    validate(r, header)
    rows, groups = [], defaultdict(list)
    for n, cells in enumerate(reader, 1):
        require(len(cells) == len(header), f"ragged record {n}")
        raw = dict(zip(header, cells))
        data = {k: v.strip() if r.get("trim") else v for k, v in raw.items()}
        metric, value, unit, qc = [data[r[k]] for k in ("metric", "value", "unit", "qc")]
        key = tuple(data[k] for k in r["key"])
        rec = dict(record=n, raw=raw, key=key, metric=metric, state="unknown", candidate="",
                   target="", factor="", issues=[], group="", decision="review", usable="",
                   trimmed=[k for k in data if data[k] != raw[k]], ref=r["source"])
        rows.append(rec)
        issues = rec["issues"]
        if any(not x.strip() or x in r.get("missing_keys", []) for x in key):
            issues.append("missing_key")
        else:
            groups[metric, key].append(rec)
        spec = r["metrics"].get(metric)
        if not spec:
            issues.append("unknown_metric")
            continue
        rec.update(ref=spec["ref"], target=spec["target"])
        flag = spec["flags"].get(qc, "unknown")
        if flag != "pass":
            issues.append("qc_" + flag)
        factor = spec["factors"].get(unit)
        if factor is None:
            issues.append("unknown_unit")
        else:
            rec["factor"] = factor
        if value in spec["tokens"]:
            rec["state"] = spec["tokens"][value]
            continue
        limit = spec.get("limits") and value.startswith("<")
        try:
            x = number(value[1:] if limit else value)
        except ValueError:
            issues.append("unparsed")
            continue
        rec["state"] = "below_limit" if limit else ("zero" if x == 0 else "numeric")
        if not factor or flag == "invalid":
            continue
        with localcontext() as ctx:
            ctx.prec = 1000
            ctx.traps[Inexact] = True
            y = x * number(factor)
        rec["candidate"] = ("<" if limit else "") + str(y)
        if not limit and (("min" in spec and y < number(spec["min"])) or
                          ("max" in spec and y > number(spec["max"]))):
            issues.append("out_of_range")

    for members in groups.values():
        if len(members) < 2:
            continue
        first = members[0]["record"]
        same = all(not x["issues"] and x["state"] in ("zero", "numeric") for x in members)
        if same:
            signatures = {(Decimal(x["candidate"]), tuple(v for k, v in x["raw"].items()
                           if k not in (r["value"], r["unit"]))) for x in members}
            same = len(signatures) == 1
        for x in members:
            x["group"] = first
            if same and r.get("collapse"):
                if x["record"] != first:
                    x["decision"] = "duplicate"
            else:
                x["issues"].append("repeat" if same else "conflict")
    for x in rows:
        if x["decision"] == "duplicate":
            continue
        if set(x["issues"]) - {"qc_invalid"}:
            continue
        if x["issues"] or x["state"] not in ("zero", "numeric"):
            x["decision"] = "withheld"
        else:
            x.update(decision="keep", usable=x["candidate"])
    return rows, header, r


def encode(rows):
    for row in rows:
        yield {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list, tuple)) else str(v)
               for k, v in row.items()}


def report(rows, header, rules):
    def counts(items):
        return dict(Counter(items))
    def stats(batch):
        n = len(batch)
        states = counts(x["state"] for x in batch)
        return dict(rows=n, states=states, decisions=counts(x["decision"] for x in batch),
                    issues=counts(i for x in batch for i in json.loads(x["issues"])),
                    missing_rate=states.get("missing", 0) / n if n else None,
                    converted=sum(bool(x["candidate"]) and json.loads(x["raw"])[rules["unit"]] != x["target"] for x in batch),
                    groups=len({x["group"] for x in batch if x["group"]}))
    by_metric = defaultdict(list)
    blanks, trims = Counter(), Counter()
    for x in rows:
        by_metric[x["metric"]].append(x)
        blanks.update(k for k, v in json.loads(x["raw"]).items() if not v.strip())
        trims.update(json.loads(x["trimmed"]))
    return dict(total=stats(rows), metrics={m: stats(b) for m, b in by_metric.items()},
                fields={k: dict(blank=blanks[k], trimmed=trims[k]) for k in header},
                status="partial" if not rows or any(x["decision"] == "review" for x in rows) else "processed",
                warning="no records" if not rows else "")


def verify(folder, create=False):
    expected, header, r = process(folder)
    with (folder / "clean.csv").open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        rows = list(reader)
        require(reader.fieldnames == FIELDS and rows == list(encode(expected)), "ledger mismatch")
    summary = report(rows, header, r)
    versions = {name: digest(folder / name) for name in ("source.bin", "rules.json", "clean.csv", "clean.py")}
    require(versions["clean.py"] == digest(Path(__file__)), "script changed")
    if create:
        save(folder / "quality.json", summary)
        save(folder / "run.json", dict(python=platform.python_version(), sha256=versions, records=len(rows)))
    require(load(folder / "quality.json") == summary, "report mismatch")
    log = load(folder / "run.json")
    require(log["sha256"] == versions and log["records"] == len(rows), "provenance mismatch")
    return summary


FIELDS = "record raw key metric state candidate target factor issues group decision usable trimmed ref".split()


def run(source, rules, folder):
    folder.mkdir(parents=True, exist_ok=False)
    for path, name in ((source, "source.bin"), (rules, "rules.json"), (Path(__file__), "clean.py")):
        shutil.copyfile(path, folder / name)
    rows, _, _ = process(folder)
    with (folder / "clean.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(encode(rows))
    return verify(folder, True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if len(args.paths) != (1 if args.verify else 3):
        parser.error("SOURCE RULES NEW_DIR or --verify DIR")
    print(json.dumps(verify(*args.paths) if args.verify else run(*args.paths), ensure_ascii=False))
