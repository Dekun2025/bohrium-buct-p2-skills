"""Rebind verified content to real OOXML layouts. Python 3.10+."""

import argparse

if __package__:
    from . import slide_ops as ops
else:
    import slide_ops as ops
import hashlib
import io
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
    tmp.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compact(text):
    return "".join(text.split())


def box(s):
    return tuple(getattr(s, k) for k in ("left", "top", "width", "height"))


def describe(s):
    d = {"id": s.shape_id, "name": s.name, "box_emu": box(s), "type": str(s.shape_type)}
    if s.is_placeholder:
        f = s.placeholder_format
        d.update(idx=f.idx, role=str(f.type), local_geometry=bool(s._element.xpath("./p:spPr/a:xfrm")))
    if s.has_text_frame:
        d["text"] = s.text
    if s.has_table:
        d["cells"] = [[c.text for c in row.cells] for row in s.table.rows]
    if s.has_chart or s._element.tag.endswith("}pic"):
        try:
            d.update(ops.shape_data(s))
        except Exception as exc:
            d["inspect_error"] = str(exc)
    if hasattr(s, "shapes"):
        d["children"] = [describe(k) for k in s.shapes]
    return d


def chain(layout):
    from lxml import etree as et
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT

    m = layout.slide_master
    theme = m.part.part_related_by(RT.THEME)
    xml = et.fromstring(theme.blob)
    return {
        "layout": str(layout.part.partname),
        "master": str(m.part.partname),
        "theme": str(theme.partname),
        "theme_hash": hashlib.sha256(theme.blob).hexdigest(),
        "fonts": xml.xpath('//*[local-name()="latin" or @script="Hans" or local-name()="ea"]/@typeface'),
        "colors": xml.xpath('//*[local-name()="clrScheme"]/*/*/@val'),
    }


def inventory(p):
    return {
        "size": [p.slide_width, p.slide_height],
        "masters": [
            {
                "shapes": [describe(x) for x in m.shapes],
                "layouts": [
                    dict(
                        key=[i, j],
                        name=l.name,
                        **chain(l),
                        slots=[describe(s) for s in l.placeholders],
                        fixed=[describe(s) for s in l.shapes if not s.is_placeholder],
                    )
                    for j, l in enumerate(m.slide_layouts)
                ],
            }
            for i, m in enumerate(p.slide_masters)
        ],
        "slides": [
            dict(
                page=i + 1,
                **chain(s.slide_layout),
                objects=[describe(x) for x in s.shapes],
                notes=s.notes_slide.notes_text_frame.text
                if s.has_notes_slide and s.notes_slide.notes_text_frame
                else "",
            )
            for i, s in enumerate(p.slides)
        ],
    }


def verify(root, source):
    path = root / source["file"]
    if path.suffix.lower() == ".pdf":
        import fitz

        with fitz.open(path) as doc:
            n = source["page"]
            if not 1 <= n <= len(doc):
                raise ValueError("PDF page outside source")
            text = doc[n - 1].get_text()
    elif "line" in source:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        if not 1 <= source["line"] <= len(lines):
            raise ValueError("Invalid source line")
        text = lines[source["line"] - 1]
    else:
        if not source.get("locator"):
            raise ValueError("Missing source locator")
        return dict(source, sha256=digest(path), literal_match=None)
    q = compact(source["quote"])
    chars = [i for i, c in enumerate(text) if not c.isspace()]
    i = compact(text).find(q) if q else -1
    excerpt = text[max(0, chars[i] - 80) : chars[i + len(q) - 1] + 121] if i >= 0 else None
    return dict(source, sha256=digest(path), literal_match=i >= 0, source_excerpt=excerpt)


