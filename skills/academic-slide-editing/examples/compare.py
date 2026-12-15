"""Run after demo.py and generation to gen/. Synthetic hyperlink for formatting tests."""
from pathlib import Path
import json
import sys
from pptx import Presentation
from pptx.dml.color import RGBColor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from deck import run,read,dump,digest

pr=Presentation("gen/deck.pptx")
s=pr.slides[1].placeholders[2]
s.text_frame.paragraphs[0].runs[0].text="Filter B removed 86.70%."
r=s.text_frame.paragraphs[2].runs[0]
r.font.bold=True
r.font.color.rgb=RGBColor.from_string("174774")
r.hyperlink.address="https://example.org/#table1"
pr.save("start.pptx")
p=read("plan.json")
p.update(mode="edit",source="start.pptx")
p["pages"]=[dict(id=pr.slides[i].slide_id,**{k:p["pages"][i][k] for k in ("claim","role","seconds","sources")})
            for i in (0,2,1)]
p["pages"][2]["edits"]=[dict(object=s.shape_id,old="86.70%.",new="86.70% in this run.",reason="restore scope")]
dump(Path("edit.json"),p)
run(Path("edit.json"),Path("edit"),preview=False)
q=Presentation("start.pptx")
obj=q.slides[1].placeholders[2]
obj.text=obj.text.replace("86.70%.","86.70% in this run.")
ids=q.slides._sldIdLst
ids.append(ids[1])
q.save("baseline.pptx")
for path in ("baseline.pptx","edit/deck.pptx"):
    deck=Presentation(path)
    t=deck.slides[2].placeholders[2]
    assert t.text==read("plan.json")["pages"][1]["slots"]["2"]
    assert [sl.slide_id for sl in deck.slides]==[page["id"] for page in p["pages"]]
    r=t.text_frame.paragraphs[2].runs[0]
    keep=[bool(r.font.bold),r.font.color.type is not None and str(r.font.color.rgb)=="174774",
          r.hyperlink.address=="https://example.org/#table1"]
    print(path,"bold/color/link",keep,"objects needing repair",int(not all(keep)))
