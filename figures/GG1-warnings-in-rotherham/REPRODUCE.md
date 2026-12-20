# Reproduce the timeline

Read [LIMITS.md](LIMITS.md) for the meaning of the numbers and dates. The build is offline. It needs Python, Pillow with FreeType support for variable WOFF2 fonts and RAQM, and Poppler’s `pdftotext` and `pdftocairo`. The reference environment uses Python 3.14.4, Pillow 12.1.1, FreeType 2.14.2, RAQM 0.10.4 and Poppler 26.01.0. Font files for Newsreader and Inter and their licences are in [fonts](fonts/).

From the directory containing this file, choose an unused output name and run

```sh
set -eu
sha256sum --check MANIFEST.sha256
python3 -IB build/check.py
python3 -IB build/draw.py --out rebuilt.png
cmp figure.png rebuilt.png
```

The script refuses an existing output. After an interruption, choose another new filename. All inputs are local and unchanged by the render. Different PNG encoders can produce different bytes even for the same pixels. The check compares decoded pixels before comparing PNG bytes.

## How to check a label

1. Find it in [elements.tsv](elements.tsv). Follow every space-separated claim identifier to [claims.tsv](claims.tsv) and its source identifier to [sources.tsv](sources.tsv). The latter gives the official URL, retrieved time, response size, file and SHA-256.
2. The printed page is the page label in the document. The PDF page counts from one, including the cover. The hearing transcript has four printed pages to a PDF page. Its printed page 16 is at the lower right of PDF page 4. Cited extraction lines count blank lines and start from one on each PDF page. The HTML references count raw source lines delimited by LF.
3. For the three marked passages, inspect the original pages and compare the unmarked clips in [record/crops](record/crops/). The passage coordinates in [build/crops.json](build/crops.json) are PDF points measured from the upper left. Each vector of four numbers records left, top, right and bottom. Each underline records left, vertical position and right. All excerpts retain the original line positions. A mask stops the audit excerpt at its full stop and the hearing excerpt at its sentence boundaries.

```sh
pdftotext -layout -f 77 -l 77 record/jay_council.pdf -
pdftotext -layout -f 6 -l 6 record/casey.pdf -
pdftotext -raw -f 4 -l 4 record/friday_pm.pdf -
python3 -IB build/draw.py --extract-dir new_clips
pdffonts -f 77 -l 77 -subst record/jay_council.pdf
```

The reference clips are page renders at 720 dpi, before underlining or scaling. Poppler may choose a different substitute for fonts missing from the Jay PDF. This was observed with Noto Sans and Nimbus Sans. The ordinary build checks the original word boxes, the precise text, the clip dimensions and file hashes, and uses the supplied clips so the same pixels are available across systems. The extraction option writes fresh clips to a new folder for comparison.

## What the check covers

The check reads each cited line from its original, tests a deliberately wrong passage at every locator, checks the dates and source links, exercises an interrupted read and a missing text layer, and rejects omissions and layout overflow. It compares a newly rendered image with the saved full-size PNG, checks the 390, 430 and 1,200 pixel versions and tests a truncated file. The original reports and official page captures are in [record](record/). The source table preserves the retrieval URLs for checking later revisions independently.
