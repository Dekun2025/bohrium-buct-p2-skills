"""Rebind verified content to real OOXML layouts. Python 3.10+."""
import argparse
import hashlib
import io
import json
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
    return tuple(getattr(s, k) for k in ("left","top","width","height"))

def describe(s):
    d = dict(id=s.shape_id, name=s.name, box_emu=box(s), type=str(s.shape_type))
    if s.is_placeholder:
        f = s.placeholder_format
        d.update(idx=f.idx, role=str(f.type), local_geometry=bool(s._element.xpath("./p:spPr/a:xfrm")))
    if s.has_text_frame:
        d["text"] = s.text
    if s.has_table:
        d["cells"] = [[c.text for c in row.cells] for row in s.table.rows]
    if s.has_chart:
        d["chart"] = str(s.chart.chart_type)
    if hasattr(s,"shapes"):
        d["children"] = [describe(k) for k in s.shapes]
    return d

def chain(layout):
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from lxml import etree as et
    m = layout.slide_master
    theme = m.part.part_related_by(RT.THEME)
    xml = et.fromstring(theme.blob)
    return dict(layout=str(layout.part.partname), master=str(m.part.partname),
                theme=str(theme.partname),theme_hash=hashlib.sha256(theme.blob).hexdigest(),
                fonts=xml.xpath('//*[local-name()="latin" or @script="Hans" or local-name()="ea"]/@typeface'),
                colors=xml.xpath('//*[local-name()="clrScheme"]/*/*/@val'))

def inventory(p):
    return dict(size=[p.slide_width,p.slide_height],
        masters=[dict(shapes=[describe(x) for x in m.shapes],
            layouts=[dict(key=[i,j],name=l.name,**chain(l),slots=[describe(s) for s in l.placeholders])
                     for j,l in enumerate(m.slide_layouts)]) for i,m in enumerate(p.slide_masters)],
        slides=[dict(page=i+1,**chain(s.slide_layout),objects=[describe(x) for x in s.shapes],
                notes=s.notes_slide.notes_text_frame.text if s.has_notes_slide and s.notes_slide.notes_text_frame else "")
                for i,s in enumerate(p.slides)])

def verify(root, source):
    path = root/source["file"]
    if path.suffix.lower()==".pdf":
        import fitz
        with fitz.open(path) as doc:
            n = source["page"]
            if not 1 <= n <= len(doc):
                raise ValueError("PDF page outside source")
            text = doc[n-1].get_text()
    elif "line" in source:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        if not 1 <= source["line"] <= len(lines):
            raise ValueError("Invalid source line")
        text = lines[source["line"]-1]
    else:
        if not source.get("locator"):
            raise ValueError("Missing source locator")
        return dict(source,sha256=digest(path),literal_match=None)
    q = compact(source["quote"])
    return dict(source,sha256=digest(path),literal_match=bool(q and q in compact(text)))

