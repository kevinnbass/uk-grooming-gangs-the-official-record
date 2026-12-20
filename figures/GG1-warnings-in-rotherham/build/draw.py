"""Rebuild the Rotherham record from the local tables and official PDF pages."""
import argparse
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parents[1]
STYLE = dict(paper="#faf9f5", ink="#141413", body="#4a4843", muted="#77736a",
             line="#e1dcd0", accent="#c96442", text="#9a3e20",
             serif="newsreader.woff2", sans="inter.woff2")
W, H, LEFT, RIGHT = 3000, 3690, 132, 2868
SCALE = 10

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def table(path, key):
    with path.open(encoding="utf-8", newline="") as data:
        rows = list(csv.DictReader(data, delimiter="\t"))
    indexed = {r[key]: r for r in rows}
    require(len(indexed) == len(rows) and rows and all(indexed), f"Check keys of {path.name}")
    return indexed

def read_data(root=BASE):
    for raw in (root / "build/input.sha256").read_text().splitlines():
        expected, name = raw.split("  ")
        require(sha(root / name) == expected, f"Input changed: {name}")
    elements = table(root / "elements.tsv", "element_id")
    clips = json.loads((root / "build/crops.json").read_bytes())
    require(set(clips) == {"dcrop", "acrop", "tcrop"}, "Source strips")
    return elements, clips

def target_words(path, clip):
    pg = str(clip["pdf"])
    doc = ET.fromstring(subprocess.check_output(["pdftotext", "-bbox-layout",
                         "-f", pg, "-l", pg, str(path), "-"]))
    words = []
    for w in doc.iterfind(".//{*}word"):
        x = (float(w.attrib["xMin"]) + float(w.attrib["xMax"])) / 2
        y = (float(w.attrib["yMin"]) + float(w.attrib["yMax"])) / 2
        if any(a <= x < c and b <= y < d for a, b, c, d in clip["parts"]):
            words.append(w.text)
    return " ".join(words)

def extract(root, key, clip, exact):
    """Use the original PDF coordinates, preserving line order and spacing."""
    path = root / "record" / clip["file"]
    found = target_words(path, clip)
    require(found == exact, f"{key}: check passage against table, read {found!r}")
    x, y, u, v = clip["bbox"]
    l, t, r, b = math.floor(x * SCALE), math.floor(y * SCALE), math.ceil(u * SCALE), math.ceil(v * SCALE)
    pg = str(clip["pdf"])
    raw = subprocess.check_output(["pdftocairo", "-png", "-singlefile", "-f", pg,
        "-l", pg, "-r", str(72 * SCALE), "-x", str(l), "-y", str(t), "-W", str(r-l),
        "-H", str(b-t), str(path), "-"])
    with Image.open(io.BytesIO(raw)) as im:
        image = im.convert("RGB")
    require(image.size == (r-l,b-t), f"Source page too small for {key}")
    # Keep the selected portion of each original line. No words are retyped.
    selection = Image.new("L", image.size, 0)
    keep = ImageDraw.Draw(selection)
    for a, c, e, f in clip["parts"]:
        keep.rectangle((math.floor(a*SCALE)-l, math.floor(c*SCALE)-t,
                        math.ceil(e*SCALE)-l-1, math.ceil(f*SCALE)-t-1), fill=255)
    return image, selection

@lru_cache(None)
def font(family, px, weight):
    require(px >= 70, "Minimum type size")
    f = ImageFont.truetype(str(BASE/"fonts"/STYLE[family]), px)
    require(len(f.get_variation_axes()) == 2, "Both font axes required")
    f.set_variation_by_axes([weight, 36] if family == "serif" else [14, weight])
    return f

