"""Template-relative projection layouts. All geometry is in points."""

import json
import os
import re
import subprocess
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageFont
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt

STYLES = {
    "title": (27, True, "183F68"),
    "body": (17, False, "203449"),
    "label": (18, True, "006C72"),
    "metric": (21, True, "006C72"),
    "caption": (12, False, "354F67"),
    "source": (10.5, False, "486077"),
    "head": (14, True, "FFFFFF"),
    "cell": (14, False, "203449"),
    "key": (14, True, "006C72"),
    "formula": (21, False, "183F68"),
}


@lru_cache(None)
def face(name, bold):
    if os.name == "nt" and name == "Microsoft YaHei":
        return (
            Path(os.environ["WINDIR"])
            / "Fonts"
            / ("msyhbd.ttc" if bold else "msyh.ttc")
        )
    try:
        return Path(
            subprocess.check_output(
                ["fc-match", "-f", "%{file}", name + (":bold" if bold else "")],
                text=True,
            )
        )
    except OSError:
        return None


@lru_cache(maxsize=2)
def embedded_image(path, stamp, page, index):
    from pypdf import PdfReader

    return PdfReader(path).pages[page - 1].images[index].image.convert("RGB")


def extract(path, f):
    if "embedded" in f:
        im = embedded_image(
            path, Path(path).stat().st_mtime_ns, f["page"], f["embedded"]
        )
        scale = 1
    else:
        import pypdfium2 as pdf

        with pdf.PdfDocument(path) as doc:
            scale = 4
            im = doc[f["page"] - 1].render(scale=scale).to_pil().convert("RGB")
        if "crop" not in f:
            raise ValueError("specify figure crop, not a full PDF page")

    def part(box):
        x, y, r, b = [round(k * scale) for k in box]
        if not (0 <= x < r <= im.width and 0 <= y < b <= im.height):
            raise ValueError("crop outside image")
        return im.crop((x, y, r, b))

    pic = part(f["crop"]) if "crop" in f else im
    if "shared_axis" in f:
        axis = part(f["shared_axis"])
        if axis.width != pic.width or f["shared_axis"][::2] != f["crop"][::2]:
            raise ValueError("axis mismatch")
        canvas = Image.new("RGB", (pic.width, pic.height + axis.height), "white")
        canvas.paste(pic)
        canvas.paste(axis, (0, pic.height))
        pic = canvas
    return pic


