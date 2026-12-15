"""Trace each plotted mark back to immutable input record numbers."""
import csv
import hashlib
import json
import shutil
import sqlite3
import sys
import warnings
from datetime import datetime
from pathlib import Path


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
    tmp.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path, plan):
    if plan.get("table"):
        table = '"' + plan["table"].replace('"', '""') + '"'
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
            cur = db.execute("SELECT * FROM " + table)
            names = [d[0] for d in cur.description]
            rows = [dict(zip(names, row)) for row in cur]
    elif path.suffix.lower() == ".json":
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
        if plan.get("key"):
            rows = rows[plan["key"]]
        names = list(rows[0])
    else:
        with path.open(encoding="utf-8-sig", newline="") as f:
            cur = csv.DictReader(f, delimiter=plan.get("delimiter", ","))
            names, rows = cur.fieldnames, list(cur)
    if not rows or not names or len(names) != len(set(names)) or any(None in r for r in rows):
        raise ValueError("empty, duplicate headers or malformed records")
    return names, rows


def prepare(p, names, rows, log):
    import numpy as np
    from matplotlib.dates import date2num
    x, y, g, c = p["x"], p["y"], p.get("group"), p.get("color")
    ys = y if isinstance(y, list) else [y]
    mode = p["kind"]
    if mode not in ("scatter", "trend", "mean") or not ys or len(set(ys)) != len(ys):
        raise ValueError("invalid kind or y fields")
    if (isinstance(y, list) and g) or (c and (mode != "scatter" or g or len(ys) > 1)):
        raise ValueError("use one grouping channel or continuous scatter color")
    if p.get("date") and mode != "trend":
        raise ValueError("date format requires trend")
    for key in [x, *ys, g, c]:
        if key is not None and key not in names:
            raise KeyError(key)
    seen, items, gaps = {}, [], set()
    missing = set(p.get("missing", ["", "NA", "N/A", "null", "NaN"]))
    for i, row in enumerate(rows, 1):
        token = json.dumps(row, sort_keys=True)
        if token in seen:
            log["duplicates_kept"].append([i, seen[token]])
        seen.setdefault(token, i)
        for col in ys:
            try:
                def value(k):
                    v = row.get(k)
                    if v is None or str(v).strip() in missing:
                        raise ValueError("missing " + k)
                    return str(v).strip()

                a = value(x)
                if p.get("date"):
                    a = float(date2num(datetime.strptime(a, p["date"])))
                elif mode != "mean":
                    a = float(a)
                group = value(g) if g else (col if len(ys) > 1 else "")
                try:
                    b = float(value(col))
                    if not np.isfinite(b):
                        raise ValueError("nonfinite y")
                except (ValueError, OverflowError):
                    if mode == "trend":
                        gaps.add((group, a))
                    raise
                z = float(value(c)) if c else None
                if not np.isfinite([b, z if c else 0, a if mode != "mean" else 0]).all():
                    raise ValueError("nonfinite")
                items.append((group, a, b, z, i, col))
            except (ValueError, OverflowError) as e:
                log["excluded"].append([i, col, str(e)])
    if not items:
        raise ValueError("no usable observations")
    groups = list(dict.fromkeys(t[0] for t in items))
    cats = list(dict.fromkeys(t[1] for t in items)) if mode == "mean" else []
    if len(groups) > 5 or len(cats) > 10:
        raise ValueError("split into labeled panels; excessive categories")
    marks = []
    for j, group in enumerate(groups):
        part = [t for t in items if t[0] == group]
        q1, q3 = np.percentile([t[2] for t in part], [25, 75])
        if len(part) >= 4 and not cats:
            log["iqr_flags_kept"][group] = [t[4] for t in part if
                t[2] < q1 - 1.5*(q3-q1) or t[2] > q3 + 1.5*(q3-q1)]
        if mode == "trend":
            part.sort(key=lambda t: t[1])
            if len(set(t[1] for t in part)) != len(part):
                raise ValueError("duplicate time within series; resolve replicate rule")
        buckets = [[t for t in part if t[1] == k] for k in cats] if cats else [[t] for t in part]
        for k, bucket in enumerate(buckets):
            if not bucket:
                continue
            _, a, b, z, _, col = bucket[0]
            vals = [t[2] for t in bucket]
            xx = k + (j-(len(groups)-1)/2)*0.7/len(groups) if cats else a
            gap = mode == "trend" and k > 0 and any(
                series == group and part[k-1][1] < time < a for series,time in gaps)
            marks.append(dict(break_before=gap, group=group, field=col, source_x=a, x=xx, y=float(np.mean(vals)),
                              color=z, rows=[t[4] for t in bucket], n=len(vals),
                              sd=float(np.std(vals, ddof=1)) if cats and len(vals)>1 else None))
    return marks, groups, cats


def check(actual, expected):
    import numpy as np
    np.testing.assert_allclose(actual, expected, rtol=1e-10, atol=1e-12)


