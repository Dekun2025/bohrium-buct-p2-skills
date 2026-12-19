"""Presentation mechanics only. The agent decides what the science means."""

import hashlib
import io


def rect(s):
    return [s.left, s.top, s.width, s.height]


def place(s, bounds):
    from pptx.util import Emu

    if None in bounds or min(bounds[2:]) <= 0:
        raise ValueError("Invalid destination rectangle")
    if s.has_table:
        # A graphicFrame resize alone leaves old grid widths/heights in OOXML.
        distribute(s.table.columns, "width", bounds[2])
        distribute(s.table.rows, "height", bounds[3])
    s.left, s.top, s.width, s.height = map(Emu, bounds)


def distribute(items, prop, length, weights=None):
    weights = weights or [getattr(v, prop) for v in items]
    if len(items) != len(weights) or min(weights) <= 0:
        raise ValueError("Invalid table weights")
    end = 0
    for i, obj in enumerate(items):
        start, end = end, round(length * sum(weights[: i + 1]) / sum(weights))
        setattr(obj, prop, end - start)


def fit(bounds, pixels):
    x, y, w, h = bounds
    a, b = pixels
    scale = min(w / a, h / b)
    dw, dh = round(a * scale), round(b * scale)
    return [x + (w - dw) // 2, y + (h - dh) // 2, dw, dh]


def entries(page):
    for key in ("title", "body", "visual"):
        if key in page:
            value = page[key]
            yield key, key, {"text": value} if isinstance(value, str) else value
    for item in page.get("items", []):
        yield item["key"], item.get("role", "text"), item


def usable(layout):
    from pptx.enum.shapes import PP_PLACEHOLDER as PH

    return [
        s
        for s in layout.placeholders
        if s.placeholder_format.type not in (PH.DATE, PH.FOOTER, PH.SLIDE_NUMBER, PH.HEADER)
        and None not in rect(s)
    ]


def match(slots, role, spec):
    from pptx.enum.shapes import PP_PLACEHOLDER as PH

    if "idx" in spec:
        return next((s for s in slots if s.placeholder_format.idx == spec["idx"]), None)
    title = (PH.TITLE, PH.CENTER_TITLE)
    if role == "title":
        kinds = title
    elif role == "visual":
        kinds = (PH.OBJECT, PH.PICTURE, PH.CHART, PH.TABLE, PH.BODY)
    else:
        kinds = (PH.BODY, PH.OBJECT, PH.SUBTITLE)
    return next((s for s in slots if s.placeholder_format.type in kinds), None)


def allocate(slots, parts):
    # Reserve explicit bindings first so auto placement cannot consume them.
    result = {}
    for key, role, spec in sorted(parts, key=lambda x: "idx" not in x[2]):
        if "box" in spec:
            continue
        s = match(slots, role, spec)
        if s is not None:
            result[key] = s
            slots.remove(s)
    return result


def choose(p, page, parts, warn):
    requested = page.get("layout", "auto")
    if requested != "auto":
        try:
            a, b = requested
            if min(a, b) < 0:
                raise IndexError
            return [a, b], p.slide_masters[a].slide_layouts[b]
        except (IndexError, TypeError, ValueError):
            warn(f"Unavailable layout {requested}. Review substitute before accepting")
    options = []
    for i, m in enumerate(p.slide_masters):
        for j, layout in enumerate(m.slide_layouts):
            slots = usable(layout)
            bindings = allocate(slots[:], parts)
            area = sum(s.width * s.height for s in bindings.values())
            options.append(((len(bindings), -len(slots), area), [i, j], layout))
    if not options:
        raise ValueError("Template has no layouts")
    _, key, layout = max(options, key=lambda v: v[0])
    return key, layout


def style_text(frame, spec):
    from lxml import etree as ET
    from pptx.enum.text import PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.util import Pt

    for para in frame.paragraphs:
        if "align" in spec:
            para.alignment = getattr(PP_ALIGN, spec["align"].upper())
        if "after" in spec:
            para.space_after = Pt(spec["after"])
        if spec.get("bullets") is False:
            props = para._p.get_or_add_pPr()
            for child in list(props):
                if ET.QName(child).localname.startswith("bu"):
                    props.remove(child)
            props.set("marL", "0")
            props.set("indent", "0")
            props.insert(0, ET.Element(qn("a:buNone")))
        for run in para.runs:
            if "pt" in spec:
                run.font.size = Pt(spec["pt"])
            if "bold" in spec:
                run.font.bold = spec["bold"]
            if "font" in spec:
                run.font.name = spec["font"]
                rp = run._r.get_or_add_rPr()
                ea = rp.find(qn("a:ea"))
                if ea is None:
                    ea = ET.SubElement(rp, qn("a:ea"))
                ea.set("typeface", spec["font"])


def sources(root, specs, verify, warn):
    records = []
    for src in specs:
        try:
            record = verify(root, src)
            if record["literal_match"] is not True:
                warn("Inspect source visually: " + src["file"])
        except Exception as e:
            record = dict(src, unavailable=str(e))
            warn("Source unavailable: " + str(e))
        records.append(record)
    return records


def shape_data(obj):
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    if obj.has_table:
        return {"cells": [[c.text for c in line.cells] for line in obj.table.rows]}
    if obj.has_chart:
        data = {"type": str(obj.chart.chart_type)}
        try:
            data["series"] = [{"name": s.name, "values": list(s.values)} for s in obj.chart.series]
            data["categories"] = [c.label for c in obj.chart.plots[0].categories]
        except (ValueError, TypeError, AttributeError, IndexError) as exc:
            data["review"] = str(exc)
        return {"chart": data}
    if obj.shape_type == MSO_SHAPE_TYPE.PICTURE or obj._element.tag.endswith("}pic"):
        from PIL import Image

        blob = obj.image.blob
        with Image.open(io.BytesIO(blob)) as im:
            a, b = im.size
        return {
            "image": {
                "hash": hashlib.sha256(blob).hexdigest(),
                "pixels": [a, b],
                "aspect_error": abs(obj.width * b / (obj.height * a) - 1),
                "ppi": round(a * 914400 / obj.width),
            }
        }
    return {"text": obj.text} if obj.has_text_frame else {}


def edit(deck, rows, patch, root):
    """Only touch explicit objects. Reuse the saved deck, never replay a stale plan."""
    from PIL import Image
    from pptx.oxml.ns import qn
    from pptx.util import Pt

    changes = []
    for op in patch["edits"]:
        i = op["page"] - 1
        if not 0 <= i < len(rows) or not op.get("reason", "").strip():
            raise ValueError("Provide a valid 1-based page and a reason")
        slide = deck.slides[i]
        row = rows[i]
        allowed = {
            "page",
            "key",
            "reason",
            "text",
            "notes",
            "sources",
            "box",
            "idx",
            "replace",
            "cell",
            "reflow",
            "ref",
            *STYLE,
        }
        if set(op) - allowed or not (set(op) - {"page", "key", "reason"}):
            raise ValueError(f"Unknown or empty edit: {sorted(set(op) - allowed)}")
        if "notes" in op:
            slide.notes_slide.notes_text_frame.text = op["notes"]
        if "sources" in op:
            row["source_specs"] = op["sources"]
        if "key" in op:
            binding = next((m for m in row["mapping"] if m["key"] == op["key"]), None)
            if not binding:
                raise ValueError(f"Unknown key on page {i + 1}: {op['key']}")
            obj = next(s for s in slide.shapes if s.shape_id == binding["id"])
            before = dict(box=rect(obj), **shape_data(obj))
            if "text" in op:
                if not obj.has_text_frame:
                    raise ValueError("Not a text object")
                obj.text = op["text"]
            if obj.has_text_frame and ("text" in op or any(k in op for k in STYLE)):
                binding["style"].update({k: v for k, v in op.items() if k in STYLE})
                style_text(obj.text_frame, binding["style"])
            if "cell" in op:
                r, c, value = op["cell"]
                if min(r, c) < 0:
                    raise ValueError("Negative cell index")
                cell = obj.table.cell(r, c)
                cell.text = str(value)
                style_text(cell.text_frame, binding["style"])
            if "replace" in op:
                if "image" not in before:
                    raise ValueError("Replace requires a picture")
                path = root / op["replace"]
                with Image.open(path) as im:
                    im.verify()
                _, rid = slide.part.get_or_add_image_part(str(path))
                obj._element.xpath("./p:blipFill/a:blip")[0].set(qn("r:embed"), rid)
                binding["asset"] = str(op["replace"])
            if "box" in op:
                binding["box"] = [int(Pt(x)) for x in op["box"]]
                binding["idx"] = None
            if "idx" in op or op.get("reflow"):
                idx = op.get("idx", binding["idx"])
                if obj.is_placeholder and idx != binding["idx"]:
                    raise ValueError("Use a new layout plan to change placeholder identity")
                slot = next(
                    (s for s in usable(slide.slide_layout) if s.placeholder_format.idx == idx), None
                )
                if slot is None:
                    raise ValueError("No matching slot to reflow")
                binding.update(idx=idx, box=rect(slot))
            if any(k in op for k in ("box", "idx", "reflow", "replace")):
                bounds = binding["box"]
                if "image" in before:
                    bounds = fit(bounds, shape_data(obj)["image"]["pixels"])
                place(obj, bounds)
            if "ref" in op:
                binding["ref"] = op["ref"]
            changes.append({"op": op, "before": before, "after": dict(box=rect(obj), **shape_data(obj))})
        elif "notes" in op or "sources" in op:
            changes.append({"op": op})
        else:
            raise ValueError("Edit requires key, notes or sources")
        row["changes"].append(op["reason"])
    return changes


STYLE = ("pt", "font", "bold", "after", "align", "bullets")
