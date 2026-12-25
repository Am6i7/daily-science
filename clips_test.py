"""يجرّب اختيار اللقطات من main.py على موضوع الأخطبوط دون صنع فيديو، ويحفظ صورة لما اختير."""
import ast, io, json, os, pathlib, random, re, subprocess, time
import requests
from PIL import Image, ImageDraw
from google import genai

g = {"requests": requests, "json": json, "random": random, "re": re, "os": os, "pathlib": pathlib, "time": time,
     "d": {"subject_en": "octopus"}, "client": genai.Client(api_key=os.environ["GEMINIAPIKEY"]),
     "m": "gemini-3.5-flash-lite"}
src = open("main.py", encoding="utf-8").read()
for n in ast.parse(src).body:
    name = getattr(n, "name", "") or getattr(getattr(n, "targets", [None])[0], "id", "")
    if name in ("retry", "used_clips", "verified", "searches", "find_videos", "watch_clips", "pixabay"):
        exec(ast.get_source_segment(src, n), g)

# أوصاف عامة مقصودة: هي التي جلبت السلحفاة والأسماك
scenes = [("للأخطبوط ثلاثة قلوب تضخ الدم في جسمه", "underwater sea creature"),
          ("دمه أزرق لأنه يعتمد على النحاس لا الحديد", "blue blood cells"),
          ("معظم خلاياه العصبية موجودة في أذرعه لا في رأسه", "brain neurons network"),
          ("يغيّر لونه وملمسه ليختفي بين الصخور", "coral reef animals"),
          ("يستطيع المرور من فتحة ضيقة لأنه بلا عظام", "deep ocean fish")]
os.makedirs("clips", exist_ok=True)
rows = []
for i, (say, q) in enumerate(scenes):
    picked = g["pixabay"](q, [f"/tmp/c{i}_{j}.mp4" for j in range(4)], say=say)
    cells = []
    for h in picked:
        v = h["videos"]
        pic = requests.get(v["tiny"]["thumbnail"], timeout=60)
        cells.append(Image.open(io.BytesIO(pic.content)).convert("RGB").resize((320, 180)))
        print("  scene", i + 1, h["id"], h.get("tags", ""))
    rows.append(cells)
sheet = Image.new("RGB", (1300, 190 * len(rows)), "white")
for r, cells in enumerate(rows):
    ImageDraw.Draw(sheet).text((4, 190 * r + 80), str(r + 1), fill="black")
    for c, im in enumerate(cells):
        sheet.paste(im, (20 + c * 320, 190 * r + 5))
sheet.save("clips/sheet.jpg", quality=85)
