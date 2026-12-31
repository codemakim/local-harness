"""진짜 모델 대신 가짜 모델로 길을 확인한다. 실행: python3 -m unittest discover tests"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import harness
import plan

FAKE = '''
import json, pathlib, sys, time
turn = pathlib.Path(".harness/turn"); n = int(turn.read_text()) if turn.exists() else 0; turn.write_text(str(n + 1))
print(json.dumps({"type": "tool_execution_start", "toolName": "edit", "args": {"path": "a.py"}}), flush=True)
exec(json.loads(sys.argv[1])[n])
'''
LIMITS = {"files": 2, "examples": 5}


def write(text, name="a.py"):
    return f"pathlib.Path({name!r}).write_text({text!r})"


def tests(i):
    return write(f"import unittest, a\nclass T(unittest.TestCase):\n    def test(self): self.assertGreaterEqual(a.x, {i})\n", f"test_{i}.py")


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "a.py").write_text("x = 0")
        (self.root / "keep.txt").write_text("keep")
        (self.root / ".gitignore").write_text("__pycache__/\n")
        self.git("init", "-q"); self.git("add", "-A"); self.git("commit", "-qm", "start")
        plan.save_plan(self.root, LIMITS, "목표", ["된다"], [], ["기능"])

    def git(self, *words):
        return subprocess.run(["git", *words], cwd=self.root, check=True, capture_output=True, text=True).stdout

    def add(self, i, **more):
        given = {"feature": "기능", "title": f"t{i}", "do": f"x를 {i}로 만든다", "examples": [f"a.x를 읽으면 → {i}", "그 밖의 값이면 → 실패"], "files": ["a.py"], "test": f"test_{i}.py", **more}
        return plan.add_task(self.root, LIMITS, **given)


class TestFlow(Base):
    def setUp(self):
        super().setUp()
        self.add(1); self.add(2)

    def run_with(self, *turns, minutes=1):
        (self.root / ".harness/turn").unlink(missing_ok=True)
        flow = copy.deepcopy(harness.load_flow())
        flow["limits"]["minutes"] = minutes
        flow["pi"]["work"] = [sys.executable, "-c", FAKE, json.dumps(turns)]
        return harness.Run(self.root, flow).start()

    def path(self):
        return [e["stage"] for e in harness.last_run(self.root)[0] if e["kind"] == "stage"]

    def text(self):
        return (self.root / "a.py").read_text()

    def test_all_pass(self):
        self.assertEqual(self.run_with(tests(1), write("x = 1"), tests(2), write("x = 2")), "finished")
        self.assertEqual(self.path(), ["test", "build", "judge", "save"] * 2)
        self.assertEqual(self.git("log", "--format=%s").split(), ["t2", "t1", "start"])
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertIn("남은 작업이 없다", harness.outcome(self.root))
        with self.assertRaises(plan.Stop):
            self.run_with()

    def test_retry_gets_the_error(self):
        self.assertEqual(self.run_with(tests(1), write("x = 0  # 틀림"), write("x = 1"), tests(2), write("x = 2")), "finished")
        self.assertEqual(self.path()[:6], ["test", "build", "judge", "build", "judge", "save"])
        self.assertIn("확인 명령이 실패했다", str(harness.events(self.root)))

    def test_two_failures_undo_then_continue(self):
        self.assertEqual(self.run_with(tests(1), write("x = 1"), tests(2), write("x = 1  # a"), write("x = 1  # b")), "needs_me")
        self.assertEqual(self.text(), "x = 1")
        self.assertFalse((self.root / "test_2.py").exists())
        self.assertIn("막힌 작업: t2", harness.outcome(self.root))
        self.assertTrue(list((self.root / ".harness").glob("*.patch")))
        self.assertEqual(self.run_with(tests(2), write("x = 2")), "finished")

    def test_test_that_already_passes_is_rejected(self):
        self.assertEqual(self.run_with(tests(0).replace("test_0", "test_1"), tests(0).replace("test_0", "test_1")), "needs_me")
        self.assertEqual(self.path(), ["test", "ask"])

    def test_broken_test_is_written_again(self):
        self.assertEqual(self.run_with(write("def (", "test_1.py"), tests(1), write("x = 1"), tests(2), write("x = 2")), "finished")

    def patches(self):
        return "".join(p.read_text() for p in (self.root / ".harness").glob("*.patch"))

    def test_test_without_assert_is_rejected(self):
        plan.remove_task(self.root, LIMITS, "t1"); plan.remove_task(self.root, LIMITS, "t2")
        self.add(3, files=["b.py"])   # b.py가 아직 없어서 확인하는 것이 없어도 실패한다
        empty = write("import unittest, b\nclass T(unittest.TestCase):\n    def test(self): b.f()\n", "test_3.py")
        good = write("import unittest, b\nclass T(unittest.TestCase):\n    def test(self): self.assertEqual(b.f(), 3)\n", "test_3.py")
        self.assertEqual(self.run_with(empty, good, write("def f(): return 3", "b.py")), "finished")
        self.add(4, files=["c.py"])
        empty = empty.replace("test_3", "test_4").replace("unittest, b", "unittest, c")
        self.assertEqual(self.run_with(empty, empty), "needs_me")
        self.assertIn("아무것도 확인하지 않는다", harness.outcome(self.root))

    def test_wrong_import_is_rejected(self):
        wrong = write("import unittest, nope_zz\nclass T(unittest.TestCase):\n    def test(self): self.assertEqual(nope_zz.x, 1)\n", "test_1.py")
        self.assertEqual(self.run_with(wrong, wrong), "needs_me")
        self.assertIn("'nope_zz'", harness.outcome(self.root))

    def test_endless_test_is_rejected(self):
        endless = write("import time, unittest\nclass T(unittest.TestCase):\n    def test(self): time.sleep(20); self.assertEqual(1, 2)\n", "test_1.py")
        with mock.patch.object(harness, "CHECK_SECONDS", 0.5):
            self.assertEqual(self.run_with(endless, endless), "needs_me")
        self.assertIn("끝나지 않는다", harness.outcome(self.root))

    def test_finds_asserts(self):
        path = self.root / "t.test.mjs"
        for text, expected in [('import assert from "node:assert"; assert.equal(1, 1)', True),
                               ('import { equal as same } from "node:assert/strict"; same(1, 1)', True),
                               ('import test from "node:test"; test("x", t => t.assert.equal(1, 1))', True),
                               ('import * as check from "assert"; check.equal(1, 1)', True),
                               ('import assert from "node:assert"; import { f } from "./a.mjs"; f()', False)]:
            path.write_text(text)
            self.assertEqual(harness.asserts(path), expected, text)
        path = self.root / "t.py"
        for text, expected in [("assert f() == 1", True), ("with self.assertRaises(ValueError): f()", True), ("f()  # assert", False)]:
            path.write_text(text)
            self.assertEqual(harness.asserts(path), expected, text)

    def test_missing_file_to_build_is_fine(self):
        python, node = "ModuleNotFoundError: No module named '{}'", "Cannot find module '{}' imported from /p/x.test.mjs"
        self.assertEqual(harness.stray_import(python.format("src"), ["src/calc.py"]), "")
        self.assertEqual(harness.stray_import(python.format("src.calc"), ["src/calc.py"]), "")
        self.assertEqual(harness.stray_import(python.format("src.other"), ["src/calc.py"]), "src.other")
        self.assertEqual(harness.stray_import(node.format("/p/src/a.mjs"), ["src/a.mjs"]), "")
        self.assertEqual(harness.stray_import(node.format("/p/a.mjs"), ["src/a.mjs"]), "/p/a.mjs")
        self.assertEqual(harness.stray_import("Cannot find package 'zzz' imported from /p/x.test.mjs", ["a.mjs"]), "zzz")

    def test_discarded_changes_are_kept(self):
        during_test = tests(1) + ";" + write("쓰던 글 1", "keep.txt")
        during_build = write("x = 1") + ";" + write("쓰던 글 2", "new.txt") + ";" + write("# 쓰던 글 3", "test_1.py")
        self.assertEqual(self.run_with(during_test, tests(1), during_build, write("x = 1 "), tests(2), write("x = 2")), "finished")
        for i in (1, 2, 3):
            self.assertIn(f"쓰던 글 {i}", self.patches())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_git_rm_is_undone(self):
        remove = 'import subprocess;subprocess.run(["git","rm","-q","keep.txt"])'
        self.assertEqual(self.run_with(tests(1), write("x = 1") + ";" + remove, write("x = 1 "), tests(2), write("x = 2")), "finished")
        self.assertEqual((self.root / "keep.txt").read_text(), "keep")
        self.add(3)
        with self.assertRaisesRegex(plan.Stop, "마치지 못했어요"):
            self.run_with(tests(3), remove + ";sys.exit(3)")
        self.assertEqual((self.root / "keep.txt").read_text(), "keep")

    def test_files_left_by_tests_are_not_blamed_on_the_builder(self):
        messy = write("import pathlib, unittest, a\nclass T(unittest.TestCase):\n    def test(self):\n        pathlib.Path('out').mkdir(exist_ok=True)\n        pathlib.Path('out/left.txt').write_text('x')\n        pathlib.Path('keep.txt').write_text('y')\n        self.assertGreaterEqual(a.x, 1)\n", "test_1.py")
        self.assertEqual(self.run_with(messy, write("x = 0  # 틀림"), write("x = 1"), tests(2), write("x = 2")), "finished")
        self.assertEqual(self.path(), ["test", "build", "judge", "build", "judge", "save", "test", "build", "judge", "save"])
        self.assertNotIn("고치면 안 되는", str(harness.events(self.root)))
        self.assertFalse((self.root / "out").exists())
        self.assertEqual((self.root / "keep.txt").read_text(), "keep")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_leftovers_are_kept(self):
        messy = write("import pathlib, unittest, a\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertGreaterEqual(a.x, 1)\n        pathlib.Path('left.txt').write_text('남은 것')\n", "test_1.py")
        self.assertEqual(self.run_with(messy, write("x = 1"), tests(2), write("x = 2")), "finished")
        self.assertFalse((self.root / "left.txt").exists())
        self.assertIn("+남은 것", self.patches())

    def test_builder_cannot_touch_tests_or_other_files(self):
        bad = ";".join([write("x = 1"), write("", "test_1.py"), write("hacked", "keep.txt"), write("x", "new.txt")])
        self.assertEqual(self.run_with(tests(1), bad, write("x = 1 "), tests(2), write("x = 2")), "finished")
        self.assertEqual((self.root / "keep.txt").read_text(), "keep")
        self.assertFalse((self.root / "new.txt").exists())
        self.assertIn("assertGreaterEqual", (self.root / "test_1.py").read_text())

    def test_breaking_finished_work_is_caught(self):
        self.assertEqual(self.run_with(tests(1), write("x = 1"), write("import unittest, a\nclass T(unittest.TestCase):\n    def test(self): self.assertEqual(a.y, 2)\n", "test_2.py"),
                                       write("y = 2"), write("x = 1\ny = 2")), "finished")
        self.assertIn("망가졌다", str(harness.events(self.root)))

    def test_model_commit_is_undone(self):
        sneaky = write("x = 1") + ';import subprocess;subprocess.run(["git","commit","-qam","sneaky"])'
        self.run_with(tests(1), sneaky, tests(2), write("x = 2"))
        self.assertNotIn("sneaky", self.git("log", "--format=%s"))

    def test_too_slow_is_stopped(self):
        self.assertEqual(self.run_with("time.sleep(60)", "time.sleep(60)", minutes=0.01), "needs_me")

    def test_pi_that_never_starts_is_stopped(self):
        flow = copy.deepcopy(harness.load_flow())
        flow["limits"]["start_minutes"] = 0.01
        flow["pi"]["work"] = [sys.executable, "-c", "import time; time.sleep(60)"]
        with self.assertRaisesRegex(plan.Stop, "시작하지 않아서"):
            harness.Run(self.root, flow).start()

    def test_waiting_to_start_is_not_working_time(self):
        flow = copy.deepcopy(harness.load_flow())
        flow["limits"]["minutes"] = 0.02   # 1.2초. 시작하기 전에 2초를 기다려도 괜찮아야 한다
        flow["pi"]["work"] = [sys.executable, "-c", "import time; time.sleep(2); print('{}', flush=True)"]
        run = harness.Run(self.root, flow)
        self.assertEqual(harness.call(run, "build", ""), "")

    def test_model_crash_undoes(self):
        with self.assertRaises(plan.Stop):
            self.run_with(tests(1), write("x = 9") + ";sys.exit(3)")
        self.assertEqual(self.text(), "x = 0")

    def test_refuses_unsaved_changes(self):
        (self.root / "a.py").write_text("내 작업")
        with self.assertRaises(plan.Stop):
            self.run_with()
        self.assertEqual(self.text(), "내 작업")

    def test_command_and_before(self):
        flow = harness.load_flow()
        words = harness.command(flow["pi"]["work"], ("ollama", "qwen"), "할 일")
        self.assertEqual((words[words.index("--provider") + 1], words[words.index("--model") + 1], words[-1]), ("ollama", "qwen", "할 일"))
        self.assertNotIn("--model", harness.command(flow["pi"]["work"], (), "할 일"))   # 없으면 Pi의 기본 모델
        flow["pi"]["work"] = ["-c", "raise SystemExit(3)"]   # before가 앞에 붙어야만 실행할 수 있는 명령이 된다
        with self.assertRaisesRegex(plan.Stop, "큰모델"):
            harness.Run(self.root, flow, ("p", "큰모델"), [sys.executable]).start()


class TestPlan(Base):
    def refused(self, word, **more):
        with self.assertRaises(plan.Stop) as caught:
            self.add(1, **more)
        self.assertIn(word, str(caught.exception))
        self.assertEqual(plan.read(self.root)["tasks"], [])

    def test_big_or_vague_tasks_are_refused(self):
        self.refused("files는", files=["a.py", "b.py", "c.py"])
        self.refused("examples는", examples=["하나만 있는 예시 → 1"])
        self.refused("examples는", examples=[f"예시 {i}번을 넣으면 → {i}" for i in range(6)])
        self.refused("너무 짧은", examples=["된다", "안 된다"])
        self.refused("feature는", feature="없는 기능")
        self.refused("400자", do="가" * 401)
        self.refused("경로", files=["../밖.py"])
        self.refused("test는", test="check.sh")
        self.refused("이미 있다", test="a.py")

    def test_edit_rules(self):
        with self.assertRaises(plan.Stop):
            plan.summary(self.root)
        self.add(1)
        self.assertIn("예시: a.x를 읽으면 → 1", plan.show_plan(self.root))
        self.assertIn("1. t1", plan.summary(self.root))
        with self.assertRaises(plan.Stop):
            self.add(1)
        with self.assertRaises(plan.Stop):
            plan.save_plan(self.root, LIMITS, "목표", ["된다"], [], ["다른 기능"])
        plan.remove_task(self.root, LIMITS, "t1")
        self.assertEqual(plan.read(self.root)["tasks"], [])


if __name__ == "__main__":
    unittest.main()
