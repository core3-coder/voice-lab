#!/usr/bin/env python3
"""voice_lab.py — local casting booth for gen_voices.py.

Browse characters, tweak voice/direction/accent, cut single-line preview takes,
save the casting to voices.json, and regenerate a character's full dialogue —
all from a browser. Stdlib-only server; imports gen_voices.py for parsing,
prompt building, synthesis, and mastering, so what you hear in the lab is
exactly what ships.

Run:
    source .venv/bin/activate        # google-genai needed for takes/regens
    export GOOGLE_CLOUD_PROJECT=your-gcp-project-id
    python voice_lab.py              # -> http://localhost:8765

Preview takes land in lab/ (never in your game folders). "Regen dialog" shells
out to gen_voices.py --only <character> --force, writing to the output dir.
"""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import gen_voices as gv

HERE = Path(__file__).resolve().parent
LAB = HERE / "lab"
HTML = HERE / "voice_lab.html"
VOICES = HERE / "voices.json"
PORT = 8765

_take_counter = [int(time.time()) % 100000]
_client = [None]
_locked_model = [None]
_job = {"running": False, "lines": [], "code": None}
_lock = threading.Lock()


def get_client():
    if _client[0] is None:
        _client[0] = gv.make_client()
    return _client[0]


def load_lines():
    try:
        return gv.load_lines(Path(os.environ.get("VOICELAB_ASSETS_DIR", str(gv.DEF_ASSETS))), None)
    except SystemExit as e:
        raise RuntimeError(str(e))


def read_manifest():
    return json.loads(VOICES.read_text(encoding="utf-8"))


def state():
    man = read_manifest()
    out_dir = Path(os.environ.get("VOICELAB_OUT_DIR", str(gv.DEF_OUT)))
    lines = []
    for ln in load_lines():
        lines.append({
            "line_id": ln.line_id,
            "asset": ln.asset,
            "index": ln.index,
            "speaker_key": ln.speaker_key,
            "speaker": ln.speaker_raw,
            "text": ln.text,
            "hint": ln.hint,
            "thought": ln.thought,
            "has_wav": (out_dir / (ln.line_id + ".wav")).exists(),
        })
    return {
        "voices": man,
        "lines": lines,
        "voices_path": str(VOICES),
        "out_dir": str(out_dir),
    }


def make_take(body):
    line_id = body.get("line_id")
    lang = body.get("lang", "en")
    target = next((l for l in load_lines() if l.line_id == line_id), None)
    if target is None:
        return {"error": "line not found: %s" % line_id}, 404

    man = read_manifest()
    chars = man.setdefault("characters", {})
    entry = dict(chars.get(target.speaker_key) or man.get("default", {}))
    if body.get("voice"):
        entry["voice"] = body["voice"]
    if body.get("direction") is not None:
        entry["direction"] = body["direction"]
    if "accent" in body:
        entry["accent"] = body["accent"] or "neutral"
    chars[target.speaker_key] = entry
    # Lab takes audition the character voice; per-line overrides are bypassed.
    man.get("line_overrides", {}).pop(line_id, None)

    translations = {}
    if lang != "en" and gv.DEF_TRANSLATIONS.exists():
        translations = json.loads(gv.DEF_TRANSLATIONS.read_text(encoding="utf-8"))
    txt = gv.spoken_text(target, lang, translations)
    if txt is None:
        return {"error": "no '%s' translation for %s" % (lang, line_id)}, 400

    voice, direction, accent = gv.cast(man, target, lang=lang)
    prompt = gv.build_prompt(direction, accent, txt, lang)
    mstate = {
        "models": [m for m in dict.fromkeys(
            [man.get("model")] + list(man.get("fallback_models", []))) if m],
        "locked": _locked_model[0],
    }
    pcm, rate = gv.synth_any(get_client(), mstate, voice, prompt)
    _locked_model[0] = mstate["locked"]

    _take_counter[0] += 1
    LAB.mkdir(exist_ok=True)
    raw = LAB / ("t%05d_%s.raw.wav" % (_take_counter[0], line_id))
    gv.write_wav(raw, pcm, rate)
    out = LAB / ("t%05d_%s.wav" % (_take_counter[0], line_id))
    gv.post_process(raw, out, gv.CLEAN_AF)
    raw.unlink(missing_ok=True)
    return {
        "url": "/audio/lab/" + out.name,
        "file": out.name,
        "prompt": prompt,
        "voice": voice,
        "direction": direction,
        "accent": accent,
    }, 200


