"""10-fold cross-validation of the Rasa NLU model on the 629 hand-written cases of LlmPromptTest.

The cases are the only data (see cases.py). They are split into 10 parts with the same mix of requests in each. For
every part a model is trained on the other 9 parts and tested on that one, so every case is tested exactly once, by a
model that never saw it. Sentences of one message always stay in the same part.

A part is tested in two ways:
- "rasa test nlu": how well the model finds the intent and the labelled words of each sentence;
- LlmPromptTest, through a Rasa server on port 5006: whether the mod gets an accepted command for the whole message.
  This is the number to compare with Gemini and Qwen. Port 5006 keeps clear of start-server.bat (5005), and the test
  gets its own settings file, so data/config/llmdata.json is never touched.

Every training, test and server is a process of its own, so memory is freed between parts.

Everything goes into results/cv-<date>-<time>/:
    config.yml                 the pipeline, copied at the start
    folds.json                 the case numbers of each part (see cases.py)
    full.log                   everything this script and Rasa printed, all parts
    summary.md, summary.json   scores per part, their mean and spread, pass rates over all 629 cases
    part-01/ ... part-10/
        train/                 the other parts' sentences, and the lookup tables
        test.yml               this part's sentences
        model/model.tar.gz     the model trained for this part
        results/               Rasa's reports, mistakes and plots
        commands/              LlmPromptTest on this part's cases: report.log, console.txt, server.log
        part.log               what Rasa printed
        summary.json           this part's scores and times

Run cross-validate.bat, or in the Rasa environment:
    python cross_validate.py                          new run
    python cross_validate.py --resume results/cv-...  continue a stopped run, skipping the parts already done

Needs a JDK 17 or newer and the Starsector jars, as build.py does.
"""

import argparse
import collections
import datetime
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request

import cases

HERE = cases.HERE
MOD = cases.MOD
RESULTS = os.path.join(HERE, "results")
FOLDS = 10
SEED = 42  # The same split every time for the same cases
PORT = 5006
SETS = [name for name, _ in cases.CASE_FILES]

# The JDK, the classpath and javac come from the mod's own build script
sys.path.insert(0, MOD)
import build  # noqa: E402

ENV = dict(
    os.environ,
    PYTHONUTF8="1",
    PYTHONIOENCODING="utf-8",
    TF_CPP_MIN_LOG_LEVEL="2",
    SQLALCHEMY_SILENCE_UBER_WARNING="1",
    # Each part trains on different data, so Rasa's training cache would only fill up with entries never reused
    RASA_MAX_CACHE_SIZE="0",
)

METRICS = [
    ("pass_rate", "Commands right"),
    ("intent_accuracy", "Intent accuracy"),
    ("intent_macro_f1", "Intent F1 (macro)"),
    ("entity_micro_f1", "Entity F1 (micro)"),
]


