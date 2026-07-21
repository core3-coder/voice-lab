# Voice Lab

A tiny, self-contained toolkit for giving your Unity game **AI-generated character
voiceover** — cast voices, direct performances, audition dialects, and batch-generate
every line of dialogue with deterministic filenames your game loads by convention.

Built on **Gemini TTS via Vertex AI** (30 prebuilt voices, natural-language style
prompting), **ffmpeg** mastering, and a zero-dependency local web UI for the fun part:
sitting in the casting chair.

```
gen_voices.py        batch generator (CLI)
voice_lab.py         local casting-booth server (stdlib only)
voice_lab.html       the booth UI
voices.example.json  casting manifest template
translations.example.json  optional per-language spoken text
tests/               stdlib unittest suite for the core logic
```

New here? **[CASTING_GUIDE.md](CASTING_GUIDE.md)** has a paste-ready LLM prompt
that drafts your entire `voices.json`, plus the craft of writing directions and
accents that actually hold.

## How it works

1. **Your dialogue lives in Unity assets.** The parser reads `.asset` files (Unity's
   text YAML) with lines shaped like either of these:

   ```yaml
   lines:
   - speakerId: char:brama          # namespaced ids are stripped to "brama"
     speakerName: Hero (thinking)  # (thinking)/(aside) become delivery hints
     text: Did I leave the stove on...
   ```
   ```yaml
   lines:
   - speaker: Mentor               # simpler legacy shape works too
     text: Patience. The kettle knows when it is ready.
   ```

2. **Every line gets a deterministic id:** `<assetName>_<NN>_<speakerKey>` — e.g.
   `Dock_Morning_00_brama`. That id is the WAV filename, the translation key, the
   override key, and the runtime lookup key. One convention, zero wiring.

3. **Casting lives in `voices.json`.** Per character: a prebuilt voice (the stable
   identity anchor), a performance direction, and an accent key. Accents are defined
   once and realized twice — as accented English, or as an actual dialect when you
   generate another language with `--lang`.

4. **Generation is idempotent.** Reruns skip existing files; `--force` retakes;
   `--only <character>` scopes. Every take writes a JSON sidecar to `prompt-logs/`
   with the full prompt, so you always know exactly how a take was made.

## Setup

You need Python 3.10+, ffmpeg on PATH, and a Google Cloud project with Vertex AI
enabled.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install google-genai

gcloud auth application-default login
export GOOGLE_CLOUD_PROJECT=your-gcp-project-id

cp voices.example.json voices.json

# Try it immediately -- the bundled sample cast in samples/ is used automatically
# whenever no VOICELAB_ASSETS_DIR is set and no ./Dialogue folder exists:
python gen_voices.py --dry-run     # 10 lines, 3 characters, zero setup
# (the sample story is readable at samples/SCRIPT.md)

# Then point at your own game:
export VOICELAB_ASSETS_DIR=/path/to/YourGame/Assets/Dialogue
export VOICELAB_OUT_DIR=/path/to/YourGame/Assets/Resources/Voice
```

## Generate

```bash
python gen_voices.py --dry-run     # verify extraction + casting, no API calls, lists all line ids
python gen_voices.py               # generate everything missing
python gen_voices.py --only wick --force            # retake one character (one run = consistent delivery)
python gen_voices.py --audition Dock_Morning_00_brama  # same line in every accent variant, into ab/
python gen_voices.py --ab Dock_Storm_02_brama        # one take, clean vs lo-fi bitcrushed masters
python gen_voices.py --lang ja --force                 # re-master the set from translations.json
```

Always dry-run first: it prints every line id with its resolved voice, direction,
and accent, and costs nothing.

## The casting booth

```bash
python voice_lab.py    # -> http://localhost:8765
```

Pick a character from the roster, tweak **voice / accent / direction**, choose one of
their real lines, and **Cut a take** — a few seconds later it's playing in your
browser. Takes stack up with their exact settings so you can A/B across attempts and
pull any take's settings back into the editor. When one lands: **Save casting**
writes `voices.json` (with a `.bak`), and **Regen dialog** re-generates that
character's entire set into your output folder with a live log. Preview takes never
touch your game — they land in `lab/` until you regen.

The **Raw JSON** tab edits the whole manifest (accents, per-line overrides, models)
with validation before anything hits disk.

## Loading clips in Unity

Point `VOICELAB_OUT_DIR` inside a `Resources` folder and resolve clips by the same
naming convention when a line is shown:

```csharp
string key = line.speakerId;                       // "char:brama"
int colon = key.LastIndexOf(':');
if (colon >= 0) key = key.Substring(colon + 1);    // "brama"
key = key.Trim().ToLowerInvariant();               // slug to taste
string id = sequenceName + "_" + index.ToString("00") + "_" + key;
var clip = Resources.Load<AudioClip>("Voice/" + id);
if (clip != null) audioSource.PlayOneShot(clip);   // missing clip = silent, text-only
```

Stop the source when advancing lines, and you have full VO with zero per-line wiring.

## Testing

The deterministic core — asset parsing, casting resolution, and prompt building — is
covered by a stdlib-only `unittest` suite. No extra dependencies, no network, no
ffmpeg: the tests run against the bundled `samples/` cast in a few milliseconds.

```bash
python -m unittest discover -s tests -v
```

## Tips from the trenches

- **Regenerate a character's full set in one run.** Prompt-styled delivery drifts
  between batches; one run keeps a character's tone consistent.
- **Accents are stated, then held.** The prompt template pins the accent as its own
  emphatic instruction; if a voice still wanders, make the accent phrase more
  concrete ("the English of a native X speaker: ...") rather than longer.
- **Line overrides are for moments, not characters.** A boastful rival should get a
  humbled override on the line where they lose — the character direction stays theirs.
- **Short lines can flake** with an empty response; the generator treats that as
  transient and retries automatically.
- **Cost is trivial.** A 25-line scene is a few thousand characters — fractions of a
  cent per full pass. Take as many takes as your ears want.

## License

MIT — see LICENSE.
