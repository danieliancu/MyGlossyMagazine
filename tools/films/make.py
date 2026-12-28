"""Films the editor for "See how it comes together" on the first page (templates/care.html).

    python tools/films/make.py                  all eleven films and the two posters, to look at first
    python tools/films/make.py text posters     only these (posters: the pictures of the two steps drawn in the page)
    python tools/films/make.py text --publish   and put them on the site, in static/care

An application of its own is started in data/working/films, with the example magazine of this folder and a simulated AI: it costs
nothing and touches neither your magazines nor your settings. film.mjs then uses the editor there like a person and takes a picture
of every frame. Needs Node 20 or newer, ffmpeg and Edge or Chrome. BROWSER_PATH, FFMPEG_PATH and NODE_EXE say where, if they are not found.
"""
import argparse
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BOX = ROOT / "data" / "working" / "films"
CARE = ROOT / "static" / "care"
# The second of each film that stands as its picture: on a phone, and before the film has loaded.
POSTERS = ("placed", "told")   # the steps drawn by static/care.js: only their pictures are taken, from the first page
STILLS = {"text": 1.9, "undo": 1.76, "move": 4.4, "swap": 3.3, "order": 3.2, "add": 7.28, "cover": 4.0, "share": 3.64, "check": 6.5, "chat": 5.0, "layouts": 4.0}


def found(what, variable, *places):
    for place in (os.environ.get(variable), *places):
        path = place and (shutil.which(place) or (place if Path(place).is_file() else None))
        if path:
            return path
    sys.exit(f"{what} was not found. Install it, or say where it is in {variable}.")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(address, server):
    for _ in range(240):
        if server.poll() is not None:
            break
        try:
            return urllib.request.urlopen(address, timeout=5).close()
        except OSError:
            time.sleep(.5)
    sys.exit(f"The application did not start. See {BOX / 'server.log'}.")


def main():
    ask = argparse.ArgumentParser(description="Films the editor for the first page.")
    ask.add_argument("films", nargs="*", metavar="film", help=", ".join([*STILLS, "posters"]))
    ask.add_argument("--publish", action="store_true", help="put the new films and pictures in static/care")
    asked = ask.parse_args()
    if unknown := set(asked.films) - {*STILLS, "posters"}:
        ask.error(f"there is no film called {', '.join(sorted(unknown))}; there are {', '.join(STILLS)} and posters")
    names = [n for n in STILLS if n in asked.films or not asked.films]
    posters = "posters" in asked.films or not asked.films

    program_files = [os.environ.get(v, "") for v in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
    browser = found("Edge or Chrome", "BROWSER_PATH", *(f"{p}/{b}" for b in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe")
                                                        for p in program_files), "google-chrome", "chromium", "microsoft-edge")
    ffmpeg, node = found("ffmpeg", "FFMPEG_PATH", "ffmpeg"), found("Node", "NODE_EXE", "node")
    version = int(subprocess.check_output([node, "--version"], text=True).strip("v \n").split(".")[0])
    if version < 20:
        sys.exit("Node 20 or newer is needed.")

    shutil.rmtree(BOX, ignore_errors=True)
    out = BOX / "films"
    out.mkdir(parents=True)
    # every setting that leads out of the box is emptied here, so that .env cannot fill it in
    env = os.environ | {"WORKING_DIR": str(BOX / "work"), "UPLOAD_ROOT": str(BOX / "uploads"), "IMPORT_ROOT": str(BOX / "input"), "OUTPUT_DIR": str(BOX / "output"),
                        "AI_PROVIDER": "simulated", "DEBUG": "1", "PYTHONUTF8": "1"} | dict.fromkeys(
        ("DATABASE_URL", "OPENAI_API_KEY", "QWEN_API_KEY", "EMAIL_HOST", "PUBLIC_SITE_URL"), "")
    manage = [sys.executable, str(ROOT / "manage.py")]
    print("Making the example magazine...", flush=True)
    subprocess.run([*manage, "migrate", "-v", "0"], env=env, cwd=ROOT, check=True)
    subprocess.run([sys.executable, str(HERE / "prepare.py"), str(BOX)], env=env, cwd=ROOT, check=True)

    port = free_port()
    with open(BOX / "server.log", "w") as log:
        server = subprocess.Popen([*manage, "runserver", "--noreload", f"127.0.0.1:{port}"], env=env, cwd=ROOT, stdout=log, stderr=log)
    try:
        wait_for(f"http://127.0.0.1:{port}/help/", server)
        # "undo" takes back what "text" has written
        wanted = (["text", *names] if "undo" in names and "text" not in names else names) + (["posters"] if posters else [])
        subprocess.run([node, *(["--experimental-websocket"] if version < 22 else []), str(HERE / "film.mjs"),
                        str(BOX), f"http://127.0.0.1:{port}", browser, str(free_port()), ",".join(wanted)], check=True)
    finally:
        server.terminate()
        server.wait()

    from PIL import Image
    for name in names:
        frames = sorted((BOX / "frames" / name).glob("*.jpg"))
        subprocess.run([ffmpeg, "-y", "-v", "error", "-framerate", "25", "-i", str(BOX / "frames" / name / "%04d.jpg"),
                        # the colours of a photo, said in the words of a film: without this some players show them yellowish
                        "-vf", "scale=1120:800:flags=lanczos:out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_range", "tv",
                        "-c:v", "libx264", "-preset", "veryslow", "-crf", "27", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(out / f"{name}.mp4")], check=True)
        with Image.open(frames[min(round(STILLS[name] * 25), len(frames) - 1)]) as still:
            still.resize((1120, 800), Image.Resampling.LANCZOS).save(out / f"{name}.webp", quality=80, method=6)
        print(f"{name}: {len(frames) / 25:.1f} s, {(out / f'{name}.mp4').stat().st_size // 1024} KB", flush=True)
        if asked.publish:
            for kind in ("mp4", "webp"):
                shutil.copyfile(out / f"{name}.{kind}", CARE / f"{name}.{kind}")
    for name in POSTERS if posters else ():
        with Image.open(BOX / "posters" / f"{name}.png") as poster:
            poster.convert("RGB").resize((1120, 800), Image.Resampling.LANCZOS).save(out / f"{name}.webp", quality=80, method=6)
        print(f"{name}: a picture", flush=True)
        if asked.publish:
            shutil.copyfile(out / f"{name}.webp", CARE / f"{name}.webp")
    for rest in BOX.iterdir():                               # hundreds of megabytes; only the films are of use
        if rest != out:
            shutil.rmtree(rest, ignore_errors=True) if rest.is_dir() else rest.unlink(missing_ok=True)
    print(f"On the site now, in {CARE}. Start the application again to see them." if asked.publish else f"To look at: {out}\nAdd --publish to put them on the site.")


if __name__ == "__main__":
    main()
