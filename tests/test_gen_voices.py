#!/usr/bin/env python3
"""Unit tests for the pure parsing/casting/prompt logic in gen_voices.py.

Stdlib-only (unittest) to match the project's no-extra-deps ethos. Nothing here
touches the network, ffmpeg, or the google-genai client -- only the
deterministic functions that turn Unity .asset YAML + voices.json into prompts.

Run:
    python -m unittest discover -s tests -v
    python -m unittest tests.test_gen_voices -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gen_voices as gv  # noqa: E402

SAMPLES = Path(__file__).resolve().parent.parent / "samples"

# A small, self-contained casting manifest so tests never depend on voices.json.
MANIFEST = {
    "model": "test-model",
    "accents": {
        "neutral": "",
        "kansai": "a broad, punchy Kansai accent",
    },
    "accents_ja": {
        "neutral": "",
        "kansai": "in lively Kansai-ben",
    },
    "default": {
        "voice": "Iapetus",
        "direction": "a clear, neutral storyteller",
        "accent": "neutral",
    },
    "characters": {
        "brama": {
            "voice": "Algenib",
            "direction": "a booming retired airship captain",
            "accent": "kansai",
        },
        "wick": {
            "voice": "Sadachbia",
            "direction": "a fast-talking apprentice",
            "accent": "neutral",
        },
    },
    "line_overrides": {
        "Dock_Storm_02_brama": "quiet and iron-sure",
    },
}


class UnquoteTests(unittest.TestCase):
    def test_plain_scalar_untouched(self):
        self.assertEqual(gv.unquote("hello world"), "hello world")

    def test_strips_surrounding_whitespace(self):
        self.assertEqual(gv.unquote("  spaced  "), "spaced")

    def test_double_quotes_removed(self):
        self.assertEqual(gv.unquote('"quoted"'), "quoted")

    def test_single_quotes_removed(self):
        self.assertEqual(gv.unquote("'quoted'"), "quoted")

    def test_double_quote_escapes_unescaped(self):
        self.assertEqual(gv.unquote(r'"say \"hi\""'), 'say "hi"')

    def test_double_quote_backslash_unescaped(self):
        self.assertEqual(gv.unquote(r'"a\\b"'), r"a\b")

    def test_single_quote_doubling_collapses(self):
        self.assertEqual(gv.unquote("'it''s'"), "it's")

    def test_mismatched_quotes_left_alone(self):
        self.assertEqual(gv.unquote("\"oops'"), "\"oops'")


class SlugTests(unittest.TestCase):
    def test_lowercases_and_hyphenates(self):
        self.assertEqual(gv.slug("Captain Brama"), "captain-brama")

    def test_drops_parenthetical(self):
        self.assertEqual(gv.slug("Wick (thinking)"), "wick")

    def test_collapses_runs_of_symbols(self):
        self.assertEqual(gv.slug("a & b -- c"), "a-b-c")

    def test_trims_leading_trailing_separators(self):
        self.assertEqual(gv.slug("  !!name!!  "), "name")

    def test_empty_becomes_unknown(self):
        self.assertEqual(gv.slug("()"), "unknown")
        self.assertEqual(gv.slug("   "), "unknown")


class ParenHintTests(unittest.TestCase):
    def test_extracts_and_lowercases(self):
        self.assertEqual(gv.paren_hint("Wick (Thinking)"), "thinking")

    def test_no_parens_returns_empty(self):
        self.assertEqual(gv.paren_hint("Wick"), "")

    def test_none_returns_empty(self):
        self.assertEqual(gv.paren_hint(None), "")

    def test_first_group_only(self):
        self.assertEqual(gv.paren_hint("a (x) b (y)"), "x")


class LineIdTests(unittest.TestCase):
    def test_zero_padded_index(self):
        ln = gv.Line("Dock_Morning", 0, "Brama", "brama", "", "hi", False)
        self.assertEqual(ln.line_id, "Dock_Morning_00_brama")

    def test_two_digit_index(self):
        ln = gv.Line("Dock_Storm", 12, "Brama", "brama", "", "hi", False)
        self.assertEqual(ln.line_id, "Dock_Storm_12_brama")


class ParseAssetTests(unittest.TestCase):
    def setUp(self):
        self.lines = gv.parse_asset(SAMPLES / "Dock_Morning.asset")

    def test_line_count(self):
        self.assertEqual(len(self.lines), 5)

    def test_indices_are_sequential(self):
        self.assertEqual([ln.index for ln in self.lines], [0, 1, 2, 3, 4])

    def test_speaker_key_from_speaker_id(self):
        self.assertEqual(self.lines[0].speaker_key, "brama")
        self.assertEqual(self.lines[1].speaker_key, "wick")
        self.assertEqual(self.lines[2].speaker_key, "marlow")

    def test_wrapped_text_is_joined(self):
        self.assertIn("broth has gone cold waiting on you", self.lines[0].text)
        self.assertNotIn("\n", self.lines[0].text)

    def test_thought_line_unwrapped_and_flagged(self):
        thought = self.lines[4]
        self.assertTrue(thought.thought)
        self.assertFalse(thought.text.startswith("("))
        self.assertFalse(thought.text.endswith(")"))
        self.assertTrue(thought.text.startswith("He tells that story"))

    def test_thought_line_hint(self):
        self.assertEqual(self.lines[4].hint, "thinking")

    def test_line_ids(self):
        self.assertEqual(self.lines[0].line_id, "Dock_Morning_00_brama")
        self.assertEqual(self.lines[4].line_id, "Dock_Morning_04_wick")


class LoadLinesTests(unittest.TestCase):
    def test_loads_all_samples(self):
        lines = gv.load_lines(SAMPLES, None)
        # Dock_Morning (5) + Dock_Storm (5)
        self.assertEqual(len(lines), 10)

    def test_only_filters_by_speaker_key(self):
        lines = gv.load_lines(SAMPLES, "wick")
        self.assertTrue(lines)
        self.assertTrue(all(ln.speaker_key == "wick" for ln in lines))

    def test_only_filters_by_asset_substring(self):
        lines = gv.load_lines(SAMPLES, "storm")
        self.assertTrue(lines)
        self.assertTrue(all(ln.asset == "Dock_Storm" for ln in lines))

    def test_only_no_match_is_empty(self):
        self.assertEqual(gv.load_lines(SAMPLES, "nobody"), [])

    def test_missing_dir_exits(self):
        with self.assertRaises(SystemExit):
            gv.load_lines(SAMPLES / "does-not-exist", None)


class AccentTableTests(unittest.TestCase):
    def test_english_uses_accents(self):
        self.assertEqual(gv.accent_table(MANIFEST, "en"), MANIFEST["accents"])

    def test_other_lang_uses_suffixed_table(self):
        self.assertEqual(gv.accent_table(MANIFEST, "ja"), MANIFEST["accents_ja"])

    def test_missing_lang_table_is_empty(self):
        self.assertEqual(gv.accent_table(MANIFEST, "fr"), {})


class SpokenTextTests(unittest.TestCase):
    def setUp(self):
        self.line = gv.Line("Dock_Morning", 0, "Brama", "brama", "", "Hello.", False)

    def test_english_returns_source_text(self):
        self.assertEqual(gv.spoken_text(self.line, "en", {}), "Hello.")

    def test_translation_lookup(self):
        tr = {"ja": {"Dock_Morning_00_brama": "こんにちは"}}
        self.assertEqual(gv.spoken_text(self.line, "ja", tr), "こんにちは")

    def test_missing_translation_is_none(self):
        self.assertIsNone(gv.spoken_text(self.line, "ja", {"ja": {}}))


class CastTests(unittest.TestCase):
    def _line(self, key="brama", hint="", thought=False, index=0, asset="Dock_Morning"):
        return gv.Line(asset, index, key.title(), key, hint, "text", thought)

    def test_known_character_voice_and_direction(self):
        voice, direction, accent = gv.cast(MANIFEST, self._line("brama"))
        self.assertEqual(voice, "Algenib")
        self.assertEqual(direction, "a booming retired airship captain")
        self.assertEqual(accent, "a broad, punchy Kansai accent")

    def test_unknown_character_falls_back_to_default(self):
        voice, direction, accent = gv.cast(MANIFEST, self._line("stranger"))
        self.assertEqual(voice, "Iapetus")
        self.assertEqual(direction, "a clear, neutral storyteller")
        self.assertEqual(accent, "")  # neutral -> empty string

    def test_accent_key_override(self):
        _, _, accent = gv.cast(MANIFEST, self._line("wick"), accent_key="kansai")
        self.assertEqual(accent, "a broad, punchy Kansai accent")

    def test_hint_appended_to_direction(self):
        _, direction, _ = gv.cast(MANIFEST, self._line("wick", hint="aside"))
        self.assertIn("a fast-talking apprentice", direction)
        self.assertIn("quiet aside", direction)

    def test_unmapped_hint_used_verbatim(self):
        _, direction, _ = gv.cast(MANIFEST, self._line("wick", hint="whispering"))
        self.assertTrue(direction.endswith("; whispering"))

    def test_thought_adds_inner_thought_direction(self):
        _, direction, _ = gv.cast(MANIFEST, self._line("wick", thought=True))
        self.assertIn("quiet inner thought", direction)

    def test_thought_and_thinking_hint_not_duplicated(self):
        _, direction, _ = gv.cast(MANIFEST, self._line("wick", hint="thinking", thought=True))
        self.assertEqual(direction.count("quiet inner thought"), 1)

    def test_line_override_replaces_direction(self):
        line = self._line("brama", index=2, asset="Dock_Storm")
        self.assertEqual(line.line_id, "Dock_Storm_02_brama")
        _, direction, accent = gv.cast(MANIFEST, line)
        self.assertEqual(direction, "quiet and iron-sure")
        # accent still applies over the override
        self.assertEqual(accent, "a broad, punchy Kansai accent")

    def test_ja_accent_realization(self):
        _, _, accent = gv.cast(MANIFEST, self._line("brama"), lang="ja")
        self.assertEqual(accent, "in lively Kansai-ben")


class BuildPromptTests(unittest.TestCase):
    def test_english_no_accent(self):
        p = gv.build_prompt("a calm voice", "", "Hello there.")
        self.assertEqual(p, "Say this line as a calm voice: Hello there.")

    def test_english_with_accent_mentions_steadiness(self):
        p = gv.build_prompt("a calm voice", "a Kansai accent", "Hello there.")
        self.assertIn("Say this line as a calm voice", p)
        self.assertIn("Speak in a Kansai accent", p)
        self.assertIn("one accent only", p)
        self.assertTrue(p.endswith("The line: Hello there."))

    def test_japanese_no_accent_uses_language_name(self):
        p = gv.build_prompt("a calm voice", "", "こんにちは", lang="ja")
        self.assertEqual(p, "Say this line in Japanese as a calm voice: こんにちは")

    def test_japanese_with_accent(self):
        p = gv.build_prompt("a calm voice", "in Kansai-ben", "こんにちは", lang="ja")
        self.assertIn("Say this line in Japanese as a calm voice", p)
        self.assertIn("in Kansai-ben", p)
        self.assertIn("holding that dialect", p)
        self.assertTrue(p.endswith("こんにちは"))

    def test_unknown_language_falls_back_to_code(self):
        p = gv.build_prompt("a calm voice", "", "bonjour", lang="fr")
        self.assertEqual(p, "Say this line in fr as a calm voice: bonjour")


if __name__ == "__main__":
    unittest.main()
