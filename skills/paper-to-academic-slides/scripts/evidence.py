"""Check reviewed bindings against a source, then check the saved objects against the plan."""

import re
from collections import Counter
from hashlib import sha256
from unicodedata import normalize


def norm(t):
    t = normalize("NFC", t).translate(
        str.maketrans(
            {
                "ﬁ": "fi",
                "ﬂ": "fl",
                "ﬀ": "ff",
                "ﬃ": "ffi",
                "ﬄ": "ffl",
                "−": "-",
                "％": "%",
                "◦": "°",
                "\xad": "",
            }
        )
    )
    t = re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "", t)
    return re.sub(r"(?<=\d)\s+(?=%|°)", "", t)


def numbers(t):
    return re.findall(r"[+-]?\d+(?:[.,]\d+)?(?:%|°[CF])?", norm(t))


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def fields(s):
    return {
        **{k: s.get(k, "") for k in ("title", "body", "notes", "caption")},
        **{f"label.{i}": t for i, t in enumerate(s.get("labels", []))},
        **{
            f"metric.{i}": f.get("metric", "")
            for i, f in enumerate(s.get("figures", []))
            if isinstance(f, dict)
        },
    }


def bindings(s):
    ev = s["evidence"]
    text = fields(s)
    rows = s.get("table", [])
    if "row_map" in s:
        check(rows[0] == s["headers"], "changed column order or units")
        for row, m in zip(rows[1:], s["row_map"], strict=True):
            check(
                0 <= m["e"] < len(ev) and m["prefix"].strip(),
                "row evidence index or prefix",
            )
            q = norm(ev[m["e"]]["quote"])
            check(row[0] == m["label"] and q.startswith(m["prefix"]), "wrong group")
            tokens = numbers(q[len(m["prefix"]) :])
            check(len(row) == len(rows[0]), "ragged table")
            for value, indices in zip(row[1:], m["indices"], strict=True):
                expected = [tokens[k] for k in indices]
                check(
                    (not indices and value == "—")
                    or (
                        indices
                        and numbers(value) == expected
                        and ("±" in value) == (len(indices) == 2)
                    ),
                    "wrong column or error: " + row[0] + " " + value,
                )
    elif rows and not s.get("table_rows_in_source"):
        # Legacy extracts with translated row labels: require joint support, no cross-row pooling.
        for row in rows[1:]:
            vals = [v.rstrip("%") for cell in row[1:] for v in numbers(cell)]
            check(
                vals
                and any(
                    not (
                        Counter(vals)
                        - Counter(v.rstrip("%") for v in numbers(e["quote"]))
                    )
                    for e in ev
                ),
                "review table row " + row[0],
            )
        for line in s["body"].splitlines():
            clause = re.split(r"从|from ", line)[-1]
            if not re.search(r"从|from |→|%.*%", norm(line)):
                continue
            seq = [v.rstrip("%") for v in numbers(clause) if "." in v]
            keys = [
                v.rstrip("%")
                for d in s.get("key_data", [])
                for v in numbers(d["value"])
                if "." in v
            ]
            pair = [v for v in seq if v in keys][:2]
            if len(pair) == 2 and pair[0] != pair[1]:
                check(
                    keys.index(pair[0]) < keys.index(pair[1]),
                    "review comparison order against key data",
                )
    for fact in s.get("facts", []):
        check(0 <= fact["e"] < len(ev), "fact index")
        e = ev[fact["e"]]
        quote = norm(e["quote"] + " " + e.get("calculation", ""))
        for key in (
            "object",
            "group",
            "window",
            "direction",
            "unit",
            "value",
            "anchor",
            "span",
        ):
            check(fact[key].strip(), "missing " + key)
        check(fact["kind"] == e["kind"], "source attribution")
        check(norm(fact["anchor"]) in quote, "wrong anchor")
        check(
            fact["span"] in text[fact["field"]] and fact["value"] in fact["span"],
            "claim changed: " + fact["span"],
        )
        check(
            fact["unit"] == "1" or fact["unit"] in fact["span"],
            "unit missing from claim",
        )
        check(
            numbers(fact["raw"])
            and numbers(fact["raw"]) == numbers(fact["value"])
            and not Counter(numbers(fact["raw"]))
            - Counter(
                v.removesuffix(fact["unit"])
                if fact["unit"] in ("°C", "°F") and fact["unit"] not in fact["raw"]
                else v
                for v in numbers(fact["anchor"])
            ),
            "value/sign mismatch",
        )
    if "mode" in s:
        uncovered = {}
        for key, original in text.items():
            value = original
            for f in s.get("facts", []):
                if f["field"] == key:
                    # Remove just the bound reading. Other numbers in this sentence still need review.
                    start = original.index(f["span"]) + f["span"].index(f["value"])
                    end = start + len(f["value"])
                    value = value[:start] + " " * len(f["value"]) + value[end:]
            if numbers(value):
                uncovered[key] = numbers(value)
        s["science_review"] = {
            "unbound_numbers": uncovered,
            "review_table": bool(
                rows and not (s.get("row_map") or s.get("table_rows_in_source"))
            ),
            "panel_conflicts": s.get("conflicts", []),
            "inspect_labels": [
                f["panel"] for f in s.get("figures", []) if "label_px" not in f
            ],
        }
    for item in s.get("conflicts", []):
        check(
            all(item.get(k) for k in ("image", "caption", "decision", "basis")),
            "unresolved panel conflict",
        )
        check(item["caption"] in ev[item["e"]]["quote"], "conflict source mismatch")
    for f in s.get("figures", []):
        if isinstance(f, dict) and ("embedded" in f or "crop" in f):
            check(
                any(
                    e["page"] == f["page"] and e["locator"] == f["locator"] for e in ev
                ),
                "image has no source locator",
            )


def saved(doc, slides):
    errors = []
    for i, (slide, s) in enumerate(zip(doc.slides, slides, strict=True), 1):
        if "render_text" not in s:
            continue
        actual = [[o.name, o.text] for o in slide.shapes if o.has_text_frame and o.text]
        tables = [
            [[c.text for c in r.cells] for r in o.table.rows]
            for o in slide.shapes
            if o.has_table
        ]
        pics = [
            sha256(o.image.blob).hexdigest()
            for o in slide.shapes
            if o.shape_type == 13 and o.name.startswith("figure ")
        ]
        for key, ok in [
            ("text", actual == s["render_text"]),
            ("table", tables == ([s["table"]] if "table" in s else [])),
            ("images", pics == [f["sha256"] for f in s.get("figures", [])]),
            (
                "notes",
                slide.notes_slide.notes_text_frame.text
                == s["notes"] + "\n" + s["citation"],
            ),
        ]:
            if not ok:
                errors.append(f"p{i} changed {key}")
    return errors
