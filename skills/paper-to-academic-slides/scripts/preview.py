"""Render through LibreOffice, or inspect a fresh PDF exported by the user."""
import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

import pypdfium2 as pdf
from deck import read, write, compact, require

a = argparse.ArgumentParser()
a.add_argument("folder", type=Path)
a.add_argument("--exported-by")
args = a.parse_args()
out = args.folder.resolve()
r = read(out/"result.json")
deck = out/r["deck"]
target = deck.with_suffix(".pdf")
renderer = args.exported_by
if not renderer:
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    require(exe, "Need LibreOffice or an actual PDF export")
    renderer = subprocess.check_output([exe, "--version"], text=True, timeout=15).strip()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        subprocess.run([exe, "-env:UserInstallation="+(tmp/"profile").as_uri(),
                        "--headless", "--convert-to", "pdf", "--outdir", str(tmp),
                        str(deck)], check=True, timeout=90)
        shutil.copyfile(tmp/target.name, target)
require(target.stat().st_mtime + 1 >= deck.stat().st_mtime, "stale PDF")
doc = pdf.PdfDocument(target)
require(len(doc) == len(r["slides"]), "export count mismatch")
miss = {}
images = []
for i, s in enumerate(r["slides"]):
    page = doc[i]
    name = f"page-{i+1:02}.png"
    page.render(scale=2).to_pil().save(out/name)
    images.append(name)
    text = compact(page.get_textpage().get_text_bounded())
    expected = [s["title"], s["citation"], *s["body"].splitlines()]
    expected.extend(v for row in s.get("table", []) for v in row)
    diff = [x for x in expected if compact(x) not in text]
    if diff:
        miss[i+1] = diff
r.update(pdf=target.name, previews=images, renderer=renderer, text_review=miss)
r["pending"] = [x for x in r["pending"] if x != "render"]
write(out/"result.json", r)
print("Inspect PNGs and reconcile PDF text differences:", miss)
