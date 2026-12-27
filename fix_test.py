import os, re, json, subprocess, wave, pathlib, glob, shutil
def load(path):
    src = pathlib.Path(path).read_text(encoding="utf-8")
    g = {"os": os, "re": re, "json": json, "subprocess": subprocess, "wave": wave, "pathlib": pathlib, "shutil": shutil}
    def grab(a, b): exec(src[src.index(a):src.index(b)], g)
    grab("def sh(a):", "def retry("); exec(src[src.index("def dur(p):"):].split("\n\n\n")[0], g)
    if "def tighten(" in src: grab("# أطول سكتة نُبقيها", "gemini_voice = os.environ")
    grab("def ts(s):", "def chapters(")
    g.update(FPS=30)
    return g
def pix(q, clips, vertical=False, say=""):
    for c in clips:
        subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","mandelbrot=s=1280x720:r=25","-t","3","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p",str(c)],check=True)
for n, f in enumerate(sorted(glob.glob("audio/*_long.mp3"))):
    for tag, path in (("old", "main_old.py"), ("new", "main_new.py")):
        g = load(path)
        g["W"] = pathlib.Path(f"/tmp/{tag}{n}"); g["W"].mkdir(); g["pixabay"] = pix
        def narrate(scenes, D):
            full = D / "all.wav"
            g["sh"](["ffmpeg","-y","-i",f,"-ar","44100","-ac","1",str(full)])
            L = g["dur"](full) / len(scenes); out = []
            for i in range(len(scenes)):
                w = D / f"v{i}.wav"
                g["sh"](["ffmpeg","-y","-i",str(full),"-ss",f"{i*L:.3f}","-to",f"{(i+1)*L:.3f}",str(w)])
                out.append((w, [(k*0.5, k*0.5+0.4, "كلمة") for k in range(int(L*2))]))
            return out
        g["narrate"] = narrate
        scenes = [{"narration": "x", "visual_query_en": "x", "outro": i == 10} for i in range(11)]
        os.chdir(os.environ.get("GITHUB_WORKSPACE", "."))
        final, _, total = g["build_video"](scenes, "long", 1280, 720, (64,5,80), 5, 4.0)
        miss = lambda p: subprocess.run(["ffprobe","-v","error","-select_streams","a:0","-show_entries","stream=duration,nb_frames","-of","csv=p=0",str(p)],capture_output=True,text=True).stdout.strip()
        d, k = map(float, miss(final).split(","))
        print(f"{f} {tag}: video {total:.1f}s, audio missing {d - k*1024/44100:.2f}s, voice.wav {g['dur'](g['W']/'long'/'voice.wav'):.1f}s", flush=True)
