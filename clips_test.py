"""يصنع Short تجريبيًا بدوال main.py ولقطات حقيقية (بصوت صامت)، ثم يحفظ صورًا مما سيراه المشاهد."""
import ast, os, pathlib, subprocess
from PIL import Image

g = {"__name__": "clips_test"}
keep = {"W", "LONG", "LONG_STYLE", "SHORT_STYLE", "FPS", "client", "used_clips", "verified",
        "searches", "uses", "checks_failed"}
for n in ast.parse(open("main.py", encoding="utf-8").read()).body:
    names = {getattr(t, "id", "") for t in getattr(n, "targets", [])}
    if isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef)) or names & keep:
        exec(compile(ast.Module([n], []), "main.py", "exec"), g)
g["m"], g["d"] = "gemini-3.5-flash-lite", {"subject_en": "octopus"}
g["W"].mkdir(exist_ok=True)

# أوصاف عامة مقصودة: هي التي جلبت السلحفاة والأسماك
scenes = [{"narration": say, "visual_query_en": q} for say, q in [
    ("للأخطبوط ثلاثة قلوب تضخ الدم في جسمه", "underwater sea creature"),
    ("دمه أزرق لأنه يعتمد على النحاس لا الحديد", "blue blood cells"),
    ("معظم خلاياه العصبية موجودة في أذرعه لا في رأسه", "brain neurons network"),
    ("يغيّر لونه وملمسه ليختفي بين الصخور", "coral reef animals"),
    ("يستطيع المرور من فتحة ضيقة لأنه بلا عظام", "deep ocean fish")]]


def silent(scenes, D):
    out = []
    for i, sc in enumerate(scenes):
        f = D / f"raw{i}.wav"
        g["sh"](["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "5", str(f)])
        words = sc["narration"].split()
        out.append((f, [(k * 0.6, k * 0.6 + 0.5, w) for k, w in enumerate(words)]))
    return out


g["narrate"] = silent
final, _, total = g["build_video"](scenes, "short", 1080, 1920, g["SHORT_STYLE"], 3, cut=2.8)
os.makedirs("clips", exist_ok=True)
cells = []
for k in range(int(total // 2.5)):
    f = f"/tmp/f{k}.jpg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(1.2 + k * 2.5), "-i", final,
                    "-frames:v", "1", "-vf", "scale=216:384", f], check=True)
    cells.append(Image.open(f))
sheet = Image.new("RGB", (5 * 222, ((len(cells) + 4) // 5) * 390), "white")
for k, im in enumerate(cells):
    sheet.paste(im, ((k % 5) * 222, (k // 5) * 390))
sheet.save("clips/sheet.jpg", quality=85)
# نتأكد أن بديل الصورة يعمل
print("photo fallback:", g["photo_segment"]("octopus", True), "| video seconds:", round(total, 1))