def compose(doc, slide, s, g, path, index, total):
    W, H = doc.slide_width / 12700, doc.slide_height / 12700
    L, T, R, B = g["safe"]
    w = R - L
    if not (0 <= L < R <= W and 0 <= T < B <= H and B - T >= 380):
        raise ValueError("check safe area")
    bottom = B - 44
    top = T + 61
    h = bottom - top
    gap = 20
    font = g.get("font", "Microsoft YaHei" if os.name == "nt" else "Noto Sans CJK SC")
    styles = {**STYLES, **g.get("styles", {})}
    warnings = s["preflight"] = []
    for x in list(slide.placeholders):
        if x.placeholder_format.idx in s.get("replace", [0, 1, 2]):
            x._element.getparent().remove(x._element)
    for layer in (slide.slide_layout.slide_master, slide.slide_layout):
        for o in layer.shapes:
            if o.is_placeholder:
                continue
            x, y, a, b = [(v or 0) / 12700 for v in (o.left, o.top, o.width, o.height)]
            if x < R and y < B and x + a > L and y + b > T:
                warnings.append("inspect master object " + o.name)

    def paint(tf, text, role, width, height, align):
        size, bold, color = styles[role]
        tf.clear()
        tf.word_wrap = True
        tf.auto_size = MSO_AUTO_SIZE.NONE
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.alignment = align
        p.space_after = p.space_before = Pt(0)
        p.line_spacing = 1.05
        run = p.add_run()
        run.text = text
        ft = run.font
        ft.name = font
        ft.bold = bold
        ft.size = Pt(size)
        ft.color.rgb = RGBColor.from_string(color)
        ea = OxmlElement("a:ea")
        ea.set("typeface", font)
        run._r.get_or_add_rPr().append(ea)
        file = face(font, bold)
        if not file or not file.is_file():
            warnings.append("font unavailable " + font)
            return
        ff = ImageFont.truetype(str(file), round(size * 4))
        length = ff.getlength(text) / 4
        lines = [""]
        for word in re.findall(r"[a-zA-Z0-9.%-]+|.", text):
            if lines[-1] and ff.getlength(lines[-1] + word) / 4 > width * 0.98:
                lines.append("")
            lines[-1] += word
        if any(re.match(r"^[，。；、：！？）】,;:]", line.strip()) for line in lines):
            warnings.append("leading punctuation " + role)
        if len(lines) * size * 1.18 > height + 1:
            warnings.append("height " + role + " " + text)
        if length > width * 0.98 and (
            role in ("title", "source", "head", "cell", "key", "metric")
            or (int(length / width) + 1) * size * 1.18 > height + 1
        ):
            warnings.append("fit " + role + " " + text)
        missing = bytes(ff.getmask("\U0010ffff"))
        for ch in set(text):
            if not ch.isspace() and bytes(ff.getmask(ch)) == missing:
                warnings.append("glyph " + ch)

    def box(role, text, x, y, a, b, align=PP_ALIGN.LEFT):
        obj = slide.shapes.add_textbox(*map(Pt, (x, y, a, b)))
        obj.name = role
        paint(obj.text_frame, text, role, a, b, align)

    mode = s["mode"]
    lines = s["body"].splitlines()
    figs = s.get("figures", [])
    if mode == "cover":
        box("title", s["title"], L, T + 0.25 * h, w, 65, PP_ALIGN.CENTER)
        for j, line in enumerate(lines):
            box("body", line, L, T + 0.25 * h + 86 + 42 * j, w, 38, PP_ALIGN.CENTER)
    else:
        box("title", s["title"], L, T, w, 47)
    if mode in ("modules", "flow", "side", "formula"):
        a = w * 0.355 if mode == "side" else w
        labels = s["labels"]
        step = h / len(lines)
        for j, (label, line) in enumerate(zip(labels, lines, strict=True)):
            y = top + j * step + max(0, (step - 116) * 0.4)
            box("label", label, L, y + 5, a, 30)
            box(
                "formula" if mode == "formula" and j == 0 else "body",
                line,
                L,
                y + 36,
                a,
                min(76, step - 41),
            )
        if mode == "side":
            x, y, width, height = L + a + gap, top, w - a - gap, h - 6
    elif mode in ("wide", "compare", "table"):
        for j, line in enumerate(lines):
            box("body", line, L, top + 32 * j, w, 31)
        x, y, width = L, top + 32 * len(lines) + 12, w
        if mode == "compare":
            y += 46
        height = bottom - y - 8
    elif mode != "cover":
        raise ValueError("unknown mode")
    if mode in ("side", "wide", "compare"):
        if not figs or not s.get("caption"):
            raise ValueError("figure and caption required")
        n = len(figs)
        cw = (width - gap * (n - 1)) / n
        pics = [extract(path, f) for f in figs]
        # Describe the inner plotting rectangle in cropped pixels. Align its centre and bottom.
        axes = [f.get("plot", [0, 0, im.width, im.height]) for f, im in zip(figs, pics)]
        for im, (a, b, c, d) in zip(pics, axes):
            if not (0 <= a < c <= im.width and 0 <= b < d <= im.height):
                raise ValueError("plot outside crop")
        centres = [(a + c) / 2 for a, b, c, d in axes]
        spans = [d - b for a, b, c, d in axes]
        above = max(ax[3] / v for ax, v in zip(axes, spans))
        below = max((im.height - ax[3]) / v for im, ax, v in zip(pics, axes, spans))
        unit = min(
            height / (above + below),
            *(cw * v / im.width for m, im, v in zip(centres, pics, spans)),
        )
        if unit <= 0:
            raise ValueError("no space for figure")
        for j, (f, im, ax, m, v) in enumerate(zip(figs, pics, axes, centres, spans)):
            k = unit / v
            left = x + j * (cw + gap)
            px = left + max(0, min(cw - im.width * k, cw / 2 - m * k))
            py = y + (height - unit * (above + below)) / 2 + unit * above - ax[3] * k
            buf = BytesIO()
            im.save(buf, "PNG")
            obj = slide.shapes.add_picture(
                buf, *map(Pt, (px, py, im.width * k, im.height * k))
            )
            obj.name = "figure " + f["panel"]
            f["sha256"] = sha256(buf.getvalue()).hexdigest()
            f["placed_pt"] = [px, py, im.width * k, im.height * k]
            f["plot_baseline"] = py + ax[3] * k
            if (
                unit < 105
                or min(im.width, im.height) * k < 130
                or f.get("label_px", 10000) * k < 10
            ):
                warnings.append("small figure " + f["panel"])
            if mode == "compare":
                box("metric", f["metric"], left, y - 49, cw, 39, PP_ALIGN.CENTER)
    if mode == "table":
        rows = s["table"]
        weights = s["columns"]
        rh = min(58, height / len(rows))
        if rh < 28 or len(weights) != len(rows[0]):
            raise ValueError("table capacity")
        obj = slide.shapes.add_table(
            len(rows),
            len(weights),
            *map(Pt, (x, y + (height - rh * len(rows)) / 2, width, rh * len(rows))),
        )
        tab = obj.table
        tab.first_row = tab.horz_banding = False
        for j, a in enumerate(weights):
            tab.columns[j].width = Pt(width * a / sum(weights))
        for i, row in enumerate(rows):
            for j, t in enumerate(row):
                cell = tab.cell(i, j)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.margin_left = cell.margin_right = Pt(9)
                cell.margin_top = cell.margin_bottom = 0
                cell.fill.solid()
                cell.fill.fore_color.rgb = RGBColor.from_string(
                    "183F68"
                    if not i
                    else (
                        "E2F3F0"
                        if j == s.get("highlight")
                        else ("F0F4F8" if i % 2 else "FFFFFF")
                    )
                )
                paint(
                    cell.text_frame,
                    t,
                    "head" if not i else ("key" if j == s.get("highlight") else "cell"),
                    tab.columns[j].width / 12700 - 18,
                    rh,
                    PP_ALIGN.RIGHT if j else PP_ALIGN.LEFT,
                )
    if s.get("caption"):
        box("caption", s["caption"], L, bottom, w, 22)
    box("source", s["citation"], L, B - 19, w - 68, 19)
    if g.get("number", True):
        box("source", f"{index} / {total}", R - 62, B - 19, 62, 19, PP_ALIGN.RIGHT)
    s["render_text"] = [
        [o.name, o.text] for o in slide.shapes if o.has_text_frame and o.text
    ]
    s["notes"] = "\n".join(dict.fromkeys(s["notes"].splitlines()))
    slide.notes_slide.notes_text_frame.text = s["notes"] + "\n" + s["citation"]


