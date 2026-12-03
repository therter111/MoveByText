"""Tests of the --coverage helpers in build.py. Standard library only; build.py runs them:
python -m unittest discover -s test/python
"""

import importlib.util
import os
import unittest

MOD = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

spec = importlib.util.spec_from_file_location("movebytext_build", os.path.join(MOD, "build.py"))
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

HEADER = ("GROUP,PACKAGE,CLASS,INSTRUCTION_MISSED,INSTRUCTION_COVERED,BRANCH_MISSED,BRANCH_COVERED,LINE_MISSED,"
          "LINE_COVERED,COMPLEXITY_MISSED,COMPLEXITY_COVERED,METHOD_MISSED,METHOD_COVERED\n")


class Coverage(unittest.TestCase):

    def test_jacoco_summary_adds_up_lines_and_branches_per_package_and_in_total(self):
        csv_text = HEADER + ("MoveByText,KirizsKeve.MoveByText.nlp,CommandBuilder,10,90,2,8,3,27,1,9,0,5\n"
                             "MoveByText,KirizsKeve.MoveByText.nlp,Settings,0,40,0,0,0,12,0,4,0,4\n"
                             "MoveByText,KirizsKeve.MoveByText.game,PlaceFinder,50,50,6,4,10,10,3,2,2,3\n")
        summary = build.jacoco_summary(csv_text)
        self.assertEqual([39, 42, 8, 10], summary["KirizsKeve.MoveByText.nlp"])
        self.assertEqual([10, 20, 4, 10], summary["KirizsKeve.MoveByText.game"])
        self.assertEqual([49, 62, 12, 20], summary["total"])

    def test_jacoco_summary_of_an_empty_report(self):
        self.assertEqual({}, build.jacoco_summary(HEADER))

    def test_percent(self):
        self.assertEqual("81%", build.percent(81, 100))
        self.assertEqual("67%", build.percent(2, 3), "rounded to the nearest whole percent")
        self.assertEqual("-", build.percent(0, 0), "nothing to count: '-', not a division by zero")

    def test_python_commands_run_the_same_tests_with_or_without_coverage(self):
        plain = build.python_commands()
        measured = build.python_commands(coverage=True)
        self.assertEqual(len(plain), len(measured))
        for p, m in zip(plain, measured):
            self.assertEqual(p[1:], m[-len(p) + 1:], "the same script or module, with the same arguments")
            self.assertEqual(p[0], m[0], "the same Python")
            self.assertEqual(["-m", "coverage", "run", "--parallel-mode", "--branch"], m[1:6])
            self.assertEqual(build.PYTHON_SOURCE, m[m.index("--source") + 1])
        omitted = measured[0][measured[0].index("--omit") + 1].split(",")
        self.assertEqual(build.PYTHON_OMIT, omitted)
        self.assertFalse(any("coverage" in part for part in sum(plain, [])), "no coverage without --coverage")

    def test_coverage_output_stays_in_out(self):
        out = os.path.join(MOD, "out") + os.sep
        for path in (build.COVERAGE, build.JACOCO_EXEC, build.PYTHON_DATA):
            self.assertTrue(path.startswith(out), path + " should be under out/, which git ignores")


if __name__ == "__main__":
    unittest.main()
