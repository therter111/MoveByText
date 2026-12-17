"""Tests of nlp/rasa/cases.py and the helpers in nlp/rasa/cross_validate.py.
Standard library only. build.py runs these:  python -m unittest discover -s test/python
ProjectFilesTest checks the cases and their labels against the Java side.
"""

import os
import sys
import tempfile
import unittest

MOD = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(MOD, "nlp", "rasa"))

import cases  # noqa: E402
import cross_validate  # noqa: E402


def labelled(text, *accepted):
    """[(intent, sentence with its labels)] for a message with these accepted replies."""
    return [(e.intent, cases.marked(e)) for e in cases.examples(cases.Case(0, "basic", text, list(accepted)))]


class Cases(unittest.TestCase):

    def test_all_629_cases_in_three_sets(self):
        found = cases.read_cases()
        self.assertEqual([129, 200, 300], [sum(c.set == s for c in found) for s in ("basic", "advanced", "extensive")])

    def test_no_word_is_labelled_twice_and_labels_are_whole_words(self):
        for case in cases.read_cases():
            for e in cases.examples(case):
                end = 0
                for a, b, _, _ in e.labels:
                    self.assertGreaterEqual(a, end, e)
                    self.assertFalse(e.text[b - 1] in ", " or e.text[a - 1:a].isalnum() or e.text[b:b + 1].isalnum(), e)
                    end = b

    def test_java_strings(self):
        self.assertEqual(('a "b"\n\u00e9', 17), cases.java_string('"a \\"b\\"\\n\\u00e9"', 0))

    def test_numbers(self):
        for text, value in (("1,000", 1000), ("150.6", 150.6), ("-50", -50), ("two hundred and twenty-five", 225),
                            ("a hundred", 100), ("two thousand", 2000)):
            self.assertEqual(value, cases.number(text), text)

    def test_intents(self):
        self.assertEqual("out_of_scope", cases.intent_of("<NONE>"))
        self.assertEqual("spawn_fleet+trade_convoy", cases.intent_of("<TRADE:independent:100:Ilm><SPAWN:pirates:40>"))

    def test_the_words_behind_the_reply_are_labelled(self):
        self.assertEqual([("spawn_fleet", "spawn a [tiny](size) [pirate](faction) fleet")],
                         labelled("spawn a tiny pirate fleet", "<SPAWN:pirates:15>"))
        self.assertEqual([("trade_convoy", "a [90](points) point convoy from [Jangala](origin) to [Sindria](destination)")],
                         labelled("a 90 point convoy from Jangala to Sindria", "<TRADE:independent:90:Sindria:Jangala>"))

    def test_only_the_request_is_a_request(self):
        self.assertEqual([("out_of_scope", "Yesterday a huge hegemony fleet ambushed me."),
                          ("spawn_fleet", "Spawn a [small](size) [pirate](faction) fleet.")],
                         labelled("Yesterday a huge hegemony fleet ambushed me. Spawn a small pirate fleet.",
                                  "<SPAWN:pirates:40>"))

    def test_several_fleets_get_groups_and_share_what_is_said_once(self):
        self.assertEqual([("spawn_fleet", '[pirates]{"entity": "faction", "group": "1"} and '
                                          '[remnants]{"entity": "faction", "group": "2"}, both [small](size)')],
                         labelled("pirates and remnants, both small", "<SPAWN:pirates:40><SPAWN:remnants:40>"))

    def test_a_long_message_without_any_clue_is_not_trained_on(self):
        self.assertEqual([], labelled("Hallo. Danke!", "<SPAWN:independent:15>"))

    def test_examples_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "nlu.yml")
            cases.write_examples(path, [cases.Example("spawn_fleet", "pirates", [(0, 7, "faction", None)]),
                                        cases.Example("cancel", "never mind", [])])
            self.assertEqual('version: "3.1"\nnlu:\n- intent: cancel\n  examples: |\n    - never mind\n'
                             '- intent: spawn_fleet\n  examples: |\n    - [pirates](faction)\n', cases.read(path))


class CrossValidate(unittest.TestCase):

    def test_rel_is_short_inside_the_rasa_folder_and_absolute_outside(self):
        inside = os.path.join(cross_validate.HERE, "results", "cv-1")
        self.assertEqual(os.path.join("results", "cv-1"), cross_validate.rel(inside))
        outside = os.path.abspath(os.path.join(cross_validate.HERE, "..", "..", "..", "elsewhere"))
        self.assertEqual(outside, cross_validate.rel(outside))

    def test_parse_console(self):
        console = "\n".join([
            "Writing the results to C:\\mod\\test\\logs\\run.log", "",
            "== place names ==", 'PASS   "spawn pirates" -> <SPAWN:pirates:100>', 'FAIL   "help Jangala"',
            "       1st:      <NONE>", "== advanced - stories ==", 'FLAKY  "a story"', "",
            "== summary ==", "1/3 passed", 'FAIL   "help Jangala"'])
        self.assertEqual([("basic", "place names", "PASS"), ("basic", "place names", "FAIL"),
                          ("advanced", "advanced - stories", "FLAKY")], cross_validate.parse_console(console))
        self.assertEqual("C:\\mod\\test\\logs\\run.log", cross_validate.report_path(console))
        self.assertIsNone(cross_validate.report_path("nothing written"))

    def test_summary_counts_every_tested_case_once(self):
        with tempfile.TemporaryDirectory() as run:
            for n, results in ((1, [("basic", "names", "PASS"), ("basic", "names", "FAIL")]), (2, [("advanced", "long", "PASS")])):
                os.makedirs(cross_validate.part_dir(run, n))
                passed = sum(r[2] == "PASS" for r in results)
                cross_validate.save(dict(part=n, cases=len(results), passed=passed, pass_rate=passed / len(results),
                                         intent_accuracy=0.5, intent_macro_f1=0.5, train_minutes=1, test_minutes=1,
                                         results=results), cross_validate.part_dir(run, n), "summary.json")
            self.assertEqual([2, 3], cross_validate.write_summary(run))
            summary = cross_validate.load(run, "summary.json")
            self.assertEqual({"basic": [1, 2], "advanced": [1, 1]}, summary["per_set"])
            self.assertIn("2/3 (66.7%)", cases.read(os.path.join(run, "summary.md")))


if __name__ == "__main__":
    unittest.main()
