"""Inspect a source and template, then compile a reviewed page plan."""

import argparse
import hashlib
import json
import re
import sys
from io import BytesIO
from pathlib import Path

import evidence
import pptx
from pptx import Presentation
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Pt


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(path)


def require(test, message):
    if not test:
        raise ValueError(message)


def compact(s):
    return re.sub(r"\s+", "", evidence.norm(s))


def pages(path):
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        pdf = PdfReader(path)
        require(not pdf.is_encrypted, "encrypted PDF: obtain permitted readable source")
        return [p.extract_text() or "" for p in pdf.pages]
    return path.read_text(encoding="utf-8-sig").split("\f")


def slots(slide):
    return {
        s.placeholder_format.idx: [
            s.name,
            str(s.placeholder_format.type),
            *[
                round(v / 12700) if v is not None else None
                for v in (s.left, s.top, s.width, s.height)
            ],
        ]
        for s in slide.placeholders
    }


def inspect(doc, source, out):
    from grid import inventory

    write(
        out / "inventory.json",
        {
            **inventory(doc),
            "pages": dict(enumerate(source, 1)),
            "size_pt": [doc.slide_width / 12700, doc.slide_height / 12700],
            "layouts": [[slots(l) for l in m.slide_layouts] for m in doc.slide_masters],
            "slides": [
                {
                    "layout": s.slide_layout.name,
                    "slots": slots(s),
                    "objects": [[x.name, getattr(x, "text", "")] for x in s.shapes],
                }
                for s in doc.slides
            ],
        },
    )


def verify(s, source):
    quotes = []
    refs = []
    for e in s["evidence"]:
        n = e["page"]
        q = compact(e["quote"])
        require(
            1 <= n <= len(source) and q and q in compact(source[n - 1]),
            f"unmatched quote p.{n}",
        )
        require(
            e["kind"] in ("original", "prior", "schematic", "derived"),
            "unknown evidence class",
        )
        for key in ("section", "locator", "unit", "method", "uncertainty"):
            require(e[key].strip(), "missing " + key)
        if e["locator"] != "-":
            require(compact(e["locator"]) in compact(source[n - 1]), "wrong locator")
        if e["kind"] == "derived":
            require(e.get("calculation"), "show derivation")
        quotes.append(e["quote"] + " " + e.get("calculation", ""))
        refs.append(
            " · ".join(
                str(x)
                for x in (e["kind"], f"p.{n}", e["section"], e["locator"])
                if x != "-"
            )
        )
    require(
        refs and s["notes"].strip() and s["title"] != s["notes"],
        "missing evidence or notes",
    )
    evidence.bindings(s)
    fields = list(evidence.fields(s).values())
    fields.extend(v for row in s.get("table", []) for v in row)
    corpus = evidence.norm(" ".join(quotes))
    if "mode" in s:
        corpus += " " + " ".join(e["locator"] for e in s["evidence"])
        corpus += " " + " ".join(
            e["quote"] + "%"
            for e in s["evidence"]
            if "%" in e["unit"] and re.search(r"\d$", e["quote"])
        )
    if s.get("table_rows_in_source"):
        for row in s["table"][1:]:
            require(
                any(
                    (" ".join(row) + " ") in (" ".join(q.split()) + " ") for q in quotes
                ),
                "table row differs from cited text",
            )
    for field in fields:
        for token in evidence.numbers(field):
            if "mode" not in s:
                token = token.lstrip("+")
            require(
                re.search(r"(?<![\d.−-])" + re.escape(token) + r"(?!\d|\.\d)", corpus),
                "number outside cited evidence: " + token,
            )
        for unit in s.get("check_units", []):
            if unit in field:
                require(unit in corpus, "unverified unit " + unit)
    return " / ".join(dict.fromkeys(refs))


def fill(shape, text):
    require(shape.has_text_frame and shape.is_placeholder, "need text placeholder")
    tf = shape.text_frame
    tf.text = text
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    return tf


def put_table(slide, slot, data):
    require(
        len(data) >= 2 and all(len(row) == len(data[0]) for row in data), "ragged table"
    )
    h = min(slot.height, Pt(43 * len(data)))
    require(h >= Pt(25 * len(data)), "insufficient table height")
    table = slide.shapes.add_table(
        len(data),
        len(data[0]),
        slot.left,
        slot.top + (slot.height - h) // 2,
        slot.width,
        h,
    ).table
    for i, row in enumerate(data):
        for j, value in enumerate(row):
            table.cell(i, j).text = value
    slot._element.getparent().remove(slot._element)


