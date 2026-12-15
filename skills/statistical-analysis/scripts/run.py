"""Inspect materials, then execute a reviewed JSON analysis plan."""

import argparse
import csv
import hashlib
import html
import json
import math
import platform
import shutil
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path


def encode(obj):
    if hasattr(obj, "item"):
        return obj.item()
    return str(obj)


def save(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(obj, ensure_ascii=False, allow_nan=False, default=encode, indent=2),
        encoding="utf8",
    )
    temp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def database(path):
    c = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    c.execute("pragma query_only=on")
    c.execute("pragma trusted_schema=off")
    return c


def tables(c):
    return {
        t: [
            list(r)
            for r in c.execute(
                "SELECT name,type,[notnull],pk FROM pragma_table_info(?)", (t,)
            )
        ]
        for (t,) in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def load(root, p, src):
    path = (root / p["file"]).resolve()
    if not path.is_relative_to(root):
        raise ValueError("材料路径越界")
    src.update(file=str(path.relative_to(root)), sha256=digest(path))
    ext = path.suffix.lower()
    if ext in (".db", ".sqlite", ".sqlite3"):
        with database(path) as c:
            src["schema"] = tables(c)
            t = p["table"]
            if t not in src["schema"]:
                raise ValueError("找不到指定表")
            sql = 'SELECT * FROM "' + t.replace('"', '""') + '"'
            src["sql"] = sql
            cur = c.execute(sql)
            heads = [x[0] for x in cur.description]
            rows = list(cur)
            src["observed_types"] = {
                k: dict(Counter(type(x[i]).__name__ for x in rows))
                for i, k in enumerate(heads)
            }
    elif ext == ".xlsx":
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        sheet = book[p["sheet"]]
        src["sheet"] = sheet.title
        it = sheet.values
        heads = list(next(it))
        rows = list(it)
        book.close()
    elif ext == ".json":
        data = read(path)
        for key in p.get("keys", []):
            data = data[key]
        heads = list(dict.fromkeys(k for row in data for k in row))
        rows = [[row.get(k) for k in heads] for row in data]
    else:
        with path.open(encoding=p.get("encoding", "utf-8-sig"), newline="") as f:
            it = csv.reader(
                f, delimiter=p.get("delimiter", "\t" if ext == ".tsv" else ",")
            )
            heads = next(it) if "headers" not in p else p["headers"]
            rows = list(it)
    if (
        len(set(heads)) != len(heads)
        or not all(heads)
        or any(len(x) != len(heads) for x in rows)
    ):
        raise ValueError("列名重复、空列名或记录宽度不一致")
    src["columns"] = heads
    if not rows:
        raise ValueError("空表")
    return [dict(zip(heads, x)) for x in rows]


def clean(rows, p, audit):
    mode = p["design"]
    if mode not in ("describe", "paired", "independent", "association"):
        raise ValueError("设计未知")
    paired = mode == "paired"
    corr = mode == "association"
    key = p.get("id")
    g = p.get("group")
    y = p["y"]
    x = p.get("x")
    if paired and not key:
        raise ValueError("需配对 ID")
    if mode in ("paired", "independent") and not g:
        raise ValueError("需分组字段")
    if corr and (not x or x == y or g):
        raise ValueError("需不同的 x/y 且不分组")
    for col in (key, g, x, y):
        if col and col not in rows[0]:
            raise ValueError("字段不存在 " + col)
    missing = {
        str(v).strip().casefold()
        for v in p.get("missing", ["", "NA", "N/A", "null", "?"])
    }

    def token(v):
        s = "" if v is None else str(v).strip()
        return "" if s.casefold() in missing else s

    levels = [str(v) for v in p.get("levels", [])] if g else ["all"]
    if g and not levels:
        levels = sorted(set(token(r[g]) for r in rows) - {""})
    if (
        len(set(levels)) != len(levels)
        or not levels
        or (paired and len(levels) != 2)
        or (mode == "independent" and len(levels) < 2)
    ):
        raise ValueError("组别数或顺序不合法")
    if len(levels) > 12:
        raise ValueError("组过多，请预指定比较族")
    seen = set()
    units = defaultdict(list)
    for i, r in enumerate(rows, 1):
        level = token(r[g]) if g else "all"
        uid = token(r[key]) if key else str(i)
        rec = dict(record=i, id=uid, level=level, flags=[], reason="included")
        audit.append(rec)
        sig = tuple(r.values())
        if sig in seen:
            rec["flags"].append("exact_repeat")
        seen.add(sig)
        if not uid or not level:
            rec["reason"] = "missing_key"
        elif level not in levels:
            rec["reason"] = "outside_scope"
        elif "exact_repeat" in rec["flags"] and p.get("deduplicate", False):
            rec["reason"] = "duplicate"
        else:
            if key:
                units[(uid, level if paired else "")].append(rec)
            for name, col in [("y", y), ("x", x)] if corr else [("y", y)]:
                s = token(r[col])
                if not s:
                    rec["reason"] = "missing_" + name
                    break
                try:
                    v = float(s)
                    if not math.isfinite(v):
                        raise ValueError()
                    rec[name] = v
                except ValueError:
                    rec["reason"] = "invalid_" + name
                    break
    for cluster in units.values():
        if len(cluster) > 1:
            for r in cluster:
                r["reason"] = "ambiguous_id"
    if paired:
        counts = Counter(r["id"] for r in audit if r["reason"] == "included")
        for r in audit:
            if r["reason"] == "included" and counts[r["id"]] != 2:
                r["reason"] = "incomplete_pair"
    data = [r for r in audit if r["reason"] == "included"]
    if paired:
        data.sort(key=lambda r: r["id"])
    import numpy as np

    for level in levels:
        subset = [r for r in data if r["level"] == level]
        if len(subset) < 4:
            continue
        for col in ["x", "y"] if corr else ["y"]:
            q, h = np.percentile([r[col] for r in subset], [25, 75])
            for r in subset:
                if not q - 1.5 * (h - q) <= r[col] <= h + 1.5 * (h - q):
                    r["flags"].append("IQR_" + col)

    def arrays(records):
        if corr:
            return {
                k: np.array([r[c] for r in records], float)
                for k, c in [(x, "x"), (y, "y")]
            }
        return {
            k: np.array([r["y"] for r in records if r["level"] == k], float)
            for k in levels
        }

    flagged = {r["id"] for r in data if any(f.startswith("IQR") for f in r["flags"])}
    return (
        data,
        arrays(data),
        arrays([r for r in data if r["id"] not in flagged]) if flagged else None,
    )


def plot(groups, corr, path, p):
    items = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="820" height="420" viewBox="0 0 820 420">',
        '<rect width="100%" height="100%" fill="white"/>',
    ]

    def label(x, y, text):
        items.append(
            f'<text x="{x}" y="{y}" font-size="12">{html.escape(str(text))}</text>'
        )

    xs = list(groups.values())[0] if corr else None
    if corr:
        minx, span = min(xs), max(xs) - min(xs) or 1
    series = list(groups.values())[1:] if corr else list(groups.values())
    vals = [v for s in series for v in s]
    low, high = min(vals), max(vals)

    def sy(v):
        return 340 - 300 * (v - low) / (high - low or 1)

    for i in range(6):
        v = low + (high - low) * i / 5
        label(5, sy(v), f"{v:.4g}")
        items.append(f'<path d="M85 {sy(v)} H795" stroke="#dde5eb"/>')
    if p["design"] == "paired":
        for j, (a, b) in enumerate(zip(*series)):
            x = 85 + 710 / 4 + ((j * 17) % 31 - 15)
            items.append(
                f'<path d="M{x} {sy(a)} L{x + 355} {sy(b)}" stroke="#006f80" opacity=".2"/>'
            )
    for i, (k, s) in enumerate(groups.items()):
        if corr and i == 0:
            continue
        center = 85 + 710 * (i + 0.5) / len(series)
        if not corr:
            label(center - 24, 370, k)
        for j, v in enumerate(s):
            x = (
                85 + 710 * (xs[j] - minx) / span
                if corr
                else center + ((j * 17) % 31 - 15)
            )
            items.append(
                f'<circle cx="{x:.2f}" cy="{sy(v):.2f}" r="3" fill="#006f80" opacity=".45"/>'
            )
        if not corr and len(s):
            import statistics

            items.append(
                f'<path d="M{center - 23} {sy(statistics.median(s))} h46" stroke="#be431b" stroke-width="3"/>'
            )
    if corr:
        label(85, 370, f"{list(groups)[0]}   {minx:g} → {max(xs):g}")
    label(85, 22, f"{p['y']} ({p.get('unit', '?')})")
    if corr:
        label(85, 395, str(p.get("x_unit", "?")))
    path.write_text("".join(items) + "</svg>", encoding="utf8")


