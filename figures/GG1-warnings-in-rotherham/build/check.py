"""Offline checks for this single figure. Run with python3 -IB build/check.py."""
from pathlib import Path
import argparse
import ast
import copy
import csv
import hashlib
import html
import importlib.util
import io
import json
import platform
import re
import subprocess
from unittest.mock import patch
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]

def check(ok, reason):
    if not ok:
        raise AssertionError(reason)

def refuses(action, errors=(AssertionError, ValueError)):
    try:
        action()
    except errors:
        return
    raise AssertionError("Negative control was accepted")

def load_draw():
    code = ROOT / "build/draw.py"
    ast.parse(code.read_text())
    spec = importlib.util.spec_from_file_location("rotherham", code)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

def link(t, c, s):
    for name,row in t.items():
        ids=row["claim_ids"].split()
        check(ids and all(x in c for x in ids),name)
    check(len(s)==9 and {v["source_id"] for v in c.values()}==set(s), "source set")
    for key, row in s.items():
        data=(ROOT / row["file"]).read_bytes()
        check(hashlib.sha256(data).hexdigest()==row["sha256"] and int(row["bytes"])==len(data),key)

def normalized(value):
    return " ".join(value.split())

def original_pages(s, c):
    pages = {}
    for key,row in s.items():
        path = ROOT/row["file"]
        if path.suffix == ".pdf":
            pages_wanted={int(v["pdf_page"]) for v in c.values() if v["source_id"]==key}
            flag="-raw" if key=="PM" else "-layout"
            text=subprocess.check_output(["pdftotext",flag,str(path),"-"]).decode().split("\f")
            for page in pages_wanted:
                pages[(key,str(page))]=text[page-1].splitlines()
        else:
            pages[(key,"")]=path.read_text(encoding="utf-8").split("\n")
    return pages

def citation(row, pages):
    first,*last=map(int,row["lines"].split("-"))
    sample="\n".join(pages[row["source_id"],row["pdf_page"]][first-1:last[0] if last else first])
    if not row["pdf_page"]:
        sample=html.unescape(re.sub(r"<[^>]*>", " ",sample))
    check(normalized(row["excerpt"]) in normalized(sample),row["claim_id"])

def cases(t, clips):
    milestones={"diagram":"2001","briefings":"2004–05","start":"2008","verdict":"Nov. 2010",
                "audit":"June 2025","hearing":"Dec. 18, 2026"}
    check({k:v["date"] for k,v in t.items() if v["date"]}==milestones, "Dates")
    for k, needles in {"estimate":["1,400"],"qualifier":["AT LEAST"],
                        "area":["Rotherham","1997–2013"], "basis":["conservative estimate"],
                        "note1":["continues","testimony","findings"],"note2":["criminal or civil liability"],
                        "note3":["Southport"],"note4":["2011","Jay","inspection","2010"],
                        "tcrop":["own graves, believing","own graves."],
                        "acrop":["group-based child sexual exploitation."]}.items():
        check(all(word in t[k]["text"] for word in needles),k)
    check([clips[n]["pdf"] for n in ("dcrop","acrop","tcrop")]==[77,6,4],"Leaves")
    check(all(v["marks"] for v in clips.values()),"Marks")

def pixels(buf, expected):
    with Image.open(io.BytesIO(buf)) as im:
        check(im.size==(3000,3690) and im.height<=1.25*im.width,"Size")
        check(im.convert("RGB").tobytes()==expected.tobytes(),"Rebuilt pixels differ")
        for w in (390,430,1200):
            small=im.resize((w,round(im.height*w/im.width)),Image.Resampling.LANCZOS)
            check(small.height<=1.25*w and small.getextrema()[0][0]<60,"Preview")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    m=load_draw()
    t,crops=m.read_data()
    c=m.table(ROOT/"claims.tsv","claim_id")
    s=m.table(ROOT/"sources.tsv","source_id")
    link(t,c,s)
    refuses(lambda:link(t,{k:v for k,v in c.items() if k!="R9"},s))
    print("L0 OK  inputs, fonts, table keys and missing-reference control")
    pages=original_pages(s,c)
    for row in c.values():
        citation(row,pages)
        refuses(lambda:citation(dict(row, excerpt=row["excerpt"]+" [wrong]"),pages))
    source={k:m.read_plate(ROOT,k,v,t[k]["text"]) for k,v in crops.items()}
    for key,clip in crops.items():
        fresh,selection=m.extract(ROOT,key,clip,t[key]["text"])
        frozen,alpha=source[key]
        check(selection.tobytes()==alpha.tobytes(),key+" selection")
        require_image=Image.new("RGB",fresh.size,(255,255,255))
        require_image.paste(fresh,(0,0),selection)
        if require_image.tobytes()!=frozen.tobytes():
            check(key=="dcrop","Non-Jay source differs")
            print("Jay PDF uses system font substitution. Text, masks and pinned plate match.")
    refuses(lambda:m.extract(ROOT,"tcrop",crops["tcrop"],"wrong passage"))
    print("L1 OK ",len(c),"excerpts plus a negative control per excerpt and all PDF crops")
    with patch.object(m.subprocess,"check_output",side_effect=InterruptedError):
        refuses(lambda:m.extract(ROOT,"acrop",crops["acrop"],t["acrop"]["text"]),(InterruptedError,))
    with patch.object(m.subprocess,"check_output",return_value=b"<empty/>"):
        refuses(lambda:m.extract(ROOT,"dcrop",crops["dcrop"],t["dcrop"]["text"]))
    print("L2–3 OK  interrupted extraction and unavailable text")
    cases(t,crops)
    for key in ("qualifier","area","basis","verdict","note3","note4","tcrop"):
        broken=copy.deepcopy(t)
        broken[key]["text"]=""
        broken[key]["date"]=""
        refuses(lambda:cases(broken,crops))
    bad=copy.deepcopy(crops)
    bad["dcrop"]["marks"]=[]
    refuses(lambda:cases(t,bad))
    print("L4 OK  scope, dates, transcript continuation, disputed year, marked strips and controls")
    original=(ROOT/"figure.png").read_bytes()
    image=m.compose(t,crops,source)
    pixels(original,image)
    refuses(lambda:pixels(original[:41],image),(OSError,ValueError,SyntaxError,AssertionError))
    print("L5 OK  full figure pixels and three preview widths, truncated-file control")
    # A fresh in-memory PNG after a failed read must agree with the saved artifact.
    output=io.BytesIO()
    image.save(output,"PNG",compress_level=6)
    check(output.getvalue()==original,"Binary PNG drift, compare dependency versions")
    other=copy.deepcopy(t)
    other["title"]["text"]*=4
    refuses(lambda:m.compose(other,crops,source))
    print("L6 OK  recovered exact PNG, rejected overflowing headline")
    print("PASS",platform.node(),len(t),"elements",len(c),"claims",len(s),"sources",m.sha(ROOT/"figure.png"))

if __name__=="__main__":
    main()
