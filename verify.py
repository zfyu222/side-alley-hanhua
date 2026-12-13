import csv,json
from pathlib import Path
for stem in ("side-alley_text","side-alley_images_text"):
    with open(stem+"_translated.csv", encoding="utf-8-sig",newline="") as f:
        rows=list(csv.reader(f))
    m=json.loads(Path(stem+".mapping.json").read_text(encoding="utf8"))
    ids={r["csv_row"] for r in m["regions"]} if "regions" in m else {r["ordinal"] for r in m["records"]}
    if ids!=set(range(1,len(rows)+1)) or any(len(r)!=1 or not r[0].strip() for r in rows):
        raise ValueError(stem)
    print(stem,len(rows))