def visual(slide, target, spec, obj, root, row):
    from PIL import Image
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    x,y,w,h = box(target)
    if obj is not None and obj.has_table:
        cells = [[c.text for c in r.cells] for r in obj.table.rows]
        if any(c.is_merge_origin for c in obj.table.iter_cells()):
            raise ValueError("Merged cells require explicit remapping")
    else:
        cells = spec.get("cells")
    if cells:
        table = slide.shapes.add_table(len(cells),len(cells[0]),x,y,w,h).table
        for i,line in enumerate(cells):
            if len(line)!=len(cells[0]):
                raise ValueError("Ragged table")
            for j,v in enumerate(line):
                table.cell(i,j).text = str(v)
        row["cells"] = cells
    elif "series" in spec:
        data = CategoryChartData()
        data.categories = spec["categories"]
        for label,values in spec["series"].items():
            if len(values)!=len(data.categories):
                raise ValueError("Series length mismatch")
            data.add_series(label,values)
        chart = slide.shapes.add_chart(getattr(XL_CHART_TYPE,spec["kind"]),x,y,w,h,data).chart
        chart.has_legend = len(spec["series"])>1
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
            if obj.shape_type!=MSO_SHAPE_TYPE.PICTURE:
                raise ValueError("Use verified data for charts or an original picture")
            blob = obj.image.blob
            if any((obj.crop_left,obj.crop_top,obj.crop_bottom,obj.crop_right,obj.rotation)):
                row["warnings"].append("Original image used without starter crop or rotation")
        else:
            blob = (root/spec["file"]).read_bytes()
        with Image.open(io.BytesIO(blob)) as im:
            a,b = im.size
        scale = min(w/a,h/b)
        dw,dh = int(a*scale),int(b*scale)
        slide.shapes.add_picture(io.BytesIO(blob),x+(w-dw)//2,y+(h-dh)//2,dw,dh)
        row["image"] = dict(hash=hashlib.sha256(blob).hexdigest(),pixels=[a,b],
                            aspect_error=abs(dw*b/(dh*a)-1),ppi=round(a*914400/dw))
    target._element.getparent().remove(target._element)
    row["changes"].append("Independent editable object fitted to layout slot. Position will not follow slot edits.")

def build(root, plan, out, rows):
    from pptx import Presentation
    from pptx.enum.shapes import PP_PLACEHOLDER as PH
    from pptx.util import Pt
    p = Presentation(root/plan["template"])
    start = Presentation(root/plan["starter"]) if plan.get("starter") else None
    ids = p.slides._sldIdLst
    for entry in list(ids):
        p.part.drop_rel(entry.rId)
        ids.remove(entry)
    for i,page in enumerate(plan["pages"],1):
        a,b = page["layout"]
        if min(a,b)<0:
            raise ValueError("Invalid layout key")
        layout = p.slide_masters[a].slide_layouts[b]
        slide = p.slides.add_slide(layout)
        row = dict(page=i,layout_key=[a,b],seconds=page["seconds"],notes=page["notes"],
                   start=page.get("start"),changes=list(page["changes"]),sources=[],warnings=[],mapping=[])
        rows.append(row)
        warn = row["warnings"].append
        for src in page["sources"]:
            try:
                record = verify(root,src)
                row["sources"].append(record)
                if record["literal_match"] is not True:
                    warn("Check source visually: "+src["file"])
            except Exception as exc:
                warn("Source unavailable: "+str(exc))
        if row["seconds"]<=0:
            warn("Check speaking time")
        if not row["sources"] or not page["notes"].strip():
            warn("Incomplete evidence or narration")
        original = {}
        if start and page.get("start"):
            if not 1 <= page["start"] <= len(start.slides):
                raise ValueError("Starter slide outside deck")
            original = {s.shape_id:s for s in start.slides[page["start"]-1].shapes}
        elif start:
            warn("No starter mapping for new page")
        slots = [s for s in slide.placeholders if s.placeholder_format.type not in
                 (PH.DATE,PH.FOOTER,PH.SLIDE_NUMBER)]
        used = set()
        roles = ["title","body","visual"]
        for role in roles:
            if role not in page:
                if role=="title":
                    warn("Missing title")
                continue
            spec = page[role]
            spec = {"text":spec} if isinstance(spec,str) else spec
            obj = original.get(spec.get("shape"))
            if "shape" in spec and obj is None:
                warn("Unknown source shape "+str(spec["shape"]))
            candidates = [s for s in slots if s.placeholder_format.idx not in used]
            if "idx" in spec:
                candidates = [s for s in candidates if s.placeholder_format.idx==spec["idx"]]
            else:
                candidates = [s for s in candidates if (s.placeholder_format.type in (PH.TITLE,PH.CENTER_TITLE))==(role=="title")]
            if "box" in spec:
                target = slide.shapes.add_textbox(*(Pt(v) for v in spec["box"]))
                warn(role+" uses an explicit box in points")
                idx = None
            elif candidates:
                target = candidates[0]
                idx = target.placeholder_format.idx
                used.add(idx)
            else:
                warn("No slot for "+role+"; select another layout or supply box")
                continue
            row["mapping"].append(dict(role=role,shape=spec.get("shape"),idx=idx,box=box(target)))
            if role=="visual":
                row["reference"] = spec["ref"]
                if spec["ref"] not in row.get("title","")+" "+row.get("body",""):
                    warn("Figure reference missing in visible text")
                try:
                    visual(slide,target,spec,obj,root,row)
                except Exception as exc:
                    warn("Visual unavailable: "+str(exc))
                continue
            text = spec.get("text",getattr(obj,"text",""))
            if not text.strip():
                warn("Empty "+role)
            row[role] = text
            target.text = text
            if "pt" in spec:
                for para in target.text_frame.paragraphs:
                    for r in para.runs:
                        r.font.size = Pt(spec["pt"])
                row["changes"].append(f"{role} size override {spec['pt']} pt")
        if row.get("reference") and not any(row["reference"] in str(s.get("quote",""))+" "+str(s.get("locator","")) for s in row["sources"]):
            warn("Check figure number against source")
        row["unmapped"] = sorted(set(original)-{k["shape"] for k in row["mapping"]})
        for s in slots:
            if s.placeholder_format.idx not in used:
                s._element.getparent().remove(s._element)
        notes = slide.notes_slide.notes_text_frame
        if notes is not None:
            notes.text = page["notes"]+"\n"+json.dumps(page["sources"],ensure_ascii=False)
        else:
            warn("No notes body")
    p.save(out/"deck.pptx")
    with ZipFile(out/"deck.pptx") as z:
        if z.testzip():
            raise ValueError("Corrupt package")
    final = Presentation(out/"deck.pptx")
    audit = inventory(final)
    for row,s in zip(rows,audit["slides"],strict=True):
        row["inheritance"] = {k:s[k] for k in ("layout","master","theme","theme_hash")}
        row["theme_latin"] = [v for v in s["fonts"] if v][:1]
        rects = []
        for shape in s["objects"]:
            x,y,w,h = shape["box_emu"]
            if None in (x,y,w,h):
                row["warnings"].append("Unresolved geometry")
                continue
            if min(x,y)<0 or x+w>p.slide_width+2 or y+h>p.slide_height+2:
                row["warnings"].append("Outside slide: "+shape["name"])
            for l,t,r,b in rects:
                if min(r,x+w)-max(l,x)>12700 and min(b,y+h)-max(t,y)>12700:
                    row["warnings"].append("Check overlap: "+shape["name"])
            rects.append((x,y,x+w,y+h))
    save(out/"audit.json",audit)

def render(out,rows,engine):
    if engine=="none":
        raise RuntimeError("Export skipped")
    if engine=="office":
        import win32com.client
        app = win32com.client.Dispatch("PowerPoint.Application")
        pres = app.Presentations.Open(str((out/"deck.pptx").resolve()),True,False,False)
        try:
            pres.SaveAs(str((out/"deck.pdf").resolve()),32)
            for i,s in enumerate(pres.Slides,1):
                s.Export(str((out/f"native-{i}.png").resolve()),"PNG",1440)
        finally:
            pres.Close()
    else:
        command = shutil.which("soffice") or shutil.which("libreoffice")
        if not command:
            raise RuntimeError("Missing LibreOffice")
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            subprocess.run([command,"-env:UserInstallation="+Path(tmp).resolve().as_uri(),
                "--headless","--convert-to","pdf","--outdir",str(out),str(out/"deck.pptx")],
                timeout=100, check=True)
    import fitz
    with fitz.open(out/"deck.pdf") as doc:
        if len(doc)!=len(rows):
            raise ValueError("PDF page count mismatch")
        for i,(row,page) in enumerate(zip(rows,doc),1):
            page.get_pixmap(matrix=fitz.Matrix(1440/page.rect.width,1440/page.rect.width)).save(out/f"page-{i}.png")
            text = compact(page.get_text())
            spans = [s for block in page.get_text("dict",flags=0)["blocks"] for line in block.get("lines",[]) for s in line["spans"]]
            row["pdf"] = dict(fonts=sorted({s["font"] for s in spans}),
                sizes=sorted({round(s["size"],1) for s in spans}),images=len(page.get_image_info()),
                preview=f"page-{i}.png")
            if row.get("theme_latin") and any(c.isascii() and c.isalpha() for c in row.get("title","")):
                requested = compact(row["theme_latin"][0]).lower()
                if not any(requested in compact(f).lower() for f in row["pdf"]["fonts"]):
                    row["warnings"].append("Check theme heading font against PDF: "+requested)
            if any(c in text for c in ("�","□","\x00")):
                row["warnings"].append("Inspect possible missing glyphs")
            # Match rendered lines of each field to its source slot, in points.
            lines = [line for block in page.get_text("dict",flags=0)["blocks"] for line in block.get("lines",[])]
            for m in row.get("mapping",[]):
                value = compact(row.get(m["role"],""))
                if not value or None in m["box"]:
                    continue
                x,y,w,h = [v/12700 for v in m["box"]]
                matched = []
                for line in lines:
                    t = compact("".join(s["text"] for s in line["spans"])).lstrip("•")
                    if t and len(t)>=2 and t in value:
                        matched.append(line["bbox"])
                m["pdf_lines"] = matched
                if any(l<x-4 or t<y-4 or r>x+w+4 or b>y+h+4 for l,t,r,b in matched):
                    row["warnings"].append("Inspect text beyond slot: "+m["role"])
            for field in ("title","body"):
                if any(compact(t) not in text for t in row.get(field,"").splitlines()):
                    row["warnings"].append("Check PDF text: "+field)
            if "image" in row and not row["pdf"]["images"]:
                row["warnings"].append("No raster image in PDF")
            if any(s["bbox"][0]<-1 or s["bbox"][2]>page.rect.width+1 or s["bbox"][3]>page.rect.height+1 for s in spans):
                row["warnings"].append("PDF text near/outside page edge")

def keys(contract):
    if isinstance(contract,dict):
        if "properties" in contract and isinstance(contract["properties"],dict):
            return list(contract["properties"])
        for k in ("fields","required_fields","required"):
            if isinstance(contract.get(k),list):
                return keys(contract[k])
        return list(contract)
    if isinstance(contract,list):
        return [v if isinstance(v,str) else v.get("name",v.get("key")) for v in contract]
    return []

def run(root,plan_path,out,engine):
    case = read(root/"case.json")
    contract = case["output_contract"]
    names = keys(contract)
    if out.exists() and any(out.iterdir()):
        raise ValueError("Use an empty output folder for each pass")
    out.mkdir(parents=True,exist_ok=True)
    rows,issues = [],[]
    result = dict.fromkeys(names)
    result.update(case_id=case["case_id"],output_contract=contract,status="partial",pages=rows,
                  issues=issues,renderer=engine,uncertainty=[],review="Science and visual review pending")
    save(out/"result.json",result)
    try:
        plan = read(plan_path)
        if not (root/"task.md").is_file():
            issues.append("Locate and read task.md separately")
        else:
            result["task_hash"] = digest(root/"task.md")
        if not names:
            issues.append("Resolve contract fields manually")
        result.update(uncertainty=plan["uncertainty"], audience=plan["audience"],
            inputs={k:{"file":plan[k],"sha256":digest(root/plan[k])} for k in ("template","starter") if plan.get(k)},
            plan_hash=digest(plan_path))
        if len(plan["pages"])!=plan["count"] or sum(x["seconds"] for x in plan["pages"])!=plan["seconds"]:
            issues.append("Page or timing mismatch")
        build(root,plan,out,rows)
        save(out/"result.json",result)
        try:
            render(out,rows,engine)
        except Exception as e:
            issues.append("Export: "+str(e))
        for name,v in plan["fields"].items():
            if name in result and result[name] is not None:
                continue
            if isinstance(v,str) and v.endswith((".pdf",".pptx",".png")) and not (out/v).is_file():
                issues.append("Missing "+v)
                continue
            result[name] = rows if v=="@pages" else v
        for name in names:
            if result.get(name) is None:
                issues.append("Unresolved field "+str(name))
        result["artifact_hashes"] = {p.name:digest(p) for p in out.iterdir() if p.is_file() and p.name!="result.json"}
    except Exception as exc:
        issues.append(type(exc).__name__+": "+str(exc))
    save(out/"result.json",result)
    print(json.dumps(dict(issues=issues, warnings=[r["warnings"] for r in rows]),ensure_ascii=True))
    return int(bool(issues or any(r["warnings"] for r in rows)))

if __name__=="__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("input",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--plan",type=Path)
    cli.add_argument("--engine",choices=["lo","office","none"],default="lo")
    cli.add_argument("--inspect",action="store_true")
    args = cli.parse_args()
    if args.inspect:
        from pptx import Presentation
        save(args.output,inventory(Presentation(args.input)))
    else:
        raise SystemExit(run(args.input,args.plan or args.input/"plan.json",args.output,args.engine))
