"""Tests of the spaCy server's helpers that need no spaCy: picking the rules (rules.py), keeping a word's case, the
template vocabulary the typo fix uses, and server.py's answer in Rasa's format, which SpacyClient.java reads.
build.py runs these:  python -m unittest discover -s test/python
"""

import os
import sys
import unittest

MOD = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(MOD, "nlp", "spacy"))

import rules  # noqa: E402
import server  # noqa: E402


class ParseNames(unittest.TestCase):

    def test_empty_and_all_give_every_rule(self):
        self.assertEqual(rules.ALL, rules.parse_names(""))
        self.assertEqual(rules.ALL, rules.parse_names(None))
        self.assertEqual(rules.ALL, rules.parse_names(" ALL "))

    def test_none_gives_no_rule(self):
        self.assertEqual([], rules.parse_names("none"))

    def test_a_list_is_trimmed_and_lowercased(self):
        self.assertEqual(["typos", "cues"], rules.parse_names(" Typos , cues "))

    def test_an_unknown_name_stops_the_server(self):
        with self.assertRaises(SystemExit):
            rules.parse_names("typos,bogus")


class SameCase(unittest.TestCase):

    def test_the_corrected_word_keeps_the_original_case(self):
        self.assertEqual("SPAWN", rules.same_case("SPWAN", "spawn"))
        self.assertEqual("Spawn", rules.same_case("Spwan", "spawn"))
        self.assertEqual("spawn", rules.same_case("spwan", "spawn"))


class TemplateVocabulary(unittest.TestCase):

    def test_template_words_of_four_letters_or_more_in_lower_case(self):
        words = rules.template_vocabulary()
        self.assertIn("spawn", words)
        self.assertIn("convoy", words)
        short_or_upper = [w for w in words if len(w) < 4 or w != w.lower()]
        self.assertEqual([], short_or_upper)


class FakeEntity:
    def __init__(self, label, text, start):
        self.label_, self.text, self.start_char, self.end_char = label, text, start, start + len(text)


class FakeDoc:
    def __init__(self, cats, ents):
        self.cats, self.ents = cats, ents


class ModelParse(unittest.TestCase):
    """What the server sends back, in Rasa's /model/parse format."""

    def test_the_top_intent_first_and_the_ranking_sorted(self):
        doc = FakeDoc({"cancel": 0.05, "spawn_fleet": 0.8, "out_of_scope": 0.15}, [])
        result = server.model_parse(lambda text: doc, "spawn pirates")
        self.assertEqual("spawn pirates", result["text"])
        self.assertEqual({"name": "spawn_fleet", "confidence": 0.8}, result["intent"])
        self.assertEqual(["spawn_fleet", "out_of_scope", "cancel"], [r["name"] for r in result["intent_ranking"]])

    def test_entities_with_a_group_after_the_mark(self):
        text = "a big pirate fleet"
        doc = FakeDoc({"spawn_fleet": 1.0}, [FakeEntity("size", "big", 2), FakeEntity("faction#1", "pirate", 6)])
        entities = server.model_parse(lambda t: doc, text)["entities"]
        self.assertEqual({"entity": "size", "value": "big", "start": 2, "end": 5, "extractor": "spacy"}, entities[0])
        self.assertEqual({"entity": "faction", "value": "pirate", "start": 6, "end": 12, "extractor": "spacy",
                          "group": "1"}, entities[1])

    def test_no_intent_scores_give_nlu_fallback(self):
        result = server.model_parse(lambda text: FakeDoc({}, []), "hi")
        self.assertEqual({"name": "nlu_fallback", "confidence": 0.0}, result["intent"])
        self.assertEqual([], result["intent_ranking"])


class Describe(unittest.TestCase):

    def test_entities_with_their_groups(self):
        result = {"intent": {"name": "spawn_fleet", "confidence": 0.98},
                  "entities": [{"entity": "size", "value": "small"},
                               {"entity": "faction", "value": "pirate", "group": "1"}]}
        self.assertEqual("spawn_fleet 0.98: size=small faction=pirate#1", server.describe(result))

    def test_no_entities(self):
        self.assertEqual("out_of_scope 0.90", server.describe({"intent": {"name": "out_of_scope", "confidence": 0.9},
                                                                "entities": []}))


if __name__ == "__main__":
    unittest.main()
