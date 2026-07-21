# The Lamplighter's Dock — sample script

Two short scenes, three characters. This is the human-readable mirror of the
`.asset` files in this folder — the lines are verbatim, so what you read here is
exactly what gets voiced. Line ids map as `<Asset>_<NN>_<speaker>`, e.g. Brama's
first line below is `Dock_Morning_00_brama`.

---

## Scene 1 — Dock_Morning

*Dawn. A harbor dock. BRAMA (60s, retired airship captain) stirs a pot at his
noodle stand. MARLOW (30s, customs inspector) works through a manifest. WICK
(14, apprentice lamplighter) arrives at a sprint, late.*

**BRAMA:** Wick! The lamps went dark an hour past dawn and my broth has gone
cold waiting on you. Move those legs, boy!

**WICK:** Sorry-sorry-sorry! The north pier ladder iced over and I had to go the
long way and... is that pork broth?

**MARLOW:** Manifest says forty crates of ginger. I count thirty-nine, and one
crate of, quote, miscellaneous fog.

**BRAMA:** The fog is mine. Caught it off the cape in a jar, back when the sky
still had teeth.

**WICK** *(thinking)*: He tells that story every morning... and every morning
the jar looks a little emptier.

> The `(thinking)` marker on Wick's last line lives in the asset's `speakerName`
> field — the pipeline turns it into a quiet inner-thought delivery automatically.

---

## Scene 2 — Dock_Storm

*Late afternoon. The wind has changed. MARLOW watches the barometer. WICK is
already reaching for his lighting pole.*

**MARLOW:** Barometer is dropping. Whatever is left on the pier in ten minutes
belongs to the sea.

**WICK:** I can get the last lamps lit before it hits. I am fast. I am... okay,
I am mostly fast.

**BRAMA:** Leave the lamps, boy.

**WICK:** But the ferry cannot see the...

**BRAMA:** I said leave them. The sky and I are old friends. She will let one
boat through for me.

> "Leave the lamps, boy." is the emotional pivot — the manifest ships a
> `line_overrides` entry for `Dock_Storm_02_brama` that drops Brama's boom to
> quiet iron. That is the override philosophy in one line: moments, not
> characters.
