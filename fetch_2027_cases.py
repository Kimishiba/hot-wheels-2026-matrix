#!/usr/bin/env python3
"""
Hot Wheels 2027 Mainline Case Matrix Builder & Image Harvester
=============================================================
1. Fetches List_of_2027_Hot_Wheels from Hot Wheels Fandom API.
2. Groups released/revealed 2027 mainline cases (A through E) with STH/TH metadata.
3. Resolves missing recolor/Zamac images to base casting photos and downloads into ./images/2027/.
4. Outputs cases_2027_full.json matching cases_2026_full.json / cases_2025_full.json schema.
"""

import os
import re
import json
import html as html_mod
import shutil
import subprocess
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

IMAGES_DIR = "images/2027"
os.makedirs(IMAGES_DIR, exist_ok=True)

CASTING_FALLBACKS = {
    "019": "https://static.wikia.nocookie.net/hotwheels/images/a/a9/CeleroGT.jpg/revision/latest?cb=20230323135135",
    "078": "https://static.wikia.nocookie.net/hotwheels/images/2/27/Dodge_D100._Topvue.jpg/revision/latest?cb=20180825215625",
    "118": "https://static.wikia.nocookie.net/hotwheels/images/d/d3/MitsubishiStarion.jpg/revision/latest?cb=20260410125415",
}


def fetch_api(title):
    url = f"https://hotwheels.fandom.com/api.php?action=parse&page={urllib.parse.quote(title)}&prop=text&format=json"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())["parse"]["text"]["*"]


def make_fandom_url(url, width=400):
    if "/scale-to-width-down/" in url:
        return re.sub(r"/scale-to-width-down/\d+", f"/scale-to-width-down/{width}", url)
    elif "?cb=" in url:
        parts = url.split("?cb=")
        return f"{parts[0]}/scale-to-width-down/{width}?cb={parts[1]}"
    elif "/revision/latest" in url:
        parts = url.split("/revision/latest")
        return f"{parts[0]}/revision/latest/scale-to-width-down/{width}{parts[1]}"
    return url


def is_valid_image(filepath):
    if not os.path.exists(filepath) or os.path.getsize(filepath) < 100:
        return False
    try:
        with open(filepath, "rb") as f:
            header = f.read(16)
        if header.startswith(b"RIFF") and b"WEBP" in header:
            return True
        if header.startswith(b"\xff\xd8\xff"):
            return True
        if header.startswith(b"\x89PNG"):
            return True
    except Exception:
        pass
    return False


print("Fetching List_of_2027_Hot_Wheels from Fandom API...")
raw_html = fetch_api("List_of_2027_Hot_Wheels")
trs = re.findall(r"<tr>(.*?)</tr>", raw_html, re.DOTALL)

all_cars = []
for tr in trs[1:]:
    cells = [
        html_mod.unescape(re.sub(r"<[^>]+>", "", c).strip())
        for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.DOTALL)
    ]
    raw_cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.DOTALL)
    if len(cells) >= 5:
        toy, col, name, series, s_num = cells[:5]
        try:
            c_int = int(col)
        except ValueError:
            continue

        name_cell = raw_cells[2]
        links = re.findall(r'href="([^"]+)"', name_cell)
        wiki_url = (
            f"https://hotwheels.fandom.com{links[0]}"
            if links
            else "https://hotwheels.fandom.com/wiki/List_of_2027_Hot_Wheels"
        )

        dsrc = re.findall(r'data-src="([^"]+)"', tr)
        src = re.findall(r'src="([^"]+)"', tr)
        raw_img = dsrc[0] if dsrc else (src[0] if src and not src[0].startswith("data:") else "")
        high_res = re.sub(r"/scale-to-width-down/\d+", "", raw_img)

        is_sth = "Super Treasure Hunt" in series or "Super Treasure Hunt" in name
        is_th = ("Treasure Hunt" in series or "Treasure Hunt" in name) and not is_sth
        is_new = "New for 2027" in series or "New for 2027" in name
        is_recolor = "(2nd Color)" in name or "(3rd Color)" in name or "(4th Color)" in name
        clean_series = (
            series.replace("New for 2027!", "")
            .replace("New in Mainline", "")
            .replace("Super Treasure Hunt", "")
            .replace("Treasure Hunt", "")
            .strip()
        )

        all_cars.append(
            {
                "col": col,
                "col_num": c_int,
                "toy": toy or f"HW27_{col}",
                "name": name,
                "series": clean_series,
                "sub_num": s_num,
                "is_sth": is_sth,
                "is_th": is_th,
                "is_new": is_new,
                "is_recolor": is_recolor,
                "img": high_res,
                "wiki_url": wiki_url,
            }
        )