def visual(slide, target, spec, obj, root, row):
    from PIL import Image
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    x, y, w, h = box(target)
    if obj is not None and obj.has_table:
        cells = [[c.text for c in r.cells] for r in obj.table.rows]
        if any(c.is_merge_origin for c in obj.table.iter_cells()):
            raise ValueError("Merged cells require explicit remapping")
    else:
        cells = spec.get("cells")
    if cells:
        frame = slide.shapes.add_table(len(cells), len(cells[0]), x, y, w, h)
        table = frame.table
        if "widths" in spec:
            ops.distribute(table.columns, "width", w, spec["widths"])
        for i, line in enumerate(cells):
            if len(line) != len(cells[0]):
                raise ValueError("Ragged table")
            for j, v in enumerate(line):
                table.cell(i, j).text = str(v)
                ops.style_text(table.cell(i, j).text_frame, spec)
        row["cells"] = cells
    elif "series" in spec:
        data = CategoryChartData()
        data.categories = spec["categories"]
        for label, values in spec["series"].items():
            if len(values) != len(data.categories):
                raise ValueError("Series length mismatch")
            data.add_series(label, values)
        frame = slide.shapes.add_chart(getattr(XL_CHART_TYPE, spec["kind"]), x, y, w, h, data)
        chart = frame.chart
        chart.has_legend = len(spec["series"]) > 1
        if spec["kind"].startswith(("COLUMN_", "BAR_")):
            values = [v for series in spec["series"].values() for v in series if v is not None]
            if min(values) >= 0:
                chart.value_axis.minimum_scale = 0
            elif max(values) <= 0:
                chart.value_axis.maximum_scale = 0
            row["changes"].append("Include zero on bar value axis")
        row["chart_data"] = spec
    else:
        if obj is not None:
            if obj.shape_type != MSO_SHAPE_TYPE.PICTURE and not obj._element.tag.endswith("}pic"):
                raise ValueError("Use verified data for charts or an original picture")
            blob = obj.image.blob
            if any((obj.crop_left, obj.crop_top, obj.crop_bottom, obj.crop_right, obj.rotation)):
                row["warnings"].append("Original image used without starter crop or rotation")
        else:
            blob = (root / spec["file"]).read_bytes()
        with Image.open(io.BytesIO(blob)) as im:
            a, b = im.size
        frame = slide.shapes.add_picture(io.BytesIO(blob), *ops.fit([x, y, w, h], (a, b)))
    target._element.getparent().remove(target._element)
    return frame


