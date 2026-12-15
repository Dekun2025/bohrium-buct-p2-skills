"""Inspect a template, compose from layouts, or patch existing runs by stable IDs."""
import argparse
import hashlib
import json
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile
from decimal import Decimal

from lxml import etree as ET
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Pt

def check(ok, message):
    if not ok:
        raise ValueError(message)

def digest(b):
    return hashlib.sha256(b).hexdigest()

def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))

def dump(p, data):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(p)

def objects(group):
    for s in group.shapes:
        yield s
        if hasattr(s, "shapes"):
            yield from objects(s)

def note(sl):
    if sl.has_notes_slide:
        f = sl.notes_slide.notes_text_frame
        return f.text if f else None
    return None

def inspect(pr):
    def info(s):
        return dict(id=s.shape_id, name=s.name, slot=s.placeholder_format.idx if s.is_placeholder else None,
                    rect=[s.left,s.top,s.width,s.height], text=getattr(s,"text",None),
                    table=[[c.text for c in row.cells] for row in s.table.rows] if s.has_table else None,
                    chart=s.has_chart)
    return dict(size=[pr.slide_width,pr.slide_height],
                masters=[[dict(layout=l.name,slots=[info(s) for s in l.placeholders])
                          for l in m.slide_layouts] for m in pr.slide_masters],
                slides=[dict(id=s.slide_id, layout=s.slide_layout.name,notes=note(s),
                             objects=[info(o) for o in objects(s)]) for s in pr.slides])

def fill(sl, idx, value, root):
    ph = sl.placeholders[int(idx)]
    if isinstance(value,str):
        ph.text = value
        return ph
    x,y,w,h = ph.left, ph.top, ph.width, ph.height
    check(None not in (x,y,w,h), "unknown slot geometry")
    if "table" in value:
        rows = value["table"]
        n = len(rows[0])
        check(all(len(r)==n for r in rows), "ragged table")
        obj = sl.shapes.add_table(len(rows),n,x,y,w,h)
        for i,row in enumerate(rows):
            for j,t in enumerate(row):
                check(isinstance(t,str),"use exact cell strings")
                obj.table.cell(i,j).text = t
    elif "series" in value:
        d = CategoryChartData()
        d.categories = value["categories"]
        fmt = value["format"]
        for label,vals in value["series"].items():
            check(len(vals)==len(value["categories"]), "category mismatch")
            nums=[Decimal(t) for t in vals]
            check(all(isinstance(t,str) and v.is_finite() and Decimal(str(float(v)))==v
                      for t,v in zip(vals,nums)), "unsafe numeric conversion")
            d.add_series(label,[float(t) for t in nums],number_format=fmt)
        obj=sl.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED,x,y,w,h,d)
        c=obj.chart
        # Keep workbook cells numerically identical to the input decimals.
        wb=c.part.chart_workbook.xlsx_part
        stream=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(wb.blob)) as source, zipfile.ZipFile(stream,"w") as target:
            for name in source.namelist():
                data=source.read(name)
                if name=="xl/worksheets/sheet1.xml":
                    xml=ET.fromstring(data)
                    for row,values in zip(xml.findall(".//{*}row")[1:],zip(*value["series"].values()),strict=True):
                        for cell,v in zip(row.findall("{*}c")[1:],values,strict=True):
                            cell.find("{*}v").text=str(Decimal(v))
                    data=ET.tostring(xml,encoding="UTF-8",xml_declaration=True)
                target.writestr(name,data,zipfile.ZIP_DEFLATED)
        wb.blob=stream.getvalue()
        c.has_legend=len(value["series"])>1
        if all(Decimal(v)>=0 for vals in value["series"].values() for v in vals):
            c.value_axis.minimum_scale=0
        c.value_axis.tick_labels.number_format="General"
        c.plots[0].has_data_labels=True
        c.plots[0].data_labels.number_format=fmt
        c.plots[0].data_labels.font.size=Pt(16)
    else:
        obj=sl.shapes.add_picture(str(root/value["image"]),x,y,width=w)
        if obj.height>h:
            obj.width=round(obj.width*h/obj.height)
            obj.height=h
        obj.left=x+(w-obj.width)//2
        obj.top=y+(h-obj.height)//2
    ph._element.getparent().remove(ph._element)
    return obj

def compose(pr,pages,root,dest):
    ids=pr.slides._sldIdLst
    for el in list(ids):
        pr.part.drop_rel(el.rId)
        ids.remove(el)
    changes=[]
    for page in pages:
        m=pr.slide_masters[page.get("master",0)]
        sl=pr.slides.add_slide(m.slide_layouts[page["layout"]])
        diff=[]
        for idx,value in page["slots"].items():
            obj=fill(sl,idx,value,root)
            diff.append(dict(id=obj.shape_id,slot=idx,after=value))
        sl.notes_slide.notes_text_frame.text=page["notes"]
        changes.append(diff)
    pr.save(str(dest))
    return changes

