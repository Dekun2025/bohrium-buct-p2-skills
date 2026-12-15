"""Synthetic input only. Run in an empty working directory."""
import json
from pathlib import Path
from pptx import Presentation

def write(name,data):
    Path(name).write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding="utf8")

def demo():
    p=Presentation()
    p.save("template.pptx")
    Path("source.txt").write_text("Synthetic methods [1]: One run per filter on the same test bench.\n"
        "Table 1 [1]: Removal (%) at 1 L/min. Filter A 82.40, Filter B 86.70.\n"
        "Limit [1]: No replication or uncertainty estimates.\n",encoding="utf8")
    a,b=Path("source.txt").read_text(encoding="utf8").splitlines()[1].split(". ")[1].replace(",","").rstrip(".").split()[2::3]
    pages=[
        dict(role="question",claim="Compare two filters at fixed flow",seconds=15,
             sources=["source.txt lines 1–2 [1]"],layout=0,
             slots={"0":"Filter performance at 1 L/min","1":"Synthetic bench study [1]"},
             notes="How much did each filter remove at the same flow rate?"),
        dict(role="result",claim="B recorded higher removal in this run",seconds=45,
             sources=["source.txt Table 1 [1]"],layout=3,
             slots={"0":"Removal at 1 L/min","1":{"categories":["Filter A","Filter B"],
             "series":{"Removal (%)":[a,b]},"format":"0.00"},
             "2":f"Filter B removed {b}% in this run.\nFilter A removed {a}%.\nSource [1], Table 1"},
             notes="Read the labels as percentages. The observed gap is descriptive only."),
        dict(role="method and limits",claim="One run per filter cannot establish repeatability",seconds=30,
             sources=["source.txt lines 1, 3 [1]"],layout=1,
             slots={"0":"One run per filter","1":"Both filters used the same bench.\nNo repeat measurements were available [1]."},
             notes="We cannot estimate run-to-run variation or conclude that either filter consistently performs better.")]
    write("plan.json",dict(case_id="demo",mode="generate",source="template.pptx",audience="lab group",
                           count=3,seconds=90,pages=pages,uncertainty=["Single run per filter"]))
if __name__=="__main__":
    demo()