def fields(contract):
    if isinstance(contract, dict):
        names = []
        for k in (
            "properties",
            "fields",
            "required_fields",
            "required",
            "optional",
            "optional_fields",
        ):
            if isinstance(contract.get(k), (list, dict)):
                obj = contract[k]
                names.extend(list(obj) if isinstance(obj, dict) else fields(obj))
        return list(dict.fromkeys(names)) or list(contract)
    if isinstance(contract, list):
        names = []
        for item in contract:
            key = (
                item
                if isinstance(item, str)
                else next(
                    (
                        item[k]
                        for k in ("name", "key", "field")
                        if isinstance(item, dict) and k in item
                    ),
                    None,
                )
            )
            if isinstance(key, str) and key:
                names.append(key)
        return names
    return []


def render(result, p):
    s = result["statistics"]
    lines = [
        f"# {p['y']} ({p.get('unit', '?')}) · {p['design']}",
        str(p.get("question", "?")),
        str(p.get("basis", "?")),
        str(result["changes"]),
    ]
    for k, d in s["descriptive"].items():
        lines.append(
            f"- {k} · n={d['n']}，均值 {d.get('mean')}，SD {d.get('sd')}，中位数 {d.get('median')}，Q1–Q3 {d.get('q1')}–{d.get('q3')}，Shapiro p={d.get('shapiro_p')}"
        )
    for k in ("difference", "brown_forsythe_p", "global"):
        if k in s:
            lines.append(
                f"\n{k} {json.dumps(s[k], default=encode, ensure_ascii=False)}"
            )
    for r in s["contrasts"]:
        lo, hi = r["ci95"]
        interval = f"[{lo:.6g}, {hi:.6g}]" if lo is not None else "无有限界"
        unit = p["unit"] if "mean" in r["test"] or "median" in r["test"] else "无量纲"
        direction = "正相关" if p["design"] == "association" else "B 较高"
        if r["effect"] < r["null"]:
            direction = "负相关" if p["design"] == "association" else "B 较低"
        if r["effect"] == r["null"]:
            direction = "点估计等于零假设参照"
        verdict = "有统计证据" if r["holm_p"] < 0.05 else "证据不足，不能断言相同"
        lines.append(
            f"\nA={r['A']}，B={r['B']} · {r['test']}，{direction}。效应 {r['effect']:.6g} {unit}，单项 95% CI {interval} ({r['ci_method']})，统计量 {r['statistic']:.6g}，df={r['df']}，p={r['p']:.6g}，Holm p={r['holm_p']:.6g}，{verdict}。"
        )
    if "sensitivity" in result:
        lines.append(
            "去除 IQR 标记后的探索性复算（不替代主结果） "
            + json.dumps(result["sensitivity"], ensure_ascii=False, default=encode)
        )
    lines.extend(result["uncertainty"])
    return "\n\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", type=Path, default=Path("/input"))
    ap.add_argument("--out", type=Path, default=Path("/app/output"))
    ap.add_argument("--plan", type=Path)
    args = ap.parse_args()
    root = args.input.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    target = out / "result.json"
    result = dict(
        status="partial",
        sources={},
        changes={},
        uncertainty=[],
        versions=dict(python=platform.python_version(), sqlite=sqlite3.sqlite_version),
        seed=1729,
    )
    u = result["uncertainty"]
    src = result["sources"]
    names = []
    try:
        case = read(root / "case.json")
        contract = case.get("output_contract", {})
        result.update(case_id=case.get("case_id"), output_contract=contract)
        names = fields(contract)
        for k in names:
            result.setdefault(k, None)
        save(target, result)
        task = root / "task.md"
        if not task.exists():
            task = Path("task.md")
        if not task.is_file():
            u.append("缺少 task.md")
        else:
            src["task_sha256"] = digest(task)
            if not task.read_text(encoding="utf-8-sig").strip():
                u.append("空任务")
        src["case_sha256"] = digest(root / "case.json")
        if result["case_id"] is None:
            u.append("缺少 case_id")
        if not names:
            u.append("请人工解析或确认 output_contract")
        if not args.plan:
            inventory = {}
            for path in root.rglob("*"):
                if not path.is_file() or not path.resolve().is_relative_to(root):
                    continue
                record = inventory[str(path.relative_to(root))] = dict(
                    bytes=path.stat().st_size
                )
                try:
                    if path.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
                        with database(path.resolve()) as c:
                            record["schema"] = tables(c)
                    elif path.suffix.lower() in (".csv", ".tsv", ".txt", ".data"):
                        with path.open(encoding="utf-8-sig") as f:
                            record["first"] = f.readline(1000)
                except Exception as exc:
                    record["error"] = str(exc)
            save(out / "inventory.json", inventory)
            u.append("待核字典和设计并提供计划")
            save(target, result)
            return
        p = read(args.plan)
        if not isinstance(p.get("deduplicate", False), bool):
            raise ValueError("deduplicate must be boolean")
        save(out / "plan.json", p)
        for f in ("infer.py", "run.py"):
            shutil.copyfile(Path(__file__).with_name(f), out / f)
        rows = load(root, p, src)
        save(out / "raw.json", rows)
        audit = []
        data, groups, alt = clean(rows, p, audit)
        src["record_index"] = "raw.json, 1-based in query/file order"
        src["column_profile"] = {
            k: dict(
                empty=sum(row[k] is None or not str(row[k]).strip() for row in rows),
                distinct=len({str(row[k]) for row in rows}),
            )
            for k in rows[0]
        }
        save(out / "audit.json", audit)
        save(out / "clean.json", data)
        counts = dict(Counter(r["reason"] for r in audit))
        flags = dict(Counter(f for r in audit for f in r["flags"]))
        result["changes"] = dict(
            raw=len(rows),
            included=len(data),
            reasons=counts,
            flags=flags,
            effective={k: len(x) for k, x in groups.items()},
        )
        save(target, result)
        import numpy as np
        import scipy
        from infer import analyze

        result["plan"] = p
        result["versions"].update(numpy=np.__version__, scipy=scipy.__version__)
        mode = p["design"]
        for k in ("unit", "observation", "question", "basis"):
            if not str(p.get(k) or "").strip() or str(p[k]).lower() in (
                "?",
                "unknown",
                "未知",
            ):
                u.append("待确认 " + k)
        if mode == "association" and p.get("x_unit") in (
            None,
            "",
            "?",
            "unknown",
            "未知",
        ):
            u.append("待确认 x 单位")
        if counts.get("ambiguous_id"):
            u.append("重键冲突，请核对原表")
        if (
            flags.get("exact_repeat")
            and not p.get("repeat_policy")
            and not p.get("deduplicate")
        ):
            u.append("请确认重复值是否独立")
        if len(data) < 0.6 * (
            len(rows) - counts.get("outside_scope", 0) - counts.get("duplicate", 0)
        ):
            u.append("有效记录不足范围内六成，核对选择偏差")
        if any(not len(x) for x in groups.values()):
            u.append("存在空组")
        if any(r["reason"] == "invalid_y" or r["reason"] == "invalid_x" for r in audit):
            u.append("存在非数值或混合单位，核实后再推断")
        if mode != "describe" and p.get("independent_units") is not True:
            u.append("未确认观测单位之间独立")
        if data:
            plot(groups, mode == "association", out / "plot.svg", p)
            result["chart"] = "plot.svg"
        method = p.get("method", "auto")
        selected = "describe" if u else mode
        s = result["statistics"] = analyze(groups, selected, method)
        if alt is not None:
            fixed = method
            if method == "auto" and s["contrasts"]:
                fixed = "rank" if s["contrasts"][0]["df"] is None else "parametric"
            result["sensitivity"] = analyze(alt, selected, fixed)
        u.extend(s["warnings"])
        result["artifacts"] = [
            "raw.json",
            "audit.json",
            "clean.json",
            "plan.json",
            "run.py",
            "infer.py",
            "report.md",
        ] + (["plot.svg"] if data else [])
        if not u:
            result["status"] = "ok"
        if any(c["df"] is None for c in s["contrasts"]):
            u.append(
                "秩检验针对分布或符号，效应区间与检验不一定互为反演，零差值不计入符号检验。"
            )
        if flags:
            u.append(
                "已标记重复或极端记录，按审计表核对。IQR 仅作筛查，敏感性结果须与主分析使用相同口径。"
            )
        if any(d["n"] < 5 for d in s["descriptive"].values()):
            u.append("极小样本，正态性诊断低功效；重抽区间仅供探索。")
        if mode == "association":
            u.append("检查散点的线性、单调性、重复测量和潜在混杂。")
        if s.get("brown_forsythe_p", 1) < 0.05:
            u.append("方差齐性存疑，不合并方差；秩差异也可能来自离散程度。")
        if any(
            d.get("shapiro_p") is not None and d["shapiro_p"] < 0.05
            for d in (
                [s["difference"]] if "difference" in s else s["descriptive"].values()
            )
        ):
            u.append("有偏离正态的信号，请结合样本量和图形核对。")
        u.append(
            "独立性与缺失机制须由研究设计确认。关联不推因果，实际重要性需领域阈值。区间针对总体参数，未校正多重性。小样本、偏态与重抽退化会影响覆盖率。"
        )
        result["interpretation"] = render(result, p)
        save(target, result)
        (out / "report.md").write_text(result["interpretation"], encoding="utf8")
        for k, path in p.get("map", {}).items():
            if k not in names or k in (
                "case_id",
                "output_contract",
                "status",
                "sources",
                "uncertainty",
                "changes",
            ):
                continue
            v = result
            try:
                if not path:
                    raise ValueError("empty path")
                for key in path:
                    v = v[key]
            except (KeyError, IndexError, TypeError, ValueError):
                u.append("无法映射 " + k)
                result["status"] = "partial"
                continue
            result[k] = v
        missing = [k for k in names if result.get(k) is None]
        if missing:
            result["status"] = "partial"
            u.append("未填契约字段 " + str(missing))
        save(target, result)
        print(result["status"], target)
    except Exception as exc:
        result["status"] = "partial" if result.get("changes") else "failed"
        u.append(type(exc).__name__ + ": " + str(exc))
        for k in ("statistics", "sensitivity"):
            try:
                json.dumps(result.get(k), allow_nan=False, default=encode)
            except ValueError:
                result.pop(k, None)
        save(target, result)
        print(u[-1], file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
