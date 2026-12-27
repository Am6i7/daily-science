import io, json, os, time, requests
from PIL import Image, ImageDraw
H = {"User-Agent": "DailyScienceThumbnailRenderer/1.0 (https://github.com/Am6i7/daily-science)"}
Q = {"sprite": "red sprite lightning", "veins": "veins wrist", "veins2": "veins hand arm", "salt": "sea salt ocean", "proto": "blue veins skin", "sun": "salt harvest sea"}
os.makedirs("cand", exist_ok=True)
meta = {}

def get(url, **kw):
    for i in range(5):
        r = requests.get(url, headers=H, timeout=60, **kw)
        if r.status_code != 429:
            return r
        time.sleep(20 * (i + 1))
    return r

def fetch(u):
    r = get(u); r.raise_for_status(); return r.content

for key, q in Q.items():
    time.sleep(5)
    for attempt in range(8):
        r = get("https://commons.wikimedia.org/w/api.php", params={
            "action": "query", "format": "json", "generator": "search", "gsrsearch": q + " filetype:bitmap",
            "gsrnamespace": 6, "gsrlimit": 30, "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 960}).json()
        if "error" not in r:
            break
        time.sleep(30)
    print(key, "hits", len(r.get("query", {}).get("pages", {})), str(r.get("error", ""))[:100])
    pages = sorted(r.get("query", {}).get("pages", {}).values(), key=lambda p: p["index"])
    tiles = []
    for p in pages:
        info = p["imageinfo"][0]
        em = info.get("extmetadata", {})
        lic = em.get("LicenseShortName", {}).get("value", "")
        if info["width"] < 1000 or not any(x in lic for x in ("CC0", "Public domain", "CC BY")):
            continue
        try:
            im = Image.open(io.BytesIO(fetch(info["thumburl"]))).convert("RGB")
        except Exception as e:
            print("skip", p["title"], e); continue
        n = len(tiles)
        meta[f"{key}{n}"] = {"title": p["title"], "url": info["thumburl"], "page": info["descriptionurl"], "license": lic,
                             "artist": em.get("Artist", {}).get("value", "")[:200], "size": [info["width"], info["height"]]}
        im.thumbnail((380, 300))
        tiles.append(im)
        time.sleep(2)
        if n == 11:
            break
    sheet = Image.new("RGB", (1600, 320 * 3), "white")
    d = ImageDraw.Draw(sheet)
    for i, im in enumerate(tiles):
        x, y = i % 4 * 400, i // 4 * 320
        sheet.paste(im, (x + 5, y + 18)); d.text((x + 6, y + 3), f"{key}{i}", fill="black")
    sheet.save(f"cand/{key}.jpg", quality=85)
    print(key, len(tiles))
print("done")
json.dump(meta, open("cand/meta.json", "w"), ensure_ascii=False, indent=1)
