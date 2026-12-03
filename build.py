"""Builds the mod without IntelliJ: compiles src/, writes jars/MoveByText.jar and runs the offline tests.

    python build.py                    compile, write the jar, run AllOfflineTests and the Python tests
    python build.py --no-test          compile and write the jar only
    python build.py --test-only        compile and run the tests, leave the jar alone
    python build.py --filter history   run only the Java tests whose name contains "history"
    python build.py --test-only --coverage   the tests, measuring which code they run (reports in out/coverage/)

--coverage runs the Java tests with JaCoCo's agent and the Python tests under coverage.py, then writes HTML reports
to out/coverage/java/ (the classes built from src/) and out/coverage/python/ (the tools in nlp/), and prints lines and
branches per Java package and the Python total. It needs jacocoagent.jar and jacococli.jar in ~/.tools/jacoco (or
JACOCO_HOME) and coverage.py for this Python; find_coverage_tools() says where to get them. Python code that the Java
tests start is not measured. With --filter only the Java side is measured, as only the Java tests run.

Every build also runs SandboxCheck on what it built: a JDK class Starsector refuses to load for mods (java.io.File,
most of java.io and java.lang.reflect...) fails the build, because the game would only say so when running that code.

Needs Python 3 (standard library only) and a JDK 17 or newer: JAVA_HOME, else the newest one in ~/.jdks, else javac
on the PATH. The classpath is the Starsector jars (starsector-core) and RolflectionLib, as in the IntelliJ project.
Everything is compiled into out/build/, which is wiped first, so classes of deleted sources never reach the jar.
Exits with 1 when compiling, the sandbox check or a test fails.

The Python tests are test/python/ (unittest) and nlp/spacy/test_distance.py; some Java tests run Python too, with
this same interpreter (-Dmovebytext.python). nlp/rasa/test_handwritten.py uses find_jdk(), classpath() and javac()
from here.
"""

import argparse
import csv
import glob
import io
import os
import shutil
import subprocess
import sys

MOD = os.path.dirname(os.path.abspath(__file__))
EXE = ".exe" if os.name == "nt" else ""
CORE = os.path.normpath(os.path.join(MOD, "..", "..", "starsector-core"))
MOD_LIBS = [os.path.normpath(os.path.join(MOD, "..", "RolflectionLib-SS-main", "jars", "RolflectionLibJAR.jar"))]
BUILD = os.path.join(MOD, "out", "build")
JAR = os.path.join(MOD, "jars", "MoveByText.jar")
JAVA_RELEASE = "17"  # the game's own JRE is Java 17
TEST_MAIN = "KirizsKeve.MoveByText.AllOfflineTests"

# --coverage: JaCoCo for the Java tests, coverage.py for the Python ones; everything lands in out/coverage/
COVERAGE = os.path.join(MOD, "out", "coverage")
JACOCO_EXEC = os.path.join(COVERAGE, "jacoco.exec")
PYTHON_DATA = os.path.join(COVERAGE, "python.coverage")
DEFAULT_JACOCO_HOME = os.path.join(os.path.expanduser("~"), ".tools", "jacoco")
# The Python code measured is the nlp/ folder's tools; its two test scripts are left out
PYTHON_SOURCE = os.path.join(MOD, "nlp")
PYTHON_OMIT = ["*test_distance.py", "*test_rules.py"]


def find_jdk():
    """The bin folder of a JDK: JAVA_HOME, else the newest in ~/.jdks, else javac on the PATH."""
    homes = [os.environ["JAVA_HOME"]] if os.environ.get("JAVA_HOME") else []
    homes += sorted(glob.glob(os.path.join(os.path.expanduser("~"), ".jdks", "*")), reverse=True)
    for home in homes:
        if os.path.exists(os.path.join(home, "bin", "javac" + EXE)):
            return os.path.join(home, "bin")
    javac_path = shutil.which("javac")
    if javac_path:
        return os.path.dirname(javac_path)
    sys.exit("No JDK found. Set JAVA_HOME to a JDK 17 or newer.")


def classpath():
    """The Starsector jars and the mods this one needs, as one classpath string."""
    jars = sorted(glob.glob(os.path.join(CORE, "*.jar")))
    if not jars:
        sys.exit("No Starsector jars in %s. This folder must be in Starsector/mods/." % CORE)
    return os.pathsep.join(jars + [p for p in MOD_LIBS if os.path.exists(p)])


def javac(jdk, sources, out_dir, cp):
    """Compiles the sources into out_dir; exits when javac reports an error."""
    os.makedirs(out_dir, exist_ok=True)
    argfile = os.path.join(out_dir, "..", os.path.basename(out_dir) + "-sources.txt")
    with open(argfile, "w", encoding="utf-8") as f:
        # Forward slashes: a backslash inside quotes is an escape character in javac argument files
        f.write("\n".join('"%s"' % s.replace("\\", "/") for s in sources))
    result = subprocess.run([os.path.join(jdk, "javac" + EXE), "--release", JAVA_RELEASE, "-encoding", "UTF-8",
                             "-nowarn", "-d", out_dir, "-cp", cp, "@" + argfile])
    if result.returncode != 0:
        sys.exit("javac failed")
    print("compiled %d source files into %s" % (len(sources), shown(out_dir)), flush=True)


