"""Apply approved vector assets to annotated SVGs in a fresh build directory."""
import hashlib
import json
from collections import Counter
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)
tag = lambda name: f"{{{NS}}}{name}"
PAINT = set("fill stroke stroke-width stroke-linecap stroke-linejoin stroke-dasharray font-family font-size font-weight".split())
SHAPES = set("circle ellipse rect path polygon polyline line".split())
GEOM = set("x y width height cx cy rx ry r x1 x2 y1 y2 points d".split())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def clean(root):
    ids = {}
    for e in root.iter():
        require(e.tag in {tag(k) for k in SHAPES | set("svg g defs marker text tspan title desc".split())},
                f"flatten unsupported element {e.tag} first")
        for key, val in e.items():
            require(not key.lower().startswith("on") and key not in ("style", "class")
                    and "href" not in key.lower() and ("url" not in val.lower()
                    or re.fullmatch(r"url\(#[\w.-]+\)", val)), f"unsupported attribute {key}")
        if "id" in e.attrib:
            require(e.get("id") not in ids, "duplicate SVG id")
            ids[e.get("id")] = e
    for e in root.iter():
        for val in e.attrib.values():
            if val.startswith("url("):
                require(val[5:-1] in ids, "missing marker")
    return ids


def apply(raw, spec, cfg):
    root = ET.fromstring(raw)
    require(root.tag == tag("svg"), "expected SVG")
    ids = clean(root)
    slots = {k for k, e in ids.items() if e.get("data-slot") == "icon"}
    require(slots == set(spec["slots"]) and len(slots) == len(list(root.iterfind(".//*[@data-slot]"))),
            "unmapped or missing slot")
    require(Counter(spec["slots"].values()) == spec["counts"], "counts differ")
    for k in sorted(slots):
        e = ids[k]
        key = spec["slots"][k]
        require(e.get("data-key") == key, f"incorrect object or stage at {k}")
        a = cfg["mapping"][key]
        asset = cfg["assets"][a["asset"]]
        require(a["object"] and a["stage"] and asset["source"] and asset["permission"]
                and key in asset["allowed"], "unapproved asset use")
        require(e.tag == tag("g") and e.get("transform") and len(e)
                and all(i.tag in {tag(s) for s in SHAPES} and not len(i)
                        and "id" not in i.attrib for i in e), "slot must contain plain icon geometry only")
        require(asset["parts"], "empty master")
        e[:] = []
        for shape, attrs in asset["parts"]:
            require(shape in SHAPES and attrs.keys() <= GEOM | PAINT, "invalid icon")
            ET.SubElement(e, tag(shape), attrs)
    styled = set()
    for role, targets in spec["styles"].items():
        paint = cfg["styles"][role]
        require(paint and paint.keys() <= PAINT, "style changes geometry")
        for k in targets:
            require(k not in slots, "style icon via its master")
            require(k not in styled and ids[k].tag in {tag(t) for t in SHAPES | {"text", "tspan"}},
                    "duplicate style or unsupported style target")
            styled.add(k)
            ids[k].attrib.update(paint)
    clean(root)
    output = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return output


def render(svg, png):
    try:
        import resvg_py
    except ImportError:
        import cairosvg
        cairosvg.svg2png(bytestring=svg, write_to=str(png))
    else:
        png.write_bytes(resvg_py.svg_to_bytes(svg_string=svg.decode("utf-8")))
    require(png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "invalid preview")


def build(plan, out, preview=True):
    p = read(plan)
    cfg = read(plan.parent / p["series"])
    require(p["figures"] and cfg["reference"], "missing figures/reference")
    out.mkdir(parents=True, exist_ok=False)
    save(out / "series.json", cfg)
    audit = {}
    for name, spec in p["figures"].items():
        require(re.fullmatch(r"[\w-]+", name), "unsafe figure name")
        raw = (plan.parent / spec["source"]).read_bytes()
        require(digest(raw) == spec["sha256"], "source changed after review")
        svg = apply(raw, spec, cfg)
        (out / (name + ".svg")).write_bytes(svg)
        if preview:
            render(svg, out / (name + ".png"))
        audit[name] = dict(spec, svg_sha256=digest(svg), preview=preview)
    save(out / "audit.json", audit)


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or sys.argv[3:] not in ([], ["--svg-only"]):
        sys.exit("series.py PLAN.json NEW_DIR [--svg-only]")
    build(Path(sys.argv[1]), Path(sys.argv[2]), len(sys.argv) == 3)