class Log:
    """Writes to full.log, to the current part's part.log and to the console."""

    def __init__(self, path):
        self.full = open(path, "a", encoding="utf-8")
        self.part = None

    def write(self, text):
        for f in (self.full, self.part, sys.stdout):
            if f:
                f.write(text)
                f.flush()

    def say(self, message):
        self.write("[%s] %s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), message))


def part_dir(run, n):
    return os.path.join(run, "part-%02d" % n)


def rel(path):
    """Short path from the rasa folder; absolute when outside it, where a "..\\.." path can pass Windows' 260-char limit."""
    short = os.path.relpath(os.path.abspath(path), HERE)
    return os.path.abspath(path) if short.startswith("..") else short


def save(data, *path):
    with open(os.path.join(*path), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load(*path):
    with open(os.path.join(*path), encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------------------------------------------------
# The parts
# ---------------------------------------------------------------------------------------------------------------------

def make_parts(log, run):
    """Splits the cases into 10 stratified parts and writes each part's train and test files."""
    from sklearn.model_selection import StratifiedKFold

    everything = cases.read_cases()
    sentences = [cases.examples(c) for c in everything]
    kinds = [cases.intent_of(c.accepted[0]) for c in everything]
    kinds = ["several" if "+" in k else k for k in kinds]  # too few of each mix to spread over 10 parts
    splitter = StratifiedKFold(n_splits=FOLDS, shuffle=True, random_state=SEED)
    folds = []
    for n, (train, test) in enumerate(splitter.split(kinds, kinds), 1):
        part = part_dir(run, n)
        os.makedirs(os.path.join(part, "train"))
        cases.write_examples(os.path.join(part, "train", "nlu.yml"), [e for i in train for e in sentences[i]])
        cases.write_lookups(os.path.join(part, "train", "lookups.yml"))
        cases.write_examples(os.path.join(part, "test.yml"), [e for i in test for e in sentences[i]])
        folds.append([int(i) for i in test])
    save(folds, run, "folds.json")
    log.say("Split %d cases (%s), %d sentences, into %d parts" % (
        len(everything), ", ".join("%s %d" % k for k in collections.Counter(kinds).most_common()),
        sum(map(len, sentences)), FOLDS))


# ---------------------------------------------------------------------------------------------------------------------
# Training, and Rasa's own test
# ---------------------------------------------------------------------------------------------------------------------

def run_rasa(log, args):
    """Runs one rasa command and copies its output to the logs. Returns (exit code, minutes)."""
    log.say("rasa " + " ".join(args))
    start = time.time()
    # Text mode turns the progress bar's carriage returns into new lines, so the logs stay readable
    proc = subprocess.Popen([sys.executable, "-m", "rasa"] + args, cwd=HERE, env=ENV, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    for line in proc.stdout:
        log.write(line)
    return proc.wait(), (time.time() - start) / 60


def _f1(report, key):
    return report[key]["f1-score"] if key in report else None


def read_scores(results):
    """The headline numbers from Rasa's intent and entity reports for one part."""
    intents = load(results, "intent_report.json")
    scores = {"intent_accuracy": intents["accuracy"] if "accuracy" in intents else _f1(intents, "micro avg"),
              "intent_macro_f1": _f1(intents, "macro avg")}
    if os.path.exists(os.path.join(results, "DIETClassifier_report.json")):
        entities = load(results, "DIETClassifier_report.json")
        scores["entity_micro_f1"] = _f1(entities, "micro avg")
        scores["entities"] = {label: {"f1": v["f1-score"], "support": v["support"]}
                              for label, v in entities.items() if isinstance(v, dict) and "avg" not in label}
    return scores


# ---------------------------------------------------------------------------------------------------------------------
# The commands the mod makes of it: LlmPromptTest
# ---------------------------------------------------------------------------------------------------------------------

def compile_tests(classes):
    """The mod's code and LlmPromptTest, into classes. Returns the java command that runs them."""
    jdk, classpath = build.find_jdk(), build.classpath()
    tests = ["LlmPromptTest", "LlmPromptAdvancedCases", "LlmPromptExtensiveCases", "LlmTestReport"]
    build.javac(jdk, build.java_files("src") + [os.path.join(cases.TESTS, t + ".java") for t in tests], classes, classpath)
    return [os.path.join(jdk, "java" + build.EXE), "-Dfile.encoding=UTF-8", "-Dsun.stdout.encoding=UTF-8",
            "-cp", classes + os.pathsep + classpath, "KirizsKeve.MoveByText.LlmPromptTest"]


def write_config(path):
    """The example settings with the provider set to the Rasa server on PORT."""
    example = os.path.join(MOD, "data", "config", "llmdata.json.example")
    with open(example, encoding="utf-8") as f:
        cfg = json.loads("".join(line for line in f if not line.strip().startswith("#")))
    cfg["provider"] = "rasa"
    cfg["rasa"] = {"url": "http://127.0.0.1:%d" % PORT, "token": "", "minConfidence": 0.5, "timeoutSeconds": 30}
    save(cfg, path)


def status():
    """What the server on PORT says about itself, or None when nothing answers."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/status" % PORT, timeout=3) as r:
            return json.load(r)
    except Exception:
        return None


def stop(server):
    # /T: the venv's python.exe starts the real interpreter as a child process, which has to go too
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"], capture_output=True)
    else:
        server.kill()
    server.wait()
    for _ in range(30):
        if status() is None:
            return
        time.sleep(1)


def parse_console(text):
    """(set, group, PASS/FAIL/FLAKY/ERROR) for each case, in order."""
    found, group = [], None
    for line in text.splitlines():
        m = re.match(r"^== (.+) ==$", line)
        if m:
            group = m.group(1)
            continue
        m = re.match(r"^(PASS|FAIL|FLAKY|ERROR)\s+\"", line)
        if m and group and group != "summary":
            s = "advanced" if group.startswith("advanced") else "extensive" if group.startswith("extensive") else "basic"
            found.append((s, group, m.group(1)))
    return found


def report_path(console):
    """The log file LlmPromptTest says it writes ("Writing the results to ..."), or None."""
    m = re.search(r"Writing the results to (.+\.log)", console)
    return m.group(1).strip() if m else None


def test_commands(model, numbers, out, java):
    """Runs LlmPromptTest on the cases with these numbers against one model; parse_console()'s list."""
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    if status() is not None:
        raise RuntimeError("something is already listening on port %d" % PORT)
    config = os.path.join(out, "llmdata.json")
    write_config(config)
    with open(os.path.join(out, "server.log"), "w", encoding="utf-8") as server_log:
        start = time.time()
        server = subprocess.Popen([sys.executable, "-m", "rasa", "run", "--enable-api", "--interface", "127.0.0.1",
                                   "--port", str(PORT), "--model", model],
                                  cwd=HERE, env=ENV, stdout=server_log, stderr=subprocess.STDOUT)
        try:
            while not (status() or {}).get("model_file"):
                if server.poll() is not None or time.time() - start > 300:
                    raise RuntimeError("the Rasa server did not start, see " + server_log.name)
                time.sleep(2)
            proc = subprocess.run(java + [config, "cases=" + ",".join(map(str, numbers))], cwd=MOD, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=3600)
        finally:
            stop(server)
    console = proc.stdout + proc.stderr
    with open(os.path.join(out, "console.txt"), "w", encoding="utf-8") as f:
        f.write(console)
    report = report_path(console)
    if report and os.path.exists(report):
        shutil.move(report, os.path.join(out, "report.log"))  # out of test/logs, next to the rest
    found = parse_console(console)
    if len(found) != len(numbers) or any(result == "ERROR" for _, _, result in found):
        raise RuntimeError("LlmPromptTest did not get an answer for every case, see " + os.path.join(out, "console.txt"))
    return found


# ---------------------------------------------------------------------------------------------------------------------
# One part
# ---------------------------------------------------------------------------------------------------------------------

def run_part(log, run, n, java):
    """Trains and tests one part. Returns True when it finished."""
    part = part_dir(run, n)
    for leftover in ("model", "results", "commands"):  # From an earlier attempt that was stopped
        shutil.rmtree(os.path.join(part, leftover), ignore_errors=True)
    numbers = sorted(load(run, "folds.json")[n - 1])
    model = os.path.join(part, "model", "model.tar.gz")
    log.part = open(os.path.join(part, "part.log"), "w", encoding="utf-8")
    try:
        log.say("Part %d of %d: testing on %d cases, training on the others" % (n, FOLDS, len(numbers)))
        code, train_minutes = run_rasa(log, [
            "train", "nlu", "--config", rel(os.path.join(run, "config.yml")), "--nlu", rel(os.path.join(part, "train")),
            "--out", rel(os.path.join(part, "model")), "--fixed-model-name", "model"])
        if code:
            log.say("Part %d: training failed (exit code %d)" % (n, code))
            return False
        start = time.time()
        code, _ = run_rasa(log, ["test", "nlu", "--model", rel(model), "--nlu", rel(os.path.join(part, "test.yml")),
                                 "--out", rel(os.path.join(part, "results")), "--successes"])
        if code:
            log.say("Part %d: testing failed (exit code %d)" % (n, code))
            return False
        try:
            found = test_commands(model, numbers, os.path.join(part, "commands"), java)
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            log.say("Part %d: %s" % (n, e))
            return False

        passed = sum(result == "PASS" for _, _, result in found)
        summary = dict(part=n, cases=len(numbers), passed=passed, pass_rate=passed / len(numbers),
                       train_minutes=round(train_minutes, 1), test_minutes=round((time.time() - start) / 60, 1),
                       **read_scores(os.path.join(part, "results")), results=found)
        save(summary, part, "summary.json")
        log.say("Part %d done: %d of %d cases right (%.1f%%), intent accuracy %s, entity F1 (micro) %s" % (
            n, passed, len(numbers), 100 * passed / len(numbers), _num(summary["intent_accuracy"]),
            _num(summary.get("entity_micro_f1"))))
        return True
    finally:
        log.part.close()
        log.part = None


# ---------------------------------------------------------------------------------------------------------------------
# The summary
# ---------------------------------------------------------------------------------------------------------------------

def _num(x, digits=3):
    return "-" if x is None else "%.*f" % (digits, x)


def pass_rates(results, key):
    """{key(set, group): [passed, cases]}, in the order the cases come."""
    rates = {}
    for s, group, result in results:
        rate = rates.setdefault(key(s, group), [0, 0])
        rate[0] += result == "PASS"
        rate[1] += 1
    return rates


def write_summary(run):
    """Writes summary.md and summary.json for the parts finished so far."""
    done = [n for n in range(1, FOLDS + 1) if os.path.exists(os.path.join(part_dir(run, n), "summary.json"))]
    if not done:
        return None
    parts = [load(part_dir(run, n), "summary.json") for n in done]
    results = [r for p in parts for r in p["results"]]

    overall = {}
    for key, _ in METRICS:
        values = [p[key] for p in parts if p.get(key) is not None]
        if values:
            overall[key] = dict(mean=statistics.mean(values), std=statistics.stdev(values) if len(values) > 1 else 0.0,
                                min=min(values), max=max(values))
    per_set = pass_rates(results, lambda s, g: s)
    per_set = {s: per_set[s] for s in SETS if s in per_set}
    per_group = pass_rates(sorted(results, key=lambda r: SETS.index(r[0])), lambda s, g: g)
    total = [sum(v[0] for v in per_set.values()), sum(v[1] for v in per_set.values())]
    per_entity = {}
    for p in parts:
        for label, v in p.get("entities", {}).items():
            entity = per_entity.setdefault(label, {"f1": [], "support": 0})
            entity["f1"].append(v["f1"])
            entity["support"] += v["support"]
    per_entity = {k: dict(mean_f1=statistics.mean(v["f1"]), examples=v["support"]) for k, v in sorted(per_entity.items())}

    rate = lambda v: "%d/%d (%.1f%%)" % (v[0], v[1], 100 * v[0] / v[1])
    md = ["# Rasa NLU cross-validation on the hand-written cases", "",
          "Run `%s`: %d of %d parts done. Each part's model is trained on the other %d parts and tested on its own "
          "cases, so every case is tested once, by a model that never saw it."
          % (os.path.basename(run), len(done), FOLDS, FOLDS - 1), "",
          "## Cases the mod gets an accepted command for", "", "| Set | Right |", "|---|---|"]
    md += ["| %s | %s |" % (s, rate(v)) for s, v in per_set.items()] + ["| **all** | **%s** |" % rate(total)]
    md += ["", "## Spread over the parts", "", "| | Mean | Std | Min | Max |", "|---|---|---|---|---|"]
    for key, name in METRICS:
        if key in overall:
            md.append("| %s | %s |" % (name, " | ".join(_num(overall[key][k]) for k in ("mean", "std", "min", "max"))))
    md += ["", "Intents and entities are scored per sentence against the labels cases.py works out, which are not "
               "hand-made.", "",
           "## Per part", "", "| Part | Cases | " + " | ".join(name for _, name in METRICS) + " | Train min | Test min |",
           "|" + "---|" * (len(METRICS) + 4)]
    for p in parts:
        md.append("| %d | %d | %s | %s | %s |" % (p["part"], p["cases"], " | ".join(_num(p.get(k)) for k, _ in METRICS),
                                                _num(p["train_minutes"], 1), _num(p["test_minutes"], 1)))
    md += ["", "## Per group", "", "| Group | Right |", "|---|---|"]
    md += ["| %s | %s |" % (g, rate(v)) for g, v in per_group.items()]
    if per_entity:
        md += ["", "## Per entity, mean over parts", "", "| Entity | F1 | Examples |", "|---|---|---|"]
        md += ["| %s | %s | %d |" % (label, _num(v["mean_f1"]), v["examples"]) for label, v in per_entity.items()]

    with open(os.path.join(run, "summary.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(md) + "\n")
    save(dict(run=os.path.basename(run), folds=FOLDS, parts_done=done, passed=total[0], cases=total[1], per_set=per_set,
              per_group=per_group, overall=overall, per_entity=per_entity,
              per_part=[{k: v for k, v in p.items() if k != "results"} for p in parts]), run, "summary.json")
    return total


def main():
    parser = argparse.ArgumentParser(description="10-fold cross-validation of the Rasa model on the hand-written cases.")
    parser.add_argument("--resume", metavar="RUN_FOLDER", help="continue a stopped run, e.g. results/cv-20261027-153000")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.resume:
        run = os.path.abspath(args.resume)
        if not os.path.exists(os.path.join(run, "folds.json")):
            sys.exit("No folds.json in %s, start a new run instead" % run)
        log = Log(os.path.join(run, "full.log"))
        log.say("Resuming " + rel(run))
    else:
        run = os.path.join(RESULTS, "cv-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
        os.makedirs(run)
        shutil.copy(os.path.join(HERE, "config.yml"), run)
        log = Log(os.path.join(run, "full.log"))
        log.say("New %d-fold cross-validation in %s" % (FOLDS, rel(run)))
        make_parts(log, run)

    with tempfile.TemporaryDirectory(prefix="movebytext-cv-", ignore_cleanup_errors=True) as work:
        java = compile_tests(os.path.join(work, "classes"))
        for n in range(1, FOLDS + 1):
            if os.path.exists(os.path.join(part_dir(run, n), "summary.json")):
                log.say("Part %d already done, skipping it" % n)
                continue
            finished = run_part(log, run, n, java)
            write_summary(run)
            if not finished:
                log.say("Stopped at part %d. Continue with: cross-validate.bat --resume %s" % (n, rel(run)))
                return 1

    passed, total = write_summary(run)
    log.say("All %d parts done: %d of %d cases right (%.1f%%). Summary: %s" % (
        FOLDS, passed, total, 100 * passed / total, rel(os.path.join(run, "summary.md"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