def shown(path):
    """A path for messages: relative to the mod folder when it is inside it."""
    rel = os.path.relpath(os.path.abspath(path), MOD)
    return os.path.abspath(path) if rel.startswith("..") else rel


def java_files(folder):
    return sorted(glob.glob(os.path.join(MOD, folder, "**", "*.java"), recursive=True))


def write_jar(jdk, classes):
    os.makedirs(os.path.dirname(JAR), exist_ok=True)
    tmp = JAR + ".tmp"
    result = subprocess.run([os.path.join(jdk, "jar" + EXE), "--create", "--file", tmp, "-C", classes, "."])
    if result.returncode != 0:
        sys.exit("jar failed")
    os.replace(tmp, JAR)  # only a complete jar replaces the old one
    print("wrote %s" % shown(JAR), flush=True)


def main():
    parser = argparse.ArgumentParser(description="Build MoveByText and run its offline tests.")
    parser.add_argument("--no-test", action="store_true", help="only compile and write the jar")
    parser.add_argument("--test-only", action="store_true", help="compile and test, but don't write the jar")
    parser.add_argument("--filter", help="run only the tests whose name contains this")
    parser.add_argument("--coverage", action="store_true",
                        help="also measure which code the tests run (JaCoCo, coverage.py); reports in out/coverage/")
    args = parser.parse_args()
    if args.coverage and args.no_test:
        parser.error("--coverage measures the tests, so it can't go with --no-test")

    jdk = find_jdk()
    jacoco = find_coverage_tools() if args.coverage else None
    cp = classpath()
    shutil.rmtree(BUILD, ignore_errors=True)
    classes = os.path.join(BUILD, "classes")
    javac(jdk, java_files("src"), classes, cp)
    if not args.test_only:
        write_jar(jdk, classes)
    sandbox_check(jdk, classes if args.test_only else JAR)
    if args.no_test:
        return

    test_classes = os.path.join(BUILD, "test-classes")
    javac(jdk, java_files("test"), test_classes, classes + os.pathsep + cp)
    # Some Java tests check the Python tools; they run them with this same interpreter
    command = [os.path.join(jdk, "java" + EXE), "-Dfile.encoding=UTF-8", "-Dsun.stdout.encoding=UTF-8",
               "-Dmovebytext.python=" + sys.executable,
               "-cp", os.pathsep.join([test_classes, classes, cp]), TEST_MAIN]
    if args.filter:
        command.append(args.filter)
    if jacoco:
        shutil.rmtree(COVERAGE, ignore_errors=True)
        os.makedirs(COVERAGE)
        # Only the mod's own classes are instrumented; the report then keeps those from src/ (not the tests)
        command.insert(1, "-javaagent:%s=destfile=%s,append=false,includes=KirizsKeve.*" % (jacoco[0], JACOCO_EXEC))
    java_tests = subprocess.run(command, cwd=MOD).returncode
    python_tests = 0 if args.filter else python_checks(args.coverage)
    if jacoco:
        java_coverage_report(jdk, jacoco[1], classes)
        if not args.filter:
            python_coverage_report()
    sys.exit(1 if java_tests or python_tests else 0)


def sandbox_check(jdk, target):
    """Fails the build when the code uses a JDK class that Starsector refuses to load for mods (see SandboxCheck)."""
    tools = os.path.join(BUILD, "tools")
    source = os.path.join(MOD, "test", "KirizsKeve", "MoveByText", "SandboxCheck.java")
    javac(jdk, [source], tools, "")
    result = subprocess.run([os.path.join(jdk, "java" + EXE), "-cp", tools, "KirizsKeve.MoveByText.SandboxCheck",
                             target], cwd=MOD)
    if result.returncode != 0:
        sys.exit("the sandbox check failed: the game would refuse to load part of the mod")


def python_checks(coverage=False):
    """The checks written in Python that need nothing but the standard library; the number that failed.

    test/python/ holds unittest tests of the training tools and a syntax check of every .py file;
    nlp/spacy/test_distance.py checks rules.py's distance() against the table Java is tested against too.
    With coverage, each run records which lines of nlp/ it ran, for python_coverage_report().
    """
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")  # no __pycache__ folders in the mod
    if coverage:
        env["COVERAGE_FILE"] = PYTHON_DATA
    failed = 0
    for command in python_commands(coverage):
        failed += subprocess.run(command, cwd=MOD, env=env).returncode != 0
    return failed


def python_commands(coverage=False):
    """The commands python_checks() runs: plain, or each under coverage.py with its own data file."""
    python = [sys.executable]
    if coverage:
        python += ["-m", "coverage", "run", "--parallel-mode", "--branch", "--source", PYTHON_SOURCE,
                   "--omit", ",".join(PYTHON_OMIT)]
    tests = os.path.join(MOD, "test", "python")
    return [python + [os.path.join(MOD, "nlp", "spacy", "test_distance.py")],
            python + ["-m", "unittest", "discover", "-s", tests, "-t", tests]]


