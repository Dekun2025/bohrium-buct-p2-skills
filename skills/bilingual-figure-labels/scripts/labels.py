"""Render a reviewed label plan. All boxes are half-open pixel coordinates."""
import hashlib
import json
import sys
from pathlib import Path
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont, ImageChops
from fontTools.ttLib import TTFont

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def overlap(a, b):
    return all(max(a[i], b[i]) < min(a[i+2], b[i+2]) for i in (0, 1))

@lru_cache(None)
def coverage(path, index):
    with TTFont(path, fontNumber=index) as f:
        return set(f.getBestCmap())

def layout(row, order, size, pad):
    x, y, r, b = row["zone"]
    lines = []
    gap = max(2, round(size * .24))
    for lang in order:
        require(lang in row["text"], "missing language " + lang)
        s = row["text"][lang]
        require(s.strip() and s.isprintable(), row["id"] + ": missing or control text")
        face = row["fonts"][lang]
        index = face.get("index", 0)
        missing = sorted(set(map(ord, s)) - coverage(face["path"], index))
        require(not missing, f"{row['id']} missing glyphs {missing}")
        font = ImageFont.truetype(face["path"], size, index=index)
        cuts = row.get("cuts", {}).get(lang, [])
        require(cuts == sorted(set(cuts)) and all(0 < c < len(s) for c in cuts), "bad cuts")
        # Only explicitly approved boundaries may separate a number from adjacent text.
        ends = [0] + cuts + [len(s)]
        i = 0
        start = len(lines)
        while i < len(ends)-1:
            for j in range(len(ends)-1, i, -1):
                part = s[ends[i]:ends[j]]
                left, top, right, bottom = font.getbbox(part)
                w, h = right-left, bottom-top
                if w <= r-x-2*pad and h > 0:
                    break
            else:
                return None
            u = {"left": x+pad, "center": (x+r-w)//2, "right": r-pad-w}[row.get("align","center")]
            lines.append((lang, part, font, left, top, w, h, u))
            i = j
        require("".join(t[1] for t in lines[start:]) == s, "text mismatch")
    total = sum(t[6] for t in lines) + gap*(len(lines)-1)
    if total > b-y-2*pad:
        return None
    v = y+pad if row.get("valign") == "top" else (y+b-total)//2
    placed = []
    for lang, part, font, left, top, w, h, u in lines:
        placed.append((font, (u-left,v-top), dict(lang=lang, text=part, box=[u,v,u+w,v+h])))
        v += h+gap
    return placed

def render(p, out):
    src = Image.open(p["original"]).convert("RGBA")
    clean = Image.open(p["clean"]).convert("RGBA")
    require(src.size == clean.size, "unaligned candidate")
    rows, order = p["labels"], p["order"]
    require(order in (["zh"],["en"],["zh","en"],["en","zh"]), "bad language order")
    require(rows and len({a["id"] for a in rows}) == len(rows), "empty or duplicate IDs")
    regions = []
    for a in rows:
        require(all(a[k] for k in ("id","object","old","source")), "missing provenance")
        for box in (a["erase"], a["zone"]):
            x,y,r,b = box
            require(0 <= x < r <= src.width and 0 <= y < b <= src.height, "outside canvas")
            require(not any(overlap(box,t) for t in p["protect"]), "protected region")
            require(not any(key != a["id"] and overlap(box,t) for key,t in regions), "collision")
            regions.append((a["id"],box))
    pad = p.get("pad",4)
    require(pad >= 1 and 0 < p["min"] <= p["max"], "invalid size")
    for size in range(p["max"],p["min"]-1,-1):
        plans = [layout(a,order,size,pad) for a in rows]
        if all(plans):
            break
    else:
        raise ValueError("no fit: reconsider authorized whitespace or cuts")
    dst = src.copy()
    allowed = Image.new("L",src.size)
    checks = []
    for a, lines in zip(rows,plans):
        box = a["erase"]
        dst.paste(clean.crop(box),box)
        allowed.paste(255,box)
        for font,pos,item in lines:
            mask = Image.new("L",src.size)
            ImageDraw.Draw(mask).text(pos,item["text"],font=font,fill=255)
            ink = mask.getbbox()
            x,y,r,b = item["box"]
            require(ink and x <= ink[0] and y <= ink[1] and ink[2] <= r and ink[3] <= b, "ink overflow")
            before = dst.crop(ink)
            dst.paste(a["color"],(0,0,*dst.size),mask)
            require(before.tobytes()!=dst.crop(ink).tobytes(), "invisible label")
            allowed = ImageChops.lighter(allowed,mask.point(lambda n: 255 if n else 0))
        checks.append({**{k:a[k] for k in ("id","object","source","old","zone","erase")},
                       "expected":{k:a["text"][k] for k in order},
                       "fonts":{k:a["fonts"][k] for k in order},"px":size,
                       "lines":[t[2] for t in lines],"visual":"pending"})
    out.mkdir(parents=True,exist_ok=True)
    image = out/"figure.png"
    dst.save(image)
    diff = ImageChops.difference(Image.open(image),src)
    changed = Image.new("L",src.size)
    for band in diff.split():
        changed = ImageChops.lighter(changed,band)
    outside = ImageChops.subtract(changed,allowed)
    require(not outside.getbbox(), "unexpected export changes")
    report = dict(order=order,labels=checks, outside_changed_pixels=0,
                  original_sha256=digest(p["original"]),clean_sha256=digest(p["clean"]),
                  figure_sha256=digest(image),background_source=p["background_source"])
    (out/"checks.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")

if __name__ == "__main__":
    render(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig")),Path(sys.argv[2]))
