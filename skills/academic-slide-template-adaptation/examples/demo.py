"""Generate a synthetic research note and an editable source deck in a new folder."""
import json
import sys
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches
from pptx.oxml.ns import qn
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from lxml import etree as ET
from PIL import Image, ImageDraw

root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=False)
def write(name, content):
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False, indent=2)
    (root/name).write_text(content, encoding="utf8")

write("case.json", {"case_id":"synthetic-pairs","output_contract":{"slides":"file","evidence":"array","export":"file"}})
write("task.md", "Explain paired readings to lab trainees in 120 seconds on four slides. Use target.pptx and adapt draft.pptx.")
lines = [
    "Paired sensor readings. Does a higher setting coincide with a higher reading?",
    "Method. One sensor measured both settings in three paired trials. Values in mV.",
    "Fig. 1. A: 10, 12, 14 mV. B: 12, 14, 16 mV. Each B minus A is 2 mV.",
    "Limits. Three pairs from one sensor cannot establish reproducibility across sensors."
]
write("note.txt", "\n".join(lines))
p = Presentation()
theme = p.slide_master.part.part_related_by(RT.THEME)
xml = ET.fromstring(theme.blob)
xml.find(".//"+qn("a:dk2"))[0].set("val","103F52")
for tag in ("a:majorFont","a:minorFont"):
    xml.find(".//"+qn(tag)+"/"+qn("a:latin")).set("typeface","Arial")
theme._blob = ET.tostring(xml)
p.slides.add_slide(p.slide_layouts[0]).shapes.title.text = "Template sample"
p.slide_master._element.xpath(".//p:titleStyle//a:schemeClr")[0].set("val","dk2")
p.slide_master._element.xpath(".//p:titleStyle//a:defRPr")[0].set("sz","3800")
p.save(root/"target.pptx")

# A source figure with explicit paired labels. Connect readings within a trial only.
img = Image.new("RGB",(900,680),"white")
draw = ImageDraw.Draw(img)
draw.text((40,20),"Reading (mV)",font_size=50,fill="#103F52")
for x,label in [(230,"A"),(665,"B")]:
    draw.text((x,600),label,font_size=54,anchor="mt",fill="#103F52")
for a in (10,12,14):
    y = 555-(a-10)*72
    draw.line((230,y,665,y-144),fill="#137667",width=7)
    for x,h,n in [(230,y,a),(665,y-144,a+2)]:
        draw.ellipse((x-12,h-12,x+12,h+12),fill="#103F52")
        draw.text((x+(-70 if x==230 else 70),h),str(n),font_size=54,anchor="mm",fill="#103F52")
img.save(root/"pairs.png")
draft = Presentation()
draft.slide_width = Inches(13.333)
titles = ["Paired sensor readings","How we paired the readings","B was 2 mV higher in each pair","What three pairs can tell us"]
bodies = ["How did readings change between settings A and B?",
          "We tested one sensor at two settings.\nEach of the three trials included both settings.",
          "Each line in Fig. 1 links one pair.\nAll three lines rise by 2 mV.",
          "All three trials used the same sensor.\nWe need more sensors to test reproducibility."]
notes = ["Introduce the question and the two settings.","Compare within each trial to keep the sensor fixed.",
         "Follow one line at a time. The readings start at 10, 12 and 14 mV.",
         "Do not infer a population effect. The next experiment should repeat the comparison on other sensors."]
pages = []
for i,title in enumerate(titles):
    s = draft.slides.add_slide(draft.slide_layouts[1])
    s.shapes.title.text = title
    t = s.placeholders[1]
    t.text = bodies[i]
    page = dict(layout=[0,[0,1,3,1][i]],start=i+1,title={"shape":s.shapes.title.shape_id},
                body={"shape":t.shape_id},notes=notes[i],seconds=[15,30,45,30][i],
                sources=[dict(file="note.txt",line=i+1,quote=lines[i])],
                changes=["Map widescreen draft to the target placeholders"])
    if i==2:
        t.width = Inches(5)
        pic = s.shapes.add_picture(str(root/"pairs.png"), Inches(6), Inches(2),width=Inches(6))
        page["visual"] = {"shape":pic.shape_id,"ref":"Fig. 1"}
    pages.append(page)
draft.save(root/"draft.pptx")
write("plan.json",dict(template="target.pptx",starter="draft.pptx",audience="lab trainees",
     count=4,seconds=120,pages=pages,uncertainty=["Synthetic example with one sensor."],
     fields={"slides":"deck.pptx","evidence":"@pages","export":"deck.pdf"}))
