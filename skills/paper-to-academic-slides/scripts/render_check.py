"""Cross-check rendered text in its own frame, slide geometry and raster balance."""

import re
from hashlib import sha256
from itertools import combinations

from evidence import norm, saved
from PIL import Image, ImageOps
from pptx import Presentation


def tight(s):
    return re.sub(r"\s+", "", norm(s))


def audit(folder, result, pdf):
    path = folder / result["deck"]
    deck = Presentation(path)
    slides = result["slides"]
    errors = saved(deck, slides)
    issues = {}
    baselines = {}
    styles = {}
    if result.get("deck_sha256") != sha256(path.read_bytes()).hexdigest():
        errors.append("source changed after build")
    W, H = deck.slide_width / 12700, deck.slide_height / 12700
    for i, (slide, s) in enumerate(zip(deck.slides, slides, strict=True), 1):
        if "render_text" not in s:
            continue
        flags = list(s.get("preflight", []))
        page = pdf[i - 1]
        text = page.get_textpage()
        pw, ph = page.get_size()
        sx, sy = pw / W, ph / H

        def read(x, y, w, h, text=text, sx=sx, sy=sy, pw=pw, ph=ph):
            return text.get_text_bounded(
                max(0, x * sx - 1),
                max(0, ph - (y + h) * sy - 1),
                min(pw, (x + w) * sx + 1),
                min(ph, ph - y * sy + 1),
            )

        def inspect(value, role, rect, tf, flags=flags, read=read):
            got = read(*rect)
            lines = [z.strip() for z in got.splitlines() if z.strip()]
            if tight(value) not in tight(got):
                flags.append("missing or clipped " + role + " " + value)
            if re.search("[\ufffd□\x00]", got):
                flags.append("glyph " + role)
            if any(re.match(r"^[，。；、：！？）】,;:]", z) for z in lines):
                flags.append("leading punctuation " + role)
            if (
                role in ("title", "source", "caption", "cell", "head")
                and len(lines) > 1
            ):
                flags.append(
                    "wrap " + role + (" orphan" if len(lines[-1]) == 1 else "")
                )
            for p in tf.paragraphs:
                for run in p.runs:
                    font = run.font
                    pt = font.size.pt if font.size else 0
                    if pt < {
                        "title": 26,
                        "body": 16,
                        "head": 12,
                        "cell": 12,
                        "key": 12,
                    }.get(role, 10):
                        flags.append("small " + role)
                    sig = (pt, font.name, font.bold)
                    if styles.setdefault(role, sig) != sig:
                        flags.append("inconsistent " + role)

        rects = []
        for o in slide.shapes:
            x, y, w, h = rect = [v / 12700 for v in (o.left, o.top, o.width, o.height)]
            role = o.name
            if min(x, y, W - x - w, H - y - h) < -0.2:
                flags.append("outside " + role)
            if not o.is_placeholder:
                rects.append((role, rect))
            if o.has_text_frame and o.text:
                inspect(o.text, role, rect, o.text_frame)
                if (
                    role in ("title", "caption", "source")
                    and s["mode"] != "cover"
                    and abs(baselines.setdefault(role, y + h) - y - h) > 0.5
                ):
                    flags.append("baseline " + role)
            if o.has_table:
                for j, row in enumerate(o.table.rows):
                    xx = x
                    for k, c in enumerate(row.cells):
                        ww = o.table.columns[k].width / 12700
                        inspect(
                            c.text,
                            "head"
                            if not j
                            else ("key" if k == s.get("highlight") else "cell"),
                            (xx, y, ww, row.height / 12700),
                            c.text_frame,
                        )
                        xx += ww
                    y += row.height / 12700
        for (a, (x, y, w, h)), (b, (u, v, l, t)) in combinations(rects, 2):
            if min(x + w, u + l) - max(x, u) > 1 and min(y + h, v + t) - max(y, v) > 1:
                flags.append("overlap " + a + " " + b)
        axes = [f["plot_baseline"] for f in s.get("figures", [])]
        if axes and max(axes) - min(axes) > 1:
            flags.append("plot baseline")
        with Image.open(folder / result["previews"][i - 1]) as image:
            im = ImageOps.grayscale(image).resize((400, 300))
            ink = []
            for left in (16, 206):
                for top in (51, 154):
                    ink.append(
                        sum(
                            im.crop((left, top, left + 178, top + 96)).histogram()[:210]
                        )
                    )
            if s["mode"] in ("compare", "side", "wide") and min(ink) < max(ink) * 0.07:
                flags.append("inspect uneven whitespace " + str(ink))
        if flags:
            issues[str(i)] = list(dict.fromkeys(flags))
    return errors, issues