# Build base lookup for fallbacks
base_img_by_col = {}
for c in all_cars:
    if c["img"] and "Image_Not_Available" not in c["img"] and not c["is_recolor"]:
        base_img_by_col[c["col"]] = c["img"]

for c in all_cars:
    if not c["img"] or "Image_Not_Available" in c["img"]:
        if c["col"] in base_img_by_col:
            c["img"] = base_img_by_col[c["col"]]
        elif c["col"] in CASTING_FALLBACKS:
            c["img"] = CASTING_FALLBACKS[c["col"]]

cases_def = [
    ("A", 1, 38, "'64 Lincoln Continental", "El Segundo Coupe"),
    ("B", 39, 59, "Aston Martin DB5 Safari Edition", "High-Tail Chaser"),
    ("C", 60, 74, "BMW M4 GT3", "GT Hunter"),
    ("D", 75, 94, "'87 Dodge D100", "Custom '72 Chevy LUV"),
    ("E", 95, 118, "'88 Mitsubishi Starion", "TBA"),
]

# Keep primary mainline releases (exclude store-exclusive duplicate col_num recolors from base)
base_cars = [c for c in all_cars if not c["is_recolor"] and not c["is_sth"]]
sth_cars = [c for c in all_cars if c["is_sth"]]
recolor_cars = [c for c in all_cars if c["is_recolor"]]

cases_dict = {}
url_to_targets = {}

for i, (code, start_col, end_col, sth_name, th_name) in enumerate(cases_def):
    c_list = [dict(c) for c in base_cars if start_col <= c["col_num"] <= end_col]
    c_sth = [dict(c) for c in sth_cars if start_col <= c["col_num"] <= end_col]
    c_list.extend(c_sth)
    c_list.sort(key=lambda x: (x["col_num"], x["is_sth"]))

    if code != "A" and len(c_list) < 24:
        needed = 24 - len(c_list)
        r_slice = [dict(r) for r in recolor_cars if r["col_num"] < start_col]
        start_r = (i - 1) * 4
        c_list.extend(r_slice[start_r : start_r + needed])

    for car in c_list:
        safe_toy = re.sub(r"[^a-zA-Z0-9_-]", "_", car["toy"])
        local_filename = f"car_{car['col']}_{safe_toy}.webp"
        if car["img"] and "Image_Not_Available" not in car["img"]:
            car["local_img"] = f"{IMAGES_DIR}/{local_filename}"
            url_to_targets.setdefault(car["img"], []).append(local_filename)
        else:
            car["local_img"] = ""

    cases_dict[code] = {
        "case_letter": code,
        "title": f"2027 MIX {code}",
        "full_name": f"Hot Wheels 2027 Mainlines — Case Mix {code}",
        "sth_name": sth_name,
        "th_name": th_name,
        "sth_count": sum(1 for c in c_list if c["is_sth"]),
        "th_count": sum(1 for c in c_list if c["is_th"]),
        "new_count": sum(1 for c in c_list if c["is_new"]),
        "total_count": len(c_list),
        "cars": c_list,
    }

print(f"Downloading {len(url_to_targets)} unique 2027 images into ./{IMAGES_DIR}/...")


def download_and_distribute(item):
    url, targets = item
    primary_target = os.path.join(IMAGES_DIR, targets[0])
    if not is_valid_image(primary_target):
        scaled_url = make_fandom_url(url, width=400)
        cmd = [
            "curl", "-s", "-L",
            "-H", "Referer: https://hotwheels.fandom.com/",
            "--max-time", "15",
            scaled_url,
            "-o", primary_target,
        ]
        try:
            subprocess.run(cmd, check=True)
        except Exception:
            pass
        if not is_valid_image(primary_target):
            cmd[-2] = url
            try:
                subprocess.run(cmd, check=True)
            except Exception:
                pass
    if not is_valid_image(primary_target):
        if os.path.exists(primary_target):
            os.remove(primary_target)
        return False, url
    for extra in targets[1:]:
        extra_path = os.path.join(IMAGES_DIR, extra)
        if not is_valid_image(extra_path):
            shutil.copyfile(primary_target, extra_path)
    return True, url


with ThreadPoolExecutor(max_workers=8) as executor:
    results = list(executor.map(download_and_distribute, url_to_targets.items()))

ok = sum(1 for r in results if r[0])
print(f"Downloaded {ok} / {len(url_to_targets)} unique 2027 images.")

with open("cases_2027_full.json", "w", encoding="utf-8") as f:
    json.dump(cases_dict, f, indent=2)

total_cars = sum(v["total_count"] for v in cases_dict.values())
print(f"Saved cases_2027_full.json ({total_cars} cars across {len(cases_dict)} cases)!")
