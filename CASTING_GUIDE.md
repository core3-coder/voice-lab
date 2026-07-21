# Casting Guide

How to go from "I have characters" to "my game speaks" — including a paste-ready
prompt that gets an LLM to draft your entire `voices.json`, and the hand-tuning
craft for when your ear disagrees with it.

## The anatomy of a direction

Every line is generated as `Say this line as {direction}: {text}`, so a direction
must be a **noun phrase** that completes that sentence. The pattern that works:

> **article + archetype, age/energy; vocal texture, one vivid behavioral tell**

Examples of the shape (invent your own):

- `a theatrical young braggart announcing themselves to the whole town; grand, swaggering, delighted with themselves`
- `a calm veteran teacher in their fifties; unhurried, dry, gently amused`
- `a frail town archivist; thin, papery voice that turns theatrical when reading aloud`

Keep it 12–25 words. The model weights early words most, so lead with what matters.
No brackets, no imperatives, no second person.

## Making accents stick

Accents drift if they're a vague clause at the end of a long direction. Two rules
fixed it for us:

1. **Phrase accents as native-speaker descriptions with concrete traits:**
   `the English of a native X speaker: a light, natural, consistent X accent with
   gentle vowel coloring and even syllable rhythm` — the word *consistent* and two
   concrete phonetic traits beat any amount of adjectives.
2. **Let the tool do the emphasis.** The generator sends the accent as its own
   instruction ("hold that exact accent steadily through every word... one accent
   only") — so never bake accent text into directions or overrides, or it doubles.

Define accents once, assign per character by key. If you ship a second spoken
language, mirror the same keys in `accents_<lang>` as *actual dialect* realizations
— one key per character, two realizations.

## Choosing from the 30 voices

| Register | Voices (vibe) |
|---|---|
| Bright / young | Zephyr (bright), Puck (upbeat), Leda (youthful), Autonoe (bright), Laomedeia (upbeat), Sadachbia (lively) |
| Deep / authoritative | Charon (informative), Algenib (gravelly), Alnilam (firm), Orus (firm), Rasalgethi (informative), Sadaltager (knowledgeable) |
| Soft / gentle | Achernar (soft), Vindemiatrix (gentle), Enceladus (breathy), Sulafat (warm) |
| Even / neutral | Iapetus (clear), Schedar (even), Erinome (clear), Callirrhoe (easy-going), Umbriel (easy-going) |
| Character / texture | Fenrir (excitable), Gacrux (mature), Kore (firm), Pulcherrima (forward), Despina (smooth), Algieba (smooth), Achird (friendly), Zubenelgenubi (casual), Aoede (breezy) |

Give every named character a **unique voice** — the prebuilt voice is the identity
anchor; the direction shapes it. Two characters on the same voice will blur no
matter how different the directions are. Save one neutral voice for `default`
(unknown speakers).

## Overrides are for moments

`line_overrides` replace a character's direction for exactly one line id. Use them
where the character breaks pattern — the braggart humbled after losing, the stoic's
voice cracking — not to fix a casting you don't like (fix the character direction
instead). Overrides are performance-only; the accent still applies automatically.

Delivery hints come free: `(thinking)` or `(aside)` in a `speakerName` becomes
"spoken as a quiet inner thought / aside" with no override needed, and a fully
parenthesized text line is treated as internal monologue.

## Paste-ready prompt: draft my voices.json

Paste this into your favorite LLM, then paste your cast below it. Validate the
output (`python -c "import json; json.load(open('voices.json'))"`), dry-run, and
start cutting takes.