def render(p, marks, groups, cats, out, notes):
    import matplotlib as mpl
    mpl.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.dates as dates
    from matplotlib import font_manager as fm
    import numpy as np
    from PIL import Image
    w, h, dpi = p.get("width_mm", 89), p.get("height_mm", 76), p.get("dpi", 320)
    if not (60 <= w <= 300 and 50 <= h <= 300 and 300 <= dpi <= 600):
        raise ValueError("size outside supported range")
    available = {f.name for f in fm.fontManager.ttflist}
    font = next((f for f in [p.get("font"), "Noto Sans CJK SC", "Source Han Sans SC",
                             "Microsoft YaHei", "SimHei", "WenQuanYi Zen Hei",
                             "DejaVu Sans"] if f in available), "DejaVu Sans")
    if p.get("font") and p["font"] != font:
        notes.append("font fallback: " + font)
    mpl.rcParams.update({"font.family": font, "font.size": 9, "pdf.fonttype": 42,
                         "axes.unicode_minus": False, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.linewidth": .7})
    fig, ax = plt.subplots(figsize=(w/25.4, h/25.4), dpi=dpi, layout="constrained")
    ax.set(xlabel=p["xlabel"], ylabel=p["ylabel"])
    ax.set_title(p.get("panel", "A") + "   " + p["title"], loc="left", fontsize=10, weight="bold")
    ax.grid(axis="y", color="#dddddd", linewidth=.5)
    ax.set_axisbelow(True)
    mode = p["kind"]
    styles, limits = {}, None
    for j, name in enumerate(groups):
        subset = [m for m in marks if m["group"] == name]
        xx, yy = [[m[k] for m in subset] for k in ["x", "y"]]
        color, marker = ["#006296", "#B44900", "#00755A", "#783D81", "#333333"][j], "os^DX"[j]
        styles[name] = dict(marker=marker, color=color, n=sum(m["n"] for m in subset))
        label = name + " (n=" + str(styles[name]["n"]) + ")"
        if mode == "scatter":
            if p.get("color"):
                z = [m["color"] for m in subset]
                if min(z) == max(z):
                    raise ValueError("constant color field")
                art = ax.scatter(xx, yy, c=z, cmap="viridis", s=13, linewidths=0)
                cb = fig.colorbar(art, ax=ax, label=p["colorlabel"])
                limits = list(map(float, art.get_clim()))
                check(limits, [min(z), max(z)])
                check(art.get_array(), z)
                styles[name]["color"] = "viridis"
            else:
                art = ax.scatter(xx, yy, color=color, marker=marker, s=17, alpha=.75,
                                 linewidths=.35, edgecolors="white", label=label)
            check(art.get_offsets(), np.column_stack([xx, yy]))
        else:
            style = ["-", "--", "-.", ":", (0, (5, 2, 1, 2))][j]
            coords = []
            for m in subset:
                if m["break_before"]:
                    coords.append((np.nan,np.nan))
                coords.append((m["x"],m["y"]))
            line, = ax.plot(*zip(*coords), marker=marker, color=color, ms=4, lw=1,
                            ls="none" if cats else style, label=label)
            check(line.get_xydata(), coords)
            for m in subset:
                if m["sd"] is not None:
                    a, b, s = m["x"], m["y"], m["sd"]
                    bar = ax.errorbar(a, b, yerr=s, fmt="none", capsize=3, color=color, lw=.9)
                    check(bar.lines[2][0].get_segments()[0], [[a, b-s], [a, b+s]])
    if cats:
        ax.set_xticks(range(len(cats)), cats)
        ax.set_xlim(-.5, len(cats)-.5)
    if p.get("date"):
        ticks = dates.AutoDateLocator(minticks=3, maxticks=5)
        ax.xaxis.set_major_locator(ticks)
        ax.xaxis.set_major_formatter(dates.ConciseDateFormatter(ticks))
    if groups != [""]:
        ax.legend(loc="upper center", bbox_to_anchor=(.5, -.24), ncol=min(2,len(groups)),
                  frameon=False, fontsize=8, title=p.get("group"))
    if ax.get_legend():
        assert [t.get_text() for t in ax.get_legend().get_texts()] == [
            f"{g} (n={styles[g]['n']})" for g in groups]
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    for axis in fig.axes:
        bbox = axis.get_tightbbox(renderer)
        if min(bbox.x0,bbox.y0) < -1 or bbox.x1 > fig.bbox.width+1 or bbox.y1 > fig.bbox.height+1:
            notes.append("possible clipping")
        for labels in [axis.get_xticklabels(), axis.get_yticklabels()]:
            boxes = [t.get_window_extent(renderer) for t in labels if t.get_text()]
            if any(a.overlaps(b) for a,b in zip(boxes, boxes[1:])):
                notes.append("tick overlap")
    fig.savefig(out/"figure.png")
    fig.savefig(out/"figure.pdf", metadata={"CreationDate": None})
    with Image.open(out/"figure.png") as im:
        check(im.size, [int(w/25.4*dpi), int(h/25.4*dpi)])
        im.convert("L").save(out/"gray.png")
        rgb = np.asarray(im.convert("RGB"), dtype=float)/255
        linear = np.where(rgb<=.04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)
        matrix = [[.367322,.860646,-.227968],[.280085,.672501,.047413],[-.011820,.042940,.968881]]
        sim = np.clip(linear @ np.array(matrix).T, 0, 1)
        srgb = np.where(sim<=.0031308, 12.92*sim, 1.055*sim**(1/2.4)-.055)
        Image.fromarray(np.round(255*srgb).astype("uint8")).save(out/"deutan.png")
        pixels = im.size
    audit = dict(font=font, size_mm=[w,h], pixels=pixels, dpi=dpi, styles=styles,
                 scales=[ax.get_xscale(),ax.get_yscale()], color_limits=limits,
                 ticks=[[t.get_text() for t in labels] for labels in
                        [ax.get_xticklabels(), ax.get_yticklabels()]],
                 bounds=list(map(float, [*ax.get_xlim(), *ax.get_ylim()])),
                 checked_marks=len(marks), matplotlib=mpl.__version__, numpy=np.__version__)
    plt.close(fig)
    return audit


def fields(contract):
    if isinstance(contract, list):
        return [v if isinstance(v,str) else v["name"] for v in contract]
    if isinstance(contract, dict):
        if "properties" in contract:
            return list(contract["properties"])
        for key in ("required_fields","fields","required"):
            if key in contract and isinstance(contract[key], (list,dict)):
                return fields(contract[key])
        return list(contract)
    raise ValueError("inspect contract manually")


def run(plan, out):
    out.mkdir(parents=True, exist_ok=False)
    notes = []
    log = dict(excluded=[], duplicates_kept=[], iqr_flags_kept={})
    result = dict(status="partial", case_id=None, uncertainty=notes, changes=log,
                  python=sys.version, sources=[], output_contract={})
    report = out/"result.json"
    save(report, result)
    try:
        p = json.loads(plan.read_text(encoding="utf-8-sig"))
        case = p.get("case", {})
        result["case_id"] = case.get("case_id")
        if p.get("case_file"):
            case = json.loads((plan.parent/p["case_file"]).read_text(encoding="utf-8-sig"))
            result["case_id"] = case["case_id"]
        contract = case.get("output_contract", {})
        result["output_contract"] = contract
        keys = fields(contract)
        for key in keys:
            result.setdefault(key, None)
        save(report,result)
        src = (plan.parent/p["source"]).resolve()
        data = out/("input"+src.suffix)
        shutil.copyfile(src, data)
        shutil.copyfile(__file__, out/"plot.py")
        result["sources"].append(dict(path=p["source"], table=p.get("table"), sha256=digest(data)))
        p.pop("case_file", None)
        p.setdefault("citation", src.name)
        save(out/"plan.json", dict(p, source=data.name, case=dict(case_id=result["case_id"], output_contract=contract)))
        names, rows = read(data,p)
        result["records"] = len(rows)
        save(out/"records.json",rows)
        marks, groups, cats = prepare(p,names,rows,log)
        save(out/"marks.json",marks)
        save(report,result)
        if log["excluded"]:
            notes.append("excluded invalid observations; review changes")
        if cats and any(m["n"] == 1 for m in marks):
            notes.append("singleton: SD undefined")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("once")
            audit = render(p, marks, groups, cats, out, notes)
        notes.extend(sorted({str(t.message) for t in caught if issubclass(t.category, UserWarning)}))
        save(out/"audit.json",audit)
        rule = {"scatter":"One point per valid observation; coincident points can overlap.",
                "trend":"Observations sorted by x; lines break at explicit invalid y with known x.",
                "mean":"Arithmetic mean +/- one sample SD (n-1); no bar for n=1."}[p["kind"]]
        counts = ", ".join(f"{k or 'all'} n={v['n']}" for k,v in audit["styles"].items())
        cap = (p.get("panel","A")+". "+p["title"]+". X: "+p["xlabel"]+"; Y: "+p["ylabel"]+
               ". "+rule+" "+counts+". "+str(len(log["excluded"]))+
               " excluded observations. Duplicates retained. Linear axes. No inference.")
        if p.get("color"):
            cap += " Viridis: "+p["colorlabel"]+" "+str(audit["color_limits"])+"."
        if p.get("group"):
            cap += " Group: "+p["group"]+"."
        cap += " Source: "+p.get("citation",src.name)+"."
        (out/"caption.txt").write_text(cap+"\n", encoding="utf8")
        result.update(figure="figure.png", pdf="figure.pdf", caption=cap, code="plot.py",
                      evidence=["records.json","marks.json","audit.json","plan.json"],
                      observations=sum(m["n"] for m in marks), checks=audit)
        pending = [k for k in keys if result[k] is None]
        if pending:
            notes.append("agent must complete: "+", ".join(pending))
        if contract:
            notes.append("verify original contract types and task before finalization")
        result["status"] = "partial" if notes else "ok"
    except Exception as e:
        result["status"] = "partial" if (out/"marks.json").exists() else "failed"
        notes.append(type(e).__name__+": "+str(e))
        raise
    finally:
        save(report, result)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