def build(doc, source, plan, out, path=None):
    rows = plan["slides"]
    require(
        plan["audience"].strip() and len(rows) == plan["count"] > 0,
        "page count/audience",
    )
    require(
        all(s["seconds"] > 0 for s in rows)
        and sum(s["seconds"] for s in rows) == plan["seconds"],
        "time mismatch",
    )
    keep = plan.get("edit", False)
    require(len(doc.slides) == (len(rows) if keep else 0), "check starting slides")
    if "grid" in plan:
        from grid import configure

        configure(doc, plan)
    for i, s in enumerate(rows):
        try:
            if "grid" in plan:
                from grid import prepare

                prepare(s, plan["grid"], doc)
            ref = verify(s, source)
            if keep:
                slide = doc.slides[i]
            else:
                master = doc.slide_masters[s.get("master", 0)]
                slide = doc.slides.add_slide(master.slide_layouts[s["layout"]])
            if "grid" in plan:
                from grid import compose

                require(
                    not keep,
                    "grid needs empty template, retain edit mode for starting slides",
                )
                compose(doc, slide, s, plan["grid"], path, i + 1, len(rows))
                s.update(slide=i + 1, layout_used=slide.slide_layout.name)
                continue
            ph = slide.placeholders
            title, body = s.get("title_idx", 0), s.get("body_idx", 1)
            ids = [title, body]
            if "table" in s:
                ids.append(s["table_idx"])
            if "cite_idx" in s:
                ids.append(s["cite_idx"])
            require(len(ids) == len(set(ids)), "reused slot")
            fill(ph[title], s["title"])
            tf = fill(ph[body], s["body"])
            if "cite_idx" in s:
                fill(ph[s["cite_idx"]], ref)
            else:
                p = tf.add_paragraph()
                p.space_before = Pt(20)
                p.text = ref
                p.font.size = Pt(s.get("cite_pt", 15))
            if "table" in s:
                put_table(slide, ph[s["table_idx"]], s["table"])
            notes = slide.notes_slide.notes_text_frame
            require(notes is not None, "no notes body")
            notes.text = (
                s["notes"]
                + "\n"
                + ref
                + "\n"
                + "\n".join(e["uncertainty"] for e in s["evidence"])
            )
            s.update(slide=i + 1, citation=ref, layout_used=slide.slide_layout.name)
        except Exception as exc:
            raise ValueError(f"slide {i + 1}: {exc}") from exc
    with BytesIO() as buf:
        f = out / "deck.tmp"
        doc.save(buf)
        reopened = Presentation(buf)
        errors = evidence.saved(reopened, rows)
        require(not errors, str(errors))
        for slide, s in zip(reopened.slides, rows, strict=True):
            if "grid" in plan:
                continue
            require(
                slide.placeholders[s.get("title_idx", 0)].text == s["title"]
                and s["notes"] in slide.notes_slide.notes_text_frame.text,
                "round trip",
            )
        f.write_bytes(buf.getvalue())
        f.replace(out / "deck.pptx")
    return rows


def main():
    a = argparse.ArgumentParser()
    for key in ["case", "source", "template", "plan", "out"]:
        a.add_argument("--" + key, type=Path, required=key in ("source", "out"))
    a.add_argument(
        "--atlas",
        action="store_true",
        help="save source page thumbnails and embedded image dimensions",
    )
    args = a.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    doc = Presentation(args.template)
    source = pages(args.source)
    if not args.plan:
        inspect(doc, source, out)
        if args.atlas:
            from grid import atlas

            atlas(args.source, out)
        return
    case = read(args.case)
    plan = read(args.plan)
    contract = case["output_contract"]
    keys = (
        contract.get("properties") or contract.get("required") or contract
        if isinstance(contract, dict)
        else contract
    )
    require(
        isinstance(keys, (list, dict)) and all(isinstance(k, str) for k in keys),
        "map unusual contract explicitly before compiling",
    )
    result = {k: None for k in keys}
    result.update(plan.get("fields", {}))
    result.update(
        case_id=case["case_id"],
        status="partial",
        changes=plan["changes"],
        sources={
            f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in (args.source, args.template, args.plan)
            if f
        },
        audience=plan["audience"],
        seconds=plan["seconds"],
        python_pptx=pptx.__version__,
        uncertainty=plan["uncertainty"],
        pending=["render", "visual review", "science review", "contract review"],
    )
    for key in ("count", "seconds", "audience"):
        if key in case:
            require(case[key] == plan[key], "case differs: " + key)
    if case.get("source_sha256"):
        require(
            case["source_sha256"].lower() == result["sources"][args.source.name],
            "wrong paper",
        )
    result["slides"] = build(doc, source, plan, out, args.source)
    if "grid" in plan:
        result["grid"] = plan["grid"]
    result["preflight"] = {
        str(i): s["preflight"]
        for i, s in enumerate(result["slides"], 1)
        if s.get("preflight")
    }
    result["deck_sha256"] = hashlib.sha256((out / "deck.pptx").read_bytes()).hexdigest()
    result["deck"] = "deck.pptx"
    write(out / "result.json", result)
    write(
        out / "evidence.json",
        [
            {
                k: s[k]
                for k in (
                    "slide",
                    "title",
                    "evidence",
                    "row_map",
                    "facts",
                    "conflicts",
                    "science_review",
                    "figures",
                )
                if k in s
            }
            for s in result["slides"]
        ],
    )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
        sys.exit(f"Build stopped: {exc}")
