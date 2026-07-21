#!/usr/bin/env python3
"""gen_voices.py — batch AI character voiceover for Unity dialogue assets.

Parses Unity DialogueSequence-style .asset files (YAML), synthesizes one WAV
per line via Gemini TTS on Vertex AI, post-processes with ffmpeg (silence trim
+ loudness normalization), and writes deterministic filenames so your game can
load clips by naming convention at runtime.

Filenames: <asset>_<NN>_<speakerKey>.wav   e.g. Dock_Morning_00_brama.wav
speakerKey = speakerId after the last ':' (char:brama -> brama), slugged.
'(thinking)' / '(aside)' in speakerName become delivery hints automatically.

Casting + dialects live in voices.json (copy voices.example.json to start).
Optional per-language spoken text lives in translations.json (--lang ja).
Prompt sidecars are written to prompt-logs/ for full provenance per take.

Setup (once):
    python3 -m venv .venv && source .venv/bin/activate
    pip install google-genai
    # ffmpeg on PATH for mastering:  brew install ffmpeg  /  apt install ffmpeg

Auth (Application Default Credentials; Vertex AI must be enabled):
    gcloud auth application-default login
    export GOOGLE_CLOUD_PROJECT=your-gcp-project-id

Paths (env or flags):
    VOICELAB_ASSETS_DIR   dialogue .asset folder      (default ./Dialogue)
    VOICELAB_OUT_DIR      output wav folder           (default ./Voice)

Usage:
    python gen_voices.py --dry-run                    # verify extraction + casting, no API calls
    python gen_voices.py                              # generate all missing lines
    python gen_voices.py --audition Dock_Morning_00_brama   # one line, every accent variant, into ab/
    python gen_voices.py --ab Dock_Storm_02_brama   # one take, clean vs bitcrushed masters
    python gen_voices.py --only wick --force          # re-take one character in one run
    python gen_voices.py --lang ja --force            # re-master the set in another language
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
def _resolve_assets_dir() -> Path:
    env = os.environ.get("VOICELAB_ASSETS_DIR")
    if env:
        return Path(env)
    local = Path("Dialogue")
    if local.is_dir():
        return local
    return Path(__file__).resolve().parent / "samples"


DEF_ASSETS = _resolve_assets_dir()
DEF_OUT = Path(os.environ.get("VOICELAB_OUT_DIR", "Voice"))
DEF_TRANSLATIONS = HERE / "translations.json"
LOG_DIR = HERE / "prompt-logs"
AB_DIR = HERE / "ab"
TMP_DIR = HERE / "tmp"

LANG_NAMES = {"en": "English", "ja": "Japanese"}
HINT_MAP = {
    "thinking": "spoken as a quiet inner thought, half to themselves",
    "thought": "spoken as a quiet inner thought, half to themselves",
    "aside": "spoken as a quiet aside, half to themselves",
}

KEY_RE = re.compile(r"^\s*-?\s*(speakerId|speakerName|speaker|portrait|text):\s*(.*)$")
CONT_RE = re.compile(r"^\s{5,}\S")  # wrapped plain-scalar continuation lines

TRIM_AF = (
    "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,"
    "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.15,areverse"
)
CLEAN_AF = TRIM_AF + ",loudnorm=I=-16:TP=-1.5:LRA=11"
CRUSH_AF = (
    TRIM_AF
    + ",highpass=f=120,lowpass=f=4000,aresample=11025,"
    "acrusher=bits=8:mode=log:aa=1,aresample=24000,"
    "loudnorm=I=-16:TP=-1.5:LRA=11"
)

NOT_FOUND = ("NOT_FOUND", "not found", "404", "does not exist", "is not supported")
TRANSIENT = ("429", "RESOURCE_EXHAUSTED", "500", "503", "UNAVAILABLE", "DEADLINE",
             "timed out", "empty response", "no audio in response")


@dataclass
class Line:
    asset: str
    index: int
    speaker_raw: str
    speaker_key: str
    hint: str
    text: str
    thought: bool

    @property
    def line_id(self) -> str:
        return f"{self.asset}_{self.index:02d}_{self.speaker_key}"


def unquote(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        q, s = s[0], s[1:-1]
        s = s.replace('\\"', '"').replace("\\\\", "\\") if q == '"' else s.replace("''", "'")
    return s


def slug(s: str) -> str:
    s = re.sub(r"\([^)]*\)", "", s).strip().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "unknown"


def paren_hint(s: str) -> str:
    m = re.search(r"\(([^)]*)\)", s or "")
    return m.group(1).strip().lower() if m else ""


def parse_asset(path: Path):
    out = []
    state = {"sid": None, "sname": None, "text": None, "idx": 0}

    def commit():
        if (state["sid"] or state["sname"]) and state["text"] is not None:
            text = " ".join(p for p in (t.strip() for t in state["text"]) if p)
            raw = state["sname"] or state["sid"] or ""
            hint = paren_hint(state["sname"] or "")
            if state["sid"]:
                key = slug(state["sid"].split(":")[-1])
            else:
                key = slug(raw)
                hint = hint or paren_hint(raw)
            thought = text.startswith("(") and text.endswith(")")
            if thought:
                text = text[1:-1].strip()
            if text:
                out.append(Line(path.stem, state["idx"], raw, key, hint, text, thought))
                state["idx"] += 1
        state["sid"], state["sname"], state["text"] = None, None, None

    for row in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = KEY_RE.match(row)
        if m:
            k, v = m.group(1), m.group(2)
            if k == "speakerId":
                commit()
                state["sid"] = unquote(v)
            elif k == "speaker":
                commit()
                state["sname"] = unquote(v)
            elif k == "speakerName":
                state["sname"] = unquote(v)
            elif k == "text":
                state["text"] = [unquote(v)]
            continue
        if state["text"] is not None and CONT_RE.match(row):
            state["text"].append(row.strip())
    commit()
    return out


def load_lines(assets_dir: Path, only):
    assets = sorted(assets_dir.glob("*.asset"))
    if not assets:
        sys.exit(f"no .asset files in {assets_dir} (set VOICELAB_ASSETS_DIR or --assets-dir)")
    lines = [ln for a in assets for ln in parse_asset(a)]
    if only:
        s = only.lower()
        lines = [ln for ln in lines if s in ln.line_id.lower() or s == ln.speaker_key or s in ln.asset.lower()]
    return lines


def accent_table(man: dict, lang: str) -> dict:
    return man.get("accents", {}) if lang == "en" else man.get(f"accents_{lang}", {})


def spoken_text(line: Line, lang: str, translations: dict):
    if lang == "en":
        return line.text
    return translations.get(lang, {}).get(line.line_id)


def cast(man: dict, line: Line, accent_key=None, lang: str = "en"):
    char = man.get("characters", {}).get(line.speaker_key) or man.get("default", {})
    voice = char.get("voice", "Iapetus")
    override = man.get("line_overrides", {}).get(line.line_id)
    if override:
        direction = override
    else:
        direction = char.get("direction", "a clear, natural voice")
        extras = []
        if line.thought:
            extras.append("spoken as a quiet inner thought, half to themselves")
        if line.hint:
            extras.append(HINT_MAP.get(line.hint, line.hint))
        if extras:
            direction += "; " + "; ".join(dict.fromkeys(extras))
    key = accent_key if accent_key is not None else char.get("accent")
    accent = accent_table(man, lang).get(key, "") if key else ""
    return voice, direction, accent


def build_prompt(direction: str, accent: str, text: str, lang: str = "en") -> str:
    if lang == "en":
        if accent:
            return (
                f"Say this line as {direction}. Speak in {accent}, and hold that exact accent "
                f"steadily through every word from first to last -- one accent only, never any other. "
                f"The line: {text}"
            )
        return f"Say this line as {direction}: {text}"
    lang_name = LANG_NAMES.get(lang, lang)
    if accent:
        return (
            f"Say this line in {lang_name} as {direction}, {accent}, holding that dialect "
            f"consistently through the whole line: {text}"
        )
    return f"Say this line in {lang_name} as {direction}: {text}"


def make_client():
    try:
        from google import genai
    except ImportError:
        sys.exit("google-genai is not installed -- run: pip install google-genai (inside your venv)")

    project = os.environ.get("GOOGLE_CLOUD_PROJECT")
    if not project:
        sys.exit("Set GOOGLE_CLOUD_PROJECT to a Google Cloud project id with Vertex AI enabled.")
    location = os.environ.get("GOOGLE_CLOUD_LOCATION", "global")
    return genai.Client(vertexai=True, project=project, location=location)


def synth(client, model: str, voice: str, prompt: str):
    from google.genai import types

    cfg = types.GenerateContentConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
            )
        ),
    )
    resp = client.models.generate_content(model=model, contents=prompt, config=cfg)
    if not resp.candidates or not resp.candidates[0].content or not resp.candidates[0].content.parts:
        raise RuntimeError(f"empty response ({getattr(resp, 'prompt_feedback', None)})")
    blob = resp.candidates[0].content.parts[0].inline_data
    if blob is None or not blob.data:
        raise RuntimeError("no audio in response")
    m = re.search(r"rate=(\d+)", blob.mime_type or "")
    return blob.data, (int(m.group(1)) if m else 24000)


def synth_any(client, mstate: dict, voice: str, prompt: str):
    models = [mstate["locked"]] if mstate["locked"] else mstate["models"]
    last = None
    for model in models:
        for attempt in range(3):
            try:
                pcm, rate = synth(client, model, voice, prompt)
                if mstate["locked"] != model:
                    mstate["locked"] = model
                    print(f"  [model] {model}")
                return pcm, rate
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                if any(k in msg for k in TRANSIENT) and attempt < 2:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                last = e
                break
        if mstate["locked"] is None and last is not None and any(k in str(last) for k in NOT_FOUND):
            print(f"  [model] {model} unavailable, trying next...")
            continue
        raise last
    raise last if last else RuntimeError("no TTS model available")


def write_wav(path: Path, pcm: bytes, rate: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


def post_process(raw: Path, out: Path, af: str) -> bool:
    ff = shutil.which("ffmpeg")
    out.parent.mkdir(parents=True, exist_ok=True)
    if not ff:
        shutil.copyfile(raw, out)
        return False
    subprocess.run(
        [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw),
         "-af", af, "-ar", "24000", "-sample_fmt", "s16", str(out)],
        check=True,
    )
    return True


def write_sidecar(line: Line, model, voice, direction, prompt, crushed: bool, lang: str, spoken: str):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "line_id": line.line_id,
        "asset": line.asset,
        "speaker": line.speaker_raw,
        "lang": lang,
        "text_source": line.text,
        "text_spoken": spoken,
        "voice": voice,
        "direction": direction,
        "prompt": prompt,
        "model": model,
        "bitcrush": crushed,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (LOG_DIR / f"{line.line_id}.prompt.txt").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main():
    ap = argparse.ArgumentParser(description="Batch Gemini-TTS voiceover for Unity dialogue assets")
    ap.add_argument("--assets-dir", default=str(DEF_ASSETS))
    ap.add_argument("--out-dir", default=str(DEF_OUT))
    ap.add_argument("--manifest", default=str(HERE / "voices.json"))
    ap.add_argument("--translations", default=str(DEF_TRANSLATIONS))
    ap.add_argument("--lang", default="en", help="VO language: en (asset text) or a table in translations.json (e.g. ja)")
    ap.add_argument("--model", default=None, help="override manifest model id")
    ap.add_argument("--only", default=None, help="filter: substring of line id / asset name, or exact speaker key")
    ap.add_argument("--accent", default=None, help="override every character's accent with this variant for the run")
    ap.add_argument("--audition", metavar="LINE_ID", default=None,
                    help="render one line once per accent/dialect variant into ab/")
    ap.add_argument("--force", action="store_true", help="regenerate even if the wav exists")
    ap.add_argument("--dry-run", action="store_true", help="print extracted lines + casting, no API calls")
    ap.add_argument("--bitcrush", action="store_true", help="apply a lo-fi crush chain instead of the clean master")
    ap.add_argument("--ab", metavar="LINE_ID", default=None, help="render one line clean AND crushed into ab/")
    ap.add_argument("--no-post", action="store_true", help="skip ffmpeg post-processing")
    ap.add_argument("--sleep", type=float, default=0.4, help="pause between API calls")
    args = ap.parse_args()

    mpath = Path(args.manifest)
    if not mpath.exists():
        sys.exit(f"{mpath} not found -- copy voices.example.json to voices.json first.")
    man = json.loads(mpath.read_text(encoding="utf-8"))
    if args.accent and args.accent not in accent_table(man, args.lang):
        avail = ", ".join(accent_table(man, args.lang)) or "(none)"
        sys.exit(f"unknown accent '{args.accent}' for lang '{args.lang}'. available: {avail}")

    translations = {}
    if args.lang != "en":
        tpath = Path(args.translations)
        if not tpath.exists():
            sys.exit(f"--lang {args.lang} requires {tpath}")
        translations = json.loads(tpath.read_text(encoding="utf-8"))
        if args.lang not in translations:
            sys.exit(f"no '{args.lang}' table in {tpath}")

    lines = load_lines(Path(args.assets_dir), args.only)
    if not lines:
        sys.exit("no dialogue lines matched")

    if args.dry_run:
        print(f"{len(lines)} lines from {args.assets_dir} (lang={args.lang})\n")
        for ln in lines:
            voice, direction, accent = cast(man, ln, accent_key=args.accent, lang=args.lang)
            txt = spoken_text(ln, args.lang, translations) or f"<MISSING {args.lang}>"
            print(f"{ln.line_id:44s} {voice:11s} {direction[:40]:40s} {accent[:24]:24s} | {txt[:48]}")
        print("\ndry run -- no audio generated.")
        return

    models = [m for m in dict.fromkeys(
        ([args.model] if args.model else []) + [man.get("model")] + list(man.get("fallback_models", []))
    ) if m]
    mstate = {"models": models, "locked": None}
    client = make_client()

    if args.audition:
        target = next((ln for ln in lines if ln.line_id == args.audition), None)
        if target is None:
            sys.exit(f"line id not found: {args.audition} (run --dry-run to list ids)")
        variants = accent_table(man, args.lang)
        if not variants:
            sys.exit(f"no accent table for lang '{args.lang}' in manifest")
        txt = spoken_text(target, args.lang, translations)
        if txt is None:
            sys.exit(f"no '{args.lang}' translation for {target.line_id}")
        AB_DIR.mkdir(parents=True, exist_ok=True)
        af = CRUSH_AF if args.bitcrush else CLEAN_AF
        warned = False
        print(f"auditioning {target.line_id} (lang={args.lang}) across {len(variants)} variants:\n")
        for name in variants:
            voice, direction, accent = cast(man, target, accent_key=name, lang=args.lang)
            prompt = build_prompt(direction, accent, txt, args.lang)
            try:
                pcm, rate = synth_any(client, mstate, voice, prompt)
            except Exception as e:  # noqa: BLE001
                print(f"  ! {name}: {e}")
                continue
            tag = name if args.lang == "en" else f"{args.lang}-{name}"
            raw = AB_DIR / f"{target.line_id}__{tag}.raw.wav"
            write_wav(raw, pcm, rate)
            out = AB_DIR / f"{target.line_id}__{tag}.wav"
            ok = post_process(raw, out, af)
            raw.unlink(missing_ok=True)
            if not ok and not warned:
                warned = True
                print("  [warn] ffmpeg not found -- raw takes")
            print(f"  + {tag:14s} {out.name}")
            time.sleep(args.sleep)
        print("\npick a winner, then set \"accent\": \"<name>\" per character in voices.json"
              " (or rerun everything with --accent <name> --force).")
        return

    if args.ab:
        target = next((ln for ln in lines if ln.line_id == args.ab), None)
        if target is None:
            sys.exit(f"line id not found: {args.ab} (run --dry-run to list ids)")
        txt = spoken_text(target, args.lang, translations)
        if txt is None:
            sys.exit(f"no '{args.lang}' translation for {target.line_id}")
        voice, direction, accent = cast(man, target, accent_key=args.accent, lang=args.lang)
        prompt = build_prompt(direction, accent, txt, args.lang)
        pcm, rate = synth_any(client, mstate, voice, prompt)
        AB_DIR.mkdir(parents=True, exist_ok=True)
        base = target.line_id if args.lang == "en" else f"{target.line_id}_{args.lang}"
        raw = AB_DIR / f"{base}.raw.wav"
        write_wav(raw, pcm, rate)
        clean = AB_DIR / f"{base}_clean.wav"
        crush = AB_DIR / f"{base}_crushed.wav"
        had_ff = post_process(raw, clean, CLEAN_AF)
        post_process(raw, crush, CRUSH_AF)
        raw.unlink(missing_ok=True)
        write_sidecar(target, mstate["locked"], voice, direction, prompt, False, args.lang, txt)
        print(f"\nA/B ready (same take, two masters):\n  {clean}\n  {crush}")
        if not had_ff:
            print("ffmpeg not found -- both files are the raw take. Install ffmpeg for the real A/B.")
        return

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    af = CRUSH_AF if args.bitcrush else CLEAN_AF
    gen = skip = fail = 0
    chars = 0
    warned_ff = False

    for ln in lines:
        final = out_dir / f"{ln.line_id}.wav"
        if final.exists() and not args.force:
            skip += 1
            print(f"  = {ln.line_id} (exists)")
            continue
        txt = spoken_text(ln, args.lang, translations)
        if txt is None:
            fail += 1
            print(f"  ! {ln.line_id}: no '{args.lang}' translation")
            continue
        voice, direction, accent = cast(man, ln, accent_key=args.accent, lang=args.lang)
        prompt = build_prompt(direction, accent, txt, args.lang)
        chars += len(prompt)
        try:
            pcm, rate = synth_any(client, mstate, voice, prompt)
        except Exception as e:  # noqa: BLE001
            fail += 1
            print(f"  ! {ln.line_id}: {e}")
            continue
        if args.no_post:
            write_wav(final, pcm, rate)
        else:
            TMP_DIR.mkdir(parents=True, exist_ok=True)
            raw = TMP_DIR / f"{ln.line_id}.raw.wav"
            write_wav(raw, pcm, rate)
            used_ff = post_process(raw, final, af)
            raw.unlink(missing_ok=True)
            if not used_ff and not warned_ff:
                warned_ff = True
                print("  [warn] ffmpeg not found -- writing raw takes (install ffmpeg, rerun with --force)")
        write_sidecar(ln, mstate["locked"], voice, direction, prompt, args.bitcrush, args.lang, txt)
        gen += 1
        print(f"  + {ln.line_id} ({voice}, {args.lang})")
        time.sleep(args.sleep)

    print(f"\ndone: {gen} generated, {skip} skipped, {fail} failed -> {out_dir}")
    print(f"~{chars} chars sent. Load clips by line id in your engine.")


if __name__ == "__main__":
    main()