def inventory(doc):
    from lxml import etree as ET

    result = []
    for m in doc.slide_masters:
        themes = []
        for rel in m.part.rels.values():
            if rel.reltype.endswith("/theme"):
                xml = ET.fromstring(rel.target_part.blob)
                themes.append(
                    {
                        "name": xml.get("name"),
                        "fonts": [
                            i.get("typeface")
                            for i in xml.iter()
                            if ET.QName(i).localname == "latin"
                        ],
                        "colors": [
                            i.get("val")
                            for i in xml.iter()
                            if ET.QName(i).localname == "srgbClr"
                        ][:12],
                    }
                )

        def fixed(layout):
            return [
                [
                    o.name,
                    str(o.shape_type),
                    getattr(o, "text", ""),
                    *[
                        round((a or 0) / 12700, 1)
                        for a in (o.left, o.top, o.width, o.height)
                    ],
                ]
                for o in layout.shapes
                if not o.is_placeholder
            ]

        result.append(
            {
                "theme": themes,
                "master": fixed(m),
                "layouts": [fixed(l) for l in m.slide_layouts],
                "sizes_pt": sorted(
                    {
                        int(i.get("sz")) / 100
                        for i in m._element.iter()
                        if i.get("sz", "").isdigit()
                    }
                ),
                "placeholders": [
                    (p.name, str(p.placeholder_format.type)) for p in m.placeholders
                ],
            }
        )
    return {"masters": result}