def build(root, plan, out, rows):
    from pptx import Presentation
    from pptx.util import Pt

    p = Presentation(root / plan["template"])
    start = Presentation(root / plan["starter"]) if plan.get("starter") else None
    ids = p.slides._sldIdLst
    for entry in list(ids):
        p.part.drop_rel(entry.rId)
        ids.remove(entry)
    for i, page in enumerate(plan["pages"], 1):
        row = {
            "page": i,
            "seconds": page["seconds"],
            "start": page.get("start"),
            "changes": list(page.get("changes", [])),
            "source_specs": page.get("sources", []),
            "mapping": [],
            "warnings": [],
            "omitted": page.get("omitted", {}),
        }
        warn = row["warnings"].append
        parts = list(ops.entries(page))
        if len({k for k, _, _ in parts}) != len(parts):
            raise ValueError(f"Duplicate object key on slide {i}")
        if not any(role == "title" for _, role, _ in parts):
            warn("Missing title")
        key, layout = ops.choose(p, page, parts, warn)
        row["layout_key"] = key
        row["layout_name"] = layout.name
        slide = p.slides.add_slide(layout)
        rows.append(row)
        original = {}
        if start:
            n = page.get("start") or 0
            if 1 <= n <= len(start.slides):
                original = {s.shape_id: s for s in start.slides[n - 1].shapes}
            else:
                warn("Missing or invalid starter page")
        slots = ops.usable(slide)
        matches = ops.allocate(slots[:], parts)
        used = set()
        for name, role, spec in parts:
            target = matches.get(name)
            src = spec.get("shape")
            obj = original.get(src)
            if src is not None and obj is None:
                warn(f"{name}: unknown source shape {src}")
            if "box" in spec:
                target = slide.shapes.add_textbox(*(Pt(v) for v in spec["box"]))
                row["changes"].append(name + " uses explicit coordinates")
                idx = None
            elif target is not None:
                idx = target.placeholder_format.idx
            else:
                warn(f"{name}: no slot, select another layout or supply box")
                continue
            m = {
                "key": name,
                "role": role,
                "shape": src,
                "idx": idx,
                "box": box(target),
                "style": {k: spec[k] for k in ops.STYLE if k in spec},
            }
            if role == "visual":
                m.update(ref=spec.get("ref", ""), asset=spec.get("file"))
                previous = {s.shape_id for s in slide.shapes}
                try:
                    target = visual(slide, target, spec, obj, root, row)
                except Exception as exc:
                    warn("Visual unavailable: " + str(exc))
                    for shape in list(slide.shapes):
                        if shape.shape_id not in previous or (
                            idx is None and shape.shape_id == target.shape_id
                        ):
                            shape._element.getparent().remove(shape._element)
                    continue
            else:
                text = spec.get("text", getattr(obj, "text", ""))
                target.text = text
                ops.style_text(target.text_frame, spec)
                used.add(target.shape_id)
            m["id"] = target.shape_id
            row["mapping"].append(m)
        for slot in slots:
            parent = slot._element.getparent()
            if parent is not None and slot.shape_id not in used:
                parent.remove(slot._element)
        row["unmapped"] = sorted(set(original) - {m["shape"] for m in row["mapping"]})
        pending = [v for v in row["unmapped"] if not str(row["omitted"].get(str(v), "")).strip()]
        if pending:
            warn(f"Explain or recover omitted starter objects {pending}")
        notes = slide.notes_slide.notes_text_frame
        if notes is not None:
            notes.text = page.get("notes", "")
        row["build_warnings"] = row["warnings"][:]
    p.save(out / "deck.pptx")


def audit_deck(out, root, rows):
    from pptx import Presentation

    with ZipFile(out / "deck.pptx") as z:
        if z.testzip():
            raise ValueError("Corrupt package")
    p = Presentation(out / "deck.pptx")
    audit = inventory(p)
    for row, s in zip(rows, audit["slides"], strict=True):
        row["warnings"] = row["build_warnings"][:]
        warn = row["warnings"].append
        row["sources"] = ops.sources(root, row["source_specs"], verify, warn)
        row["notes"] = s["notes"]
        if not row["sources"] or not row["notes"].strip():
            warn("Incomplete evidence or narration")
        if row["seconds"] <= 0:
            warn("Check speaking time")
        objects = {o["id"]: o for o in s["objects"]}
        for old in ("pdf", "title", "body", "image", "cells", "chart_data"):
            row.pop(old, None)
        for m in row["mapping"]:
            m.pop("pdf_lines", None)
            obj = objects[m["id"]]
            m["actual_box"] = obj["box_emu"]
            m["actual"] = {k: obj[k] for k in ("text", "image", "cells", "chart") if k in obj}
            if "text" in obj:
                if m["role"] in ("title", "body"):
                    row[m["role"]] = obj["text"]
                if not obj["text"].strip():
                    warn("Empty " + m["key"])
            if "image" in obj:
                row.setdefault("image", obj["image"])
            if "cells" in obj:
                row.setdefault("cells", obj["cells"])
            if "chart" in obj:
                row.setdefault("chart_data", obj["chart"])
            if "inspect_error" in obj:
                warn(obj["inspect_error"])
        visible = " ".join(o.get("text", "") for o in objects.values())
        quotes = " ".join(
            str(t.get("quote", "")) + " " + str(t.get("locator", "")) for t in row["sources"]
        )
        for m in row["mapping"]:
            if m["role"] == "visual":
                ref = m["ref"]
                token = re.escape(ref) + r"(?![0-9A-Za-z])"
                if not ref or not re.search(token, visible, re.IGNORECASE):
                    warn("Review visible reference for " + m["key"])
                if not ref or not re.search(token, quotes, re.IGNORECASE):
                    warn("Review source reference for " + m["key"])
        row["layout_name"] = p.slides[row["page"] - 1].slide_layout.name
        row["inheritance"] = {k: s[k] for k in ("layout", "master", "theme", "theme_hash")}
        row["theme_latin"] = [v for v in s["fonts"] if v][:1]
        rects = []
        for shape in s["objects"]:
            x, y, w, h = shape["box_emu"]
            if None in (x, y, w, h):
                row["warnings"].append("Unresolved geometry")
                continue
            if min(x, y) < 0 or x + w > p.slide_width + 2 or y + h > p.slide_height + 2:
                row["warnings"].append("Outside slide: " + shape["name"])
            for l, t, r, b in rects:
                if min(r, x + w) - max(l, x) > 12700 and min(b, y + h) - max(t, y) > 12700:
                    row["warnings"].append("Check overlap: " + shape["name"])
            rects.append((x, y, x + w, y + h))
    save(out / "audit.json", audit)