def patch(pr,src,pages,dest,original_names):
    by_id={s.slide_id:s for s in pr.slides}
    order=[p["id"] for p in pages]
    check(sorted(order)==sorted(by_id),"edit must be a permutation of original IDs")
    parts={}
    changes=[]
    def save(part):
        parts[original_names.get(part,str(part.partname).lstrip("/"))]=part.blob
    for p in pages:
        sl=by_id[p["id"]]
        diff=[]
        for op in p.get("edits",[]):
            target=op["object"]
            if target=="notes":
                check(sl.has_notes_slide,"no existing notes part")
                f=sl.notes_slide.notes_text_frame
                part=sl.notes_slide.part
            else:
                matches=[s for s in objects(sl) if s.shape_id==target]
                check(len(matches)==1,"missing/ambiguous object")
                s=matches[0]
                f=s.table.cell(*op["cell"]).text_frame if "cell" in op else s.text_frame
                part=sl.part
            check(op.get("reason"),"missing change reason")
            old=op["old"]
            runs=[r for para in f.paragraphs for r in para.runs if old in r.text]
            check(old and len(runs)==1 and runs[0].text.count(old)==1,"missing/ambiguous run")
            runs[0].text=runs[0].text.replace(old,op["new"])
            save(part)
            diff.append(op)
        changes.append(diff)
    if order!=list(by_id):
        ids=pr.slides._sldIdLst
        nodes={el.id:el for el in ids}
        for sid in order:
            ids.append(nodes[sid])
        save(pr.part)
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(dest,"w") as b:
        check(set(parts)<=set(a.namelist()),"new part in patch")
        for name in a.namelist():
            b.writestr(name,parts.get(name,a.read(name)),zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(dest) as b:
        check(all(a.read(n)==b.read(n) for n in a.namelist() if n not in parts),"unplanned part")
    return changes

def render(deck,out):
    tool=shutil.which("soffice") or shutil.which("libreoffice")
    check(tool,"no LibreOffice renderer")
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([tool,"-env:UserInstallation="+Path(d).resolve().as_uri(),"--headless",
                        "--convert-to","pdf","--outdir",d,str(deck)],check=True,timeout=120)
        pdf=Path(d)/deck.with_suffix(".pdf").name
        check(pdf.stat().st_size>0,"empty PDF")
        shutil.copyfile(pdf,out/pdf.name)
        subprocess.run(["pdftoppm","-scale-to","1280","-png",str(pdf),str(out/"page")],
                       check=True,timeout=90)

def run(plan,out,case=None,preview=True):
    p=read(plan)
    root=plan.parent
    src=(root/p["source"]).resolve()
    out.mkdir(parents=True,exist_ok=True)
    deck=out/"deck.pptx"
    check(not any(out.iterdir()),"choose a fresh output directory")
    meta=read(case) if case else {}
    contract=meta.get("output_contract",{})
    keys=contract.get("properties",contract) if isinstance(contract,dict) else contract
    if isinstance(keys,str):
        keys=[keys]
    result={k if isinstance(k,str) else k.get("name",k.get("field")):None
            for k in (keys or []) if isinstance(k,str) or isinstance(k,dict) and (k.get("name") or k.get("field"))}
    result.update(case_id=meta.get("case_id",p.get("case_id")),status="partial",
                  output_contract=contract,uncertainty=p.get("uncertainty",[]),review="pending")
    report=out/"result.json"
    dump(report,result)
    try:
        pr=Presentation(str(src))
        original_names={part:str(part.partname).lstrip("/") for part in pr.part.package.iter_parts()}
        before=inspect(pr)
        pages=p["pages"]
        check(len(pages)==p["count"]>0,"page count")
        check(sum(x["seconds"] for x in pages)==p["seconds"] and p["audience"],"brief")
        for x in pages:
            check(x["role"] and x["sources"] and x["claim"] and x["seconds"]>0,"page evidence")
        result.update(source=src.name,source_sha256=digest(src.read_bytes()),audience=p["audience"],
                      seconds=p["seconds"],mode=p["mode"])
        check(p["mode"] in ("generate","edit"),"unknown mode")
        changes=patch(pr,src,pages,deck,original_names) if p["mode"]=="edit" else compose(pr,pages,root,deck)
        with zipfile.ZipFile(deck) as z:
            check(z.testzip() is None,"CRC failure")
        slides=inspect(Presentation(str(deck)))["slides"]
        check(len(slides)==len(pages),"roundtrip count")
        original={s["id"]:(i,s) for i,s in enumerate(before["slides"],1)}
        rows=[]
        for i,(page,s,diff) in enumerate(zip(pages,slides,changes),1):
            prev=None
            if p["mode"]=="edit":
                check(s["id"]==page["id"],"wrong order")
                prev,old=original[s["id"]]
                touched={o["object"] for o in diff}
                check([o for o in old["objects"] if o["id"] not in touched]==
                      [o for o in s["objects"] if o["id"] not in touched],"object drift")
                check("notes" in touched or old["notes"]==s["notes"],"notes drift")
            else:
                check(page["notes"]==s["notes"],"lost notes")
            rows.append(dict(number=i,previous=prev,id=s["id"],layout=s["layout"],notes=s["notes"],
                             diff=diff,**{k:page[k] for k in ("claim","role","seconds","sources")}))
        result.update(deck=deck.name,sha256=digest(deck.read_bytes()),pages=rows)
        dump(report,result)
        if preview:
            render(deck.resolve(),out.resolve())
            result["pdf"]="deck.pdf"
            result["previews"]=sorted(a.name for a in out.glob("page-*.png"))
            check(len(result["previews"])==len(pages),"preview count")
    except Exception as e:
        result["error"]=str(e)
        raise
    finally:
        dump(report,result)
    return result

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("file",type=Path)
    ap.add_argument("--out",type=Path)
    ap.add_argument("--case",type=Path)
    ap.add_argument("--no-render",action="store_true")
    a=ap.parse_args()
    if a.out:
        run(a.file,a.out,a.case,not a.no_render)
    else:
        print(json.dumps(inspect(Presentation(str(a.file))),ensure_ascii=False,indent=2))