def find_coverage_tools():
    """(JaCoCo's agent jar, its command-line jar) for --coverage; exits with what to install when one is missing.

    JaCoCo comes from JACOCO_HOME, else ~/.tools/jacoco: jacocoagent.jar and jacococli.jar, which are
    org.jacoco.agent-<version>-runtime.jar and org.jacoco.cli-<version>-nodeps.jar from Maven Central, renamed.
    coverage.py must be installed for the Python that runs this script (pip install coverage).
    """
    home = os.environ.get("JACOCO_HOME") or DEFAULT_JACOCO_HOME
    agent, cli = os.path.join(home, "jacocoagent.jar"), os.path.join(home, "jacococli.jar")
    if not (os.path.exists(agent) and os.path.exists(cli)):
        sys.exit("--coverage needs JaCoCo's jacocoagent.jar and jacococli.jar in %s (or set JACOCO_HOME): "
                 "org.jacoco.agent-<version>-runtime.jar and org.jacoco.cli-<version>-nodeps.jar from Maven "
                 "Central, renamed." % home)
    if subprocess.run([sys.executable, "-m", "coverage", "--version"], capture_output=True).returncode != 0:
        sys.exit("--coverage needs coverage.py for %s: %s -m pip install coverage" % (sys.executable, sys.executable))
    return agent, cli


def jacoco_summary(csv_text):
    """{package: [lines covered, lines, branches covered, branches]} from JaCoCo's CSV report, plus "total"."""
    summary = {}
    for row in csv.DictReader(io.StringIO(csv_text)):
        counts = [int(row["LINE_COVERED"]), int(row["LINE_COVERED"]) + int(row["LINE_MISSED"]),
                  int(row["BRANCH_COVERED"]), int(row["BRANCH_COVERED"]) + int(row["BRANCH_MISSED"])]
        for key in (row["PACKAGE"], "total"):
            summary[key] = [a + b for a, b in zip(summary.get(key, [0, 0, 0, 0]), counts)]
    return summary


def percent(part, whole):
    """'81%', or '-' when there is nothing to count."""
    return "%d%%" % round(100.0 * part / whole) if whole else "-"


def java_coverage_report(jdk, cli, classes):
    """JaCoCo's HTML and CSV reports for the classes built from src/, and lines and branches per package."""
    if not os.path.exists(JACOCO_EXEC):
        print("no Java coverage was recorded", flush=True)
        return
    html, csv_path = os.path.join(COVERAGE, "java"), os.path.join(COVERAGE, "java.csv")
    result = subprocess.run([os.path.join(jdk, "java" + EXE), "-jar", cli, "report", JACOCO_EXEC,
                             "--classfiles", classes, "--sourcefiles", os.path.join(MOD, "src"),
                             "--html", html, "--csv", csv_path, "--name", "MoveByText"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stdout + result.stderr + "the Java coverage report failed", flush=True)
        return
    with open(csv_path, encoding="utf-8") as f:
        summary = jacoco_summary(f.read())
    print("\nJava coverage (src/), lines and branches:")
    for package in sorted(summary, key=lambda p: (p == "total", p)):
        lines, all_lines, branches, all_branches = summary[package]
        print("  %-40s %5d/%-5d %4s   %4d/%-4d %4s" % (package, lines, all_lines, percent(lines, all_lines),
                                                     branches, all_branches, percent(branches, all_branches)))
    print("  report: %s" % shown(os.path.join(html, "index.html")), flush=True)


def python_coverage_report():
    """Merges the Python runs' data, writes coverage.py's HTML report and prints the total."""
    env = dict(os.environ, COVERAGE_FILE=PYTHON_DATA)
    coverage = [sys.executable, "-m", "coverage"]
    if subprocess.run(coverage + ["combine", "-q"], cwd=MOD, env=env).returncode != 0:
        print("no Python coverage was recorded", flush=True)
        return
    html = os.path.join(COVERAGE, "python")
    subprocess.run(coverage + ["html", "-q", "-d", html], cwd=MOD, env=env)
    report = subprocess.run(coverage + ["report", "--skip-empty"], cwd=MOD, env=env, capture_output=True, text=True)
    with open(os.path.join(COVERAGE, "python.txt"), "w", encoding="utf-8") as f:
        f.write(report.stdout)
    lines = [line for line in report.stdout.splitlines() if line.startswith(("Name", "TOTAL"))]
    print("\nPython coverage (nlp/; Miss = statements not run, BrPart = branches taken only one way):")
    for line in lines or ["no total in coverage.py's report"]:
        print("  " + line)
    print("  per file: %s, report: %s" % (shown(os.path.join(COVERAGE, "python.txt")),
                                          shown(os.path.join(html, "index.html"))), flush=True)


if __name__ == "__main__":
    main()