def render(out, rows, engine):
    if engine == "none":
        raise RuntimeError("Export skipped")
    if engine == "office":
        import win32com.client

        app = win32com.client.Dispatch("PowerPoint.Application")
        pres = app.Presentations.Open(str((out / "deck.pptx").resolve()), True, False, False)
        try:
            pres.SaveAs(str((out / "deck.pdf").resolve()), 32)
            for i, s in enumerate(pres.Slides, 1):
                s.Export(str((out / f"native-{i}.png").resolve()), "PNG", 1440)
        finally:
            pres.Close()
    else:
        command = shutil.which("soffice") or shutil.which("libreoffice")
        if not command:
            raise RuntimeError("Missing LibreOffice")
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            subprocess.run(
                [
                    command,
                    "-env:UserInstallation=" + Path(tmp).resolve().as_uri(),
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(out),
                    str(out / "deck.pptx"),
                ],
                timeout=100,
                check=True,
            )
    import fitz

    with fitz.open(out / "deck.pdf") as doc:
        if len(doc) != len(rows):
            raise ValueError("PDF page count mismatch")
        for i, (row, page) in enumerate(zip(rows, doc), 1):
            page.get_pixmap(matrix=fitz.Matrix(1440 / page.rect.width, 1440 / page.rect.width)).save(
                out / f"page-{i}.png"
            )
            text = compact(page.get_text())
            spans = [
                s
                for block in page.get_text("dict", flags=0)["blocks"]
                for line in block.get("lines", [])
                for s in line["spans"]
            ]
            row["pdf"] = {
                "fonts": sorted({s["font"] for s in spans}),
                "sizes": sorted({round(s["size"], 1) for s in spans}),
                "images": len(page.get_image_info()),
                "preview": f"page-{i}.png",
            }
            if row.get("theme_latin") and any(c.isascii() and c.isalpha() for c in row.get("title", "")):
                requested = compact(row["theme_latin"][0]).lower()
                if not any(requested in compact(f).lower() for f in row["pdf"]["fonts"]):
                    row["warnings"].append("Check theme heading font against PDF: " + requested)
            if any(c in text for c in ("�", "□", "\x00")):
                row["warnings"].append("Inspect possible missing glyphs")
            # Match rendered lines of each field to its source slot, in points.
            lines = [
                line
                for block in page.get_text("dict", flags=0)["blocks"]
                for line in block.get("lines", [])
            ]
            for m in row.get("mapping", []):
                value = compact(m["actual"].get("text", ""))
                if not value or None in m["box"]:
                    continue
                x, y, w, h = [v / 12700 for v in m["box"]]
                # Assign repeated substrings to the closest complete text sequence,
                # even when the last lines of that sequence overflow the slot.
                seq = [
                    (compact("".join(t["text"] for t in line["spans"])).lstrip("•"), line["bbox"])
                    for line in lines
                ]
                seq = [(t, bb) for t, bb in seq if t]
                choices = []
                for start, (t, bb) in enumerate(seq):
                    if not value.startswith(t):
                        continue
                    offset = 0
                    run = []
                    for part, bounds in seq[start:]:
                        if not value.startswith(part, offset):
                            break
                        run.append(bounds)
                        offset += len(part)
                        if offset == len(value):
                            x0, y0, x1, y1 = bb
                            distance = max(x - x1, x0 - x - w, 0) + max(y - y1, y0 - y - h, 0)
                            choices.append((distance, run))
                            break
                matched = min(choices, key=lambda choice: choice[0])[1] if choices else []
                m["pdf_lines"] = matched
                if any(
                    l < x - 4 or t < y - 4 or r > x + w + 4 or b > y + h + 4 for l, t, r, b in matched
                ):
                    row["warnings"].append("Inspect text beyond slot: " + m["key"])
                if not matched:
                    row["warnings"].append("Check PDF text and position: " + m["key"])
            for m in row.get("mapping", []):
                cells = m["actual"].get("cells", [])
                if any(compact(c) not in text for r in cells for c in r if c.strip()):
                    row["warnings"].append("Check PDF table: " + m["key"])
            row["pdf"]["text"] = page.get_text()
            if sum("image" in m["actual"] for m in row.get("mapping", [])) > row["pdf"]["images"]:
                row["warnings"].append("Inspect missing raster images in PDF")
            if any(
                s["bbox"][0] < -1
                or s["bbox"][2] > page.rect.width + 1
                or s["bbox"][3] > page.rect.height + 1
                for s in spans
            ):
                row["warnings"].append("PDF text near/outside page edge")