def compose(elements, clips, passages):
    out = Image.new("RGB", (W, H), STYLE["paper"])
    draw = ImageDraw.Draw(out)
    require(H <= W*1.25, "Height limit")
    used, boxes = set(), []
    def check(key, box):
        x0,y0,x1,y1=box
        require(LEFT-8 <= x0 < x1 <= RIGHT+8 and 45 <= y0 < y1 < H-45, f"{key} outside margins {box}")
        for label,(a,b,c,d) in boxes:
            require(x1+7 <= a or c+7 <= x0 or y1+6 <= b or d+6 <= y0, f"{label} and {key} overlap: {box}, {(a,b,c,d)}")
        boxes.append((key,box))
    def text(key, x, y, size, weight=480, color="ink", family="sans", align="left", track=0, field="text"):
        used.add(key)
        value=elements[key][field]
        f=font(family,size,weight)
        kw=dict(font=f, anchor="ls", features=["tnum"] if family=="sans" else None)
        if track:
            widths=[f.getlength(k) for k in value]
            width=sum(widths)+track*(len(value)-1)
        else:
            width=f.getlength(value, features=kw["features"])
        if align=="right":
            x-=round(width)
        if track:
            check(key,(x,y-size*0.83,x+width,y+size*0.11))
            for g,wid in zip(value,widths):
                draw.text((round(x),y),g,fill=STYLE[color],**kw)
                x+=wid+track
        else:
            check(key,draw.textbbox((x,y),value,**kw))
            draw.text((x,y),value,fill=STYLE[color],**kw)
    def date(key, y):
        text(key,LEFT,y,89,685,"text",field="date")
    def rule(y):
        check("rule",(LEFT,y-2,RIGHT,y+2))
        draw.rectangle((LEFT,y-2,RIGHT,y+2),fill=STYLE["line"])
    def strip(key,x,y,width):
        used.add(key)
        clip=clips[key]
        raster,mask=passages[key]
        h=round(width*raster.height/raster.width)
        src=Image.new("RGB",raster.size,STYLE["paper"])
        src.paste(raster,(0,0),mask)
        result=src.resize((width,h),Image.Resampling.LANCZOS)
        check(key,(x,y,x+width,y+h))
        out.paste(result,(x,y))
        a,c,e,f=clip["bbox"]
        sx,sy=width/(e-a),h/(f-c)
        for start,base,end in clip["marks"]:
            xx,yy,zz=round(x+(start-a)*sx),round(y+(base-c)*sy),round(x+(end-a)*sx)
            require(y+3<=yy<=y+h-3 and x<=xx<zz<=x+width, f"{key} underline outside strip")
            draw.line((xx,yy,zz,yy),fill=STYLE["accent"],width=7)
    text("topic",LEFT,146,71,650,"muted",track=8)
    text("type",RIGHT,146,71,630,"muted",align="right",track=8)
    rule(212)
    text("title",LEFT,456,226,630,"ink","serif")
    draw.rectangle((LEFT,550,LEFT+22,1007),fill=STYLE["accent"])
    text("qualifier",228,628,78,690,"text",track=10)
    text("estimate",215,957,392,650,"ink","serif")
    text("people",1408,655,100,625)
    text("area",1408,788,100,625)
    text("basis",1408,911,80,500,"body")
    text("source",1408,1005,74,525,"muted")
    rule(1083)
    date("diagram",1211)
    text("diagram",692,1211,87,560)
    text("dsource",RIGHT,1211,72,520,"muted",align="right")
    strip("dcrop",LEFT,1265,RIGHT-LEFT)
    rule(1520)
    date("briefings",1642)
    text("briefings",692,1642,88,555)
    text("bsource",692,1742,73,510,"muted")
    rule(1800)
    date("start",1928)
    text("start",692,1928,88,555)
    text("ssource",RIGHT,1928,73,510,"muted",align="right")
    rule(1992)
    date("verdict",2115)
    text("verdict",692,2115,88,600)
    text("vsource",692,2216,73,510,"muted")
    rule(2272)
    date("audit",2395)
    text("audit",692,2395,87,560)
    text("asource",RIGHT,2395,73,510,"muted",align="right")
    strip("acrop",LEFT,2450,RIGHT-LEFT)
    rule(2680)
    date("hearing",2804)
    text("hearing",818,2804,91,595)
    text("account",LEFT,2923,81,490,"body")
    strip("tcrop",LEFT,2958,1795)
    text("tsource",RIGHT,3095,73,510,"muted",align="right")
    rule(3212)
    text("note1",LEFT,3325,76,640)
    text("note2",LEFT,3421,77,475,"body")
    text("note3",LEFT,3517,77,475,"body")
    text("note4",LEFT,3613,77,475,"body")
    require(used==set(elements), f"Unmapped table elements: {set(elements)-used}")
    return out

def store_extracts(folder, elements, clips):
    """Create new, unmarked page excerpts. Preserve line positions with transparent margins."""
    folder.mkdir(parents=False, exist_ok=False)
    for key,c in clips.items():
        image, selection = extract(BASE,key,c,elements[key]["text"])
        plate=Image.new("RGBA",image.size,(255,255,255,0))
        plate.paste(image,(0,0),selection)
        path=folder/(key+".png")
        with path.open("xb") as f:
            plate.save(f,"PNG",compress_level=6)
        print(path,sha(path))

def read_plate(root,key,clip,exact):
    path=root/"record"/clip["file"]
    require(target_words(path,clip)==exact, f"{key}: text outside selection")
    with Image.open(root/"record"/"crops"/(key+".png")) as plate:
        require(plate.mode=="RGBA",f"{key}: RGBA page clip needed")
        rgb, alpha=plate.convert("RGB"),plate.getchannel("A")
    a,b,c,d=clip["bbox"]
    require(rgb.size==(math.ceil(c*SCALE)-math.floor(a*SCALE),math.ceil(d*SCALE)-math.floor(b*SCALE)),f"{key}: clip bounds")
    return rgb,alpha

def build():
    elements,clips=read_data()
    passages={k:read_plate(BASE,k,c,elements[k]["text"]) for k,c in clips.items()}
    return compose(elements,clips,passages)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    mode=ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out",type=Path,help="A new PNG file")
    mode.add_argument("--extract-dir",type=Path,help="Produce new unmarked crops for comparison in a new folder")
    opts=ap.parse_args()
    if opts.extract_dir:
        store_extracts(opts.extract_dir,*read_data())
        return
    out=opts.out
    require(out.suffix==".png" and not out.exists(), "Choose a new .png path")
    image=build()
    encoded=io.BytesIO()
    image.save(encoded,"PNG",compress_level=6)
    with out.open("xb") as f:
        f.write(encoded.getvalue())
        f.flush()
        os.fsync(f.fileno())
    print(out, image.size, sha(out))

if __name__=="__main__":
    main()