def save_voices(body):
    if not isinstance(body, dict) or "characters" not in body:
        return {"error": "expected the full voices.json object"}, 400
    text = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
    if VOICES.exists():
        (HERE / "voices.json.bak").write_text(VOICES.read_text(encoding="utf-8"), encoding="utf-8")
    VOICES.write_text(text, encoding="utf-8")
    return {"ok": True}, 200


def start_regen(body):
    key = body.get("speaker_key")
    lang = body.get("lang", "en")
    if not key:
        return {"error": "speaker_key required"}, 400
    with _lock:
        if _job["running"]:
            return {"error": "a regen is already running"}, 409
        _job["running"] = True
        _job["lines"] = ["$ gen_voices.py --only %s --force%s" % (key, "" if lang == "en" else " --lang " + lang)]
        _job["code"] = None

    def run():
        cmd = [sys.executable, str(HERE / "gen_voices.py"), "--only", key, "--force"]
        if lang != "en":
            cmd += ["--lang", lang]
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        p = subprocess.Popen(cmd, cwd=str(HERE), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)
        for line in p.stdout:
            with _lock:
                _job["lines"].append(line.rstrip())
        p.wait()
        with _lock:
            _job["code"] = p.returncode
            _job["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return {"ok": True}, 200


def json_response(h, obj, code=200):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    h.send_response(code)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Content-Length", str(len(data)))
    h.end_headers()
    h.wfile.write(data)


def file_response(h, path: Path, ctype):
    if not path.exists() or not path.is_file():
        h.send_error(404)
        return
    data = path.read_bytes()
    h.send_response(200)
    h.send_header("Content-Type", ctype)
    h.send_header("Content-Length", str(len(data)))
    h.end_headers()
    h.wfile.write(data)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/":
                file_response(self, HTML, "text/html; charset=utf-8")
            elif path == "/api/state":
                json_response(self, state())
            elif path == "/api/regen/status":
                with _lock:
                    json_response(self, {"running": _job["running"], "lines": list(_job["lines"]), "code": _job["code"]})
            elif path.startswith("/audio/lab/"):
                file_response(self, LAB / Path(path).name, "audio/wav")
            elif path.startswith("/audio/voice/"):
                out_dir = Path(os.environ.get("VOICELAB_OUT_DIR", str(gv.DEF_OUT)))
                file_response(self, out_dir / Path(path).name, "audio/wav")
            else:
                self.send_error(404)
        except Exception as e:  # noqa: BLE001
            json_response(self, {"error": str(e)}, 500)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception:  # noqa: BLE001
            json_response(self, {"error": "bad json"}, 400)
            return
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/api/take":
                obj, code = make_take(body)
            elif path == "/api/save":
                obj, code = save_voices(body)
            elif path == "/api/regen":
                obj, code = start_regen(body)
            else:
                self.send_error(404)
                return
        except Exception as e:  # noqa: BLE001
            obj, code = {"error": str(e)}, 500
        json_response(self, obj, code)


def main():
    if not VOICES.exists():
        sys.exit("voices.json not found -- copy voices.example.json to voices.json first.")
    LAB.mkdir(exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print("Voice Lab -> http://localhost:%d" % PORT)
    print("manifest: %s" % VOICES)
    assets = Path(os.environ.get("VOICELAB_ASSETS_DIR", str(gv.DEF_ASSETS)))
    try:
        n = len(gv.load_lines(assets, None))
        print("dialogue: %s (%d lines)" % (assets, n))
    except SystemExit as e:
        print("WARNING: %s" % e)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