def keys(contract):
    if isinstance(contract, dict):
        if "properties" in contract and isinstance(contract["properties"], dict):
            return list(contract["properties"])
        for k in ("fields", "required_fields", "required"):
            if isinstance(contract.get(k), list):
                return keys(contract[k])
        return list(contract)
    if isinstance(contract, list):
        return [v if isinstance(v, str) else v.get("name", v.get("key")) for v in contract]
    return []


def run(root, plan_path, out, engine, previous=None, patch_path=None):
    case = read(root / "case.json")
    contract = case["output_contract"]
    names = keys(contract)
    if out.exists() and any(out.iterdir()):
        raise ValueError("Use an empty output folder for each pass")
    out.mkdir(parents=True, exist_ok=True)
    rows, issues = [], []
    result = dict.fromkeys(names)
    result.update(
        case_id=case["case_id"],
        output_contract=contract,
        status="partial",
        pages=rows,
        issues=issues,
        renderer=engine,
        uncertainty=[],
        review="Science and visual review pending",
    )
    save(out / "result.json", result)
    try:
        if previous:
            from pptx import Presentation

            prior = read(previous / "result.json")
            patch = read(patch_path)
            if (
                prior["case_id"] != case["case_id"]
                or digest(previous / "deck.pptx") != patch["deck_sha256"]
            ):
                raise ValueError("Wrong case or stale patch. Inspect actual deck first")
            if prior["artifact_hashes"]["deck.pptx"] != patch["deck_sha256"]:
                raise ValueError("Review packet does not describe this deck")
            plan = prior["settings"]
            for entry in prior["inputs"].values():
                if digest(root / entry["file"]) != entry["sha256"]:
                    raise ValueError("Template or starter changed. Reinspect before editing")
            rows.extend(prior["pages"])
            deck = Presentation(previous / "deck.pptx")
            edits = ops.edit(deck, rows, patch, root)
            deck.save(out / "deck.pptx")
            result["history"] = prior.get("history", []) + [
                {"parent": patch["deck_sha256"], "edits": edits}
            ]
            result["plan_hash"] = prior["plan_hash"]
        else:
            plan = read(plan_path)
            result["plan_hash"] = digest(plan_path)
        result["settings"] = {k: v for k, v in plan.items() if k != "pages"}
        if not (root / "task.md").is_file():
            issues.append("Locate and read task.md separately")
        else:
            result["task_hash"] = digest(root / "task.md")
        if not names:
            issues.append("Resolve contract fields manually")
        result.update(
            uncertainty=plan["uncertainty"],
            audience=plan["audience"],
            inputs={
                k: {"file": plan[k], "sha256": digest(root / plan[k])}
                for k in ("template", "starter")
                if plan.get(k)
            },
            case_hash=digest(root / "case.json"),
        )
        if not previous:
            build(root, plan, out, rows)
        audit_deck(out, root, rows)
        actual = {
            "count": len(rows),
            "seconds": sum(x["seconds"] for x in rows),
            "audience": plan["audience"],
        }
        result["actual"] = actual
        for k, v in actual.items():
            constraints = case.get("constraints")
            expected = case.get(
                k, (constraints if isinstance(constraints, dict) else {}).get(k, plan.get(k))
            )
            if expected != v or plan.get(k) != v:
                issues.append(f"{k}: actual {v}, task {expected}, plan {plan.get(k)}")
        if plan.get("starter"):
            from pptx import Presentation

            missing = set(range(1, len(Presentation(root / plan["starter"]).slides) + 1)) - {
                r["start"] for r in rows
            }
            result["unassigned_pages"] = sorted(missing)
            for n in sorted(missing):
                if not plan.get("omitted_pages", {}).get(str(n)):
                    issues.append(f"Explain omitted starter slide {n}")
        save(out / "result.json", result)
        try:
            render(out, rows, engine)
        except Exception as e:
            issues.append("Export: " + str(e))
        packet = {
            "deck_sha256": digest(out / "deck.pptx"),
            "case_id": case["case_id"],
            "actual": actual,
            "issues": issues,
            "pages": [
                {
                    "page": r["page"],
                    "notes": r["notes"],
                    "sources": r["sources"],
                    "layout": r.get("layout_name", r["layout_key"]),
                    "inheritance": r["inheritance"],
                    "seconds": r["seconds"],
                    "objects": [
                        {
                            k: m[k]
                            for k in ("key", "id", "ref", "idx", "actual", "actual_box", "pdf_lines")
                            if k in m
                        }
                        for m in r["mapping"]
                    ],
                    "warnings": r["warnings"],
                    "render": r.get("pdf"),
                    "unmapped": r["unmapped"],
                    "omitted": r["omitted"],
                }
                for r in rows
            ],
        }
        for name, v in plan.get("fields", {}).items():
            if name in result and result[name] is not None:
                continue
            if isinstance(v, str) and v.endswith((".pdf", ".pptx", ".png")) and not (out / v).is_file():
                issues.append("Missing " + v)
                continue
            result[name] = rows if v == "@pages" else v
        for name in names:
            if result.get(name) is None:
                issues.append("Unresolved field " + str(name))
        save(out / "review.json", packet)
        result["artifact_hashes"] = {
            p.name: digest(p) for p in out.iterdir() if p.is_file() and p.name != "result.json"
        }
    except Exception as exc:
        issues.append(type(exc).__name__ + ": " + str(exc))
    save(out / "result.json", result)
    print(json.dumps({"issues": issues, "warnings": [r["warnings"] for r in rows]}, ensure_ascii=True))
    return int(bool(issues or any(r["warnings"] for r in rows)))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--plan", type=Path)
    cli.add_argument("--engine", choices=["lo", "office", "none"], default="lo")
    cli.add_argument("--revise", type=Path)
    cli.add_argument("--patch", type=Path)
    cli.add_argument("--inspect", action="store_true")
    args = cli.parse_args()
    if bool(args.revise) != bool(args.patch) or (args.plan and args.revise):
        cli.error("Use --revise and --patch together, without --plan")
    if args.inspect:
        from pptx import Presentation

        save(args.output, inventory(Presentation(args.input)))
    else:
        raise SystemExit(
            run(
                args.input,
                args.plan or args.input / "plan.json",
                args.output,
                args.engine,
                args.revise,
                args.patch,
            )
        )