```
You are a voice casting director for a video game using a TTS pipeline with 30
prebuilt voices. Produce a complete, valid voices.json for my cast.

SCHEMA (produce exactly this shape):
{
  "model": "gemini-3.1-flash-tts-preview",
  "fallback_models": ["gemini-2.5-pro-preview-tts", "gemini-2.5-flash-preview-tts"],
  "accents": { "<key>": "<accent phrase or empty string>", ... },
  "default": { "voice": "<voice>", "direction": "<direction>", "accent": "<key>" },
  "characters": { "<speakerKey>": { "voice": "...", "direction": "...", "accent": "<key>" }, ... },
  "line_overrides": { }
}

VOICE ROSTER (name — vibe):
Zephyr—bright, Puck—upbeat, Charon—informative, Kore—firm, Fenrir—excitable,
Leda—youthful, Orus—firm, Aoede—breezy, Callirrhoe—easy-going, Autonoe—bright,
Enceladus—breathy, Iapetus—clear, Umbriel—easy-going, Algieba—smooth,
Despina—smooth, Erinome—clear, Algenib—gravelly, Rasalgethi—informative,
Laomedeia—upbeat, Achernar—soft, Alnilam—firm, Schedar—even, Gacrux—mature,
Pulcherrima—forward, Achird—friendly, Zubenelgenubi—casual,
Vindemiatrix—gentle, Sadachbia—lively, Sadaltager—knowledgeable, Sulafat—warm

RULES:
1. Every character gets a UNIQUE voice from the roster; pick register by age and
   authority, vibe by personality. Reserve one neutral voice for "default".
2. Directions are noun phrases completing "Say this line as ___": article-led,
   12-25 words, shaped as archetype + age/energy + vocal texture + one vivid
   behavioral tell. No brackets, no imperatives, no second person.
3. speakerKey = lowercase slug of the game's speaker id after any namespace
   ("char:brama" -> "brama"; spaces and punctuation become hyphens).
4. Define 2-5 accents as: "the English of a native X speaker: a consistent X
   accent with <two concrete phonetic traits>". Include "neutral": "". Assign
   per character; use neutral when unsure. Never mention accents inside
   directions — the pipeline appends them separately.
5. Leave line_overrides empty; those are added later for emotional pivot lines.
6. Output ONLY the JSON. No commentary, no markdown fences.

MY CAST (name, age, role, personality, relationships, a sample line each):
<paste yours here>
```

## Paste-ready prompt: audition one character

When a casting isn't landing, get three contrasting candidates to cut takes with:

```
You are a voice casting director. Given this character and the voice roster below,
propose THREE contrasting castings to audition. For each: voice, a direction
(noun phrase completing "Say this line as ___", 12-25 words, archetype + age +
texture + one vivid tell), and one sentence on what this take would emphasize.
Make the three genuinely different interpretations, not variations of one idea.

VOICE ROSTER: <paste the roster from above>

CHARACTER:
<name, age, role, personality, a few of their actual lines>
```

Cut a take of each in the lab against the character's loudest line — big emotions
expose a bad casting fastest. Load the winner's settings, save, regen.

## Worked example: the sample cast

The repo ships three original characters in `samples/` so you can see the full arc.
Here is exactly what you would paste under "MY CAST" in the drafting prompt:

```
Brama, 60s, retired airship captain who now runs a dockside noodle stand. Booming
and weathered, sentimental about the sky he no longer flies, turns every order
into half a story. Sample line: "The fog is mine. Caught it off the cape in a
jar, back when the sky still had teeth."

Wick, 14, apprentice lamplighter. Fast-talking, perpetually late, nervous and
brave in the same breath, worships Brama. Sample line: "I can get the last lamps
lit before it hits. I am fast. I am... okay, I am mostly fast."

Marlow, 30s, customs inspector. Dry, precise, unimpressed by everything including
storms; kindness buried under paperwork. Sample line: "Manifest says forty crates
of ginger. I count thirty-nine, and one crate of, quote, miscellaneous fog."
```

And the castings that came out (see `voices.example.json`), with the reasoning:

- **brama -> Algenib** (gravelly): the register does the age and the weather; the
  direction adds the warmth and the storytelling tic so orders never sound cold.
- **wick -> Sadachbia** (lively): energy first; "words tumbling over each other"
  buys the pace, "nervous and brave in the same breath" keeps him sympathetic.
- **marlow -> Schedar** (even): the flattest voice in the roster, so the comedy
  comes entirely from the writing -- deadpan is a casting choice, not a direction.

One override ships with it: `Dock_Storm_02_brama` -- the moment the boom drops and
he gives a real order ("Leave the lamps, boy."). That is what overrides are for:
the line where a character breaks their own pattern.

## Workflow that works

1. Draft the manifest with the prompt above.
2. `--dry-run` — read every resolved direction like a script supervisor.
3. In the lab, audition each main character on their most emotional line.
4. Save castings, regen character by character (one run per character = consistent
   delivery).
5. Add `line_overrides` only after hearing the full scenes — the moments will tell
   you where they're needed.