def prepare(s, g, doc):
    figures = s.get("figures", [])
    s.setdefault("layout", 1)
    if "mode" not in s:
        s["mode"] = (
            "table"
            if "table" in s
            else "compare"
            if len(figures) > 1 and all("metric" in f for f in figures)
            else "wide"
            if len(figures) > 1 or (figures and not s.get("labels"))
            else "side"
            if figures
            else "modules"
        )
    if figures and s["mode"] not in ("wide", "side", "compare"):
        raise ValueError("choose figure mode")
    if "table" in s and s["mode"] != "table":
        raise ValueError("choose table mode")
    if s["mode"] == "table":
        s.setdefault("columns", [2] + [1] * (len(s["table"][0]) - 1))
    pages = sorted({e["page"] for e in s["evidence"]})
    refs = list(
        dict.fromkeys(e["locator"] for e in s["evidence"] if e["locator"] != "-")
    )
    ranges = []
    for n in pages:
        if ranges and ranges[-1][1] + 1 == n:
            ranges[-1][1] = n
        else:
            ranges.append([n, n])
    loc = ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in ranges)
    short = " · ".join(filter(None, [g.get("author"), "p." + loc, *refs]))
    if len(short) > 70:
        short = " · ".join(filter(None, [g.get("author"), "p." + loc, *refs[:1]]))
    s.setdefault("citation", short)
    L, _T, R, _B = g.get("safe", [0, 0, doc.slide_width / 12700 * 0.9, 0])
    font = g.get("font", "Microsoft YaHei" if os.name == "nt" else "Noto Sans CJK SC")
    for key, role, w, alt in [
        ("title", "title", R - L, s.get("short_title")),
        ("citation", "source", R - L - 68, short),
    ]:
        size, bold, _ = g.get("styles", {}).get(role, STYLES[role])
        file = face(font, bold)
        if file and file.is_file():
            ff = ImageFont.truetype(str(file), round(size * 4))
            if ff.getlength(s[key]) > 4 * w and alt and ff.getlength(alt) <= 4 * w:
                s.setdefault("repairs", []).append([key, s[key], alt, "measured width"])
                s[key] = alt
    if "notes" in s:
        s["notes"] = "\n".join(dict.fromkeys(s["notes"].splitlines()))


def configure(doc, plan):
    g = plan["grid"]
    W, H = doc.slide_width / 12700, doc.slide_height / 12700
    if "safe" not in g:
        top = 0.044 * H
        bottom = 0.94 * H
        for s in plan["slides"]:
            m = doc.slide_masters[s.get("master", 0)]
            layout = m.slide_layouts[s.get("layout", 1)]
            for layer in (m, layout):
                for o in layer.shapes:
                    if o.is_placeholder or o.top is None or o.height is None:
                        continue
                    y, h = o.top / 12700, o.height / 12700
                    if y >= H * 0.8:
                        bottom = min(bottom, y - 6)
                    if y + h <= H * 0.18:
                        top = max(top, y + h + 6)
        g["safe"] = [0.05 * W, top, 0.95 * W, bottom]
    g.setdefault("styles", {})
    if os.name != "nt" and "font" not in g:
        try:
            family = subprocess.check_output(
                ["fc-match", "-f", "%{family[0]}", ":lang=zh-cn"], text=True
            ).strip()
            if family:
                g["font"] = family
        except OSError:
            pass


def atlas(path, out):
    """Export a 1 pixel/point locator sheet per PDF page, without annotating source images."""
    import pypdfium2 as pdf
    from PIL import ImageDraw
    from pypdf import PdfReader

    reader = PdfReader(path)
    info = []
    with pdf.PdfDocument(path) as doc:
        for i, page in enumerate(reader.pages):
            image = doc[i].render(scale=1).to_pil().convert("RGB")
            draw = ImageDraw.Draw(image)
            for x in range(0, image.width, 50):
                draw.text((x, 1), str(x), fill="#B52233")
            for y in range(50, image.height, 50):
                draw.text((1, y), str(y), fill="#B52233")
            name = f"source-{i + 1:03}.png"
            image.save(out / name)
            items = []
            for j, key in enumerate(page.images.keys()):
                try:
                    items.append(
                        {
                            "embedded": j,
                            "name": str(key),
                            "pixels": page.images[j].image.size,
                        }
                    )
                except Exception as exc:  # noqa: BLE001 - report decoder failures per image and retain the other pages
                    items.append({"embedded": j, "error": str(exc)})
            info.append(
                {
                    "page": i + 1,
                    "size_pt": doc[i].get_size(),
                    "preview": name,
                    "images": items,
                }
            )
    (out / "atlas.json").write_text(json.dumps(info, indent=2), encoding="utf8")
