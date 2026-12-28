"""진짜 모델 대신 가짜 모델로 길을 확인한다. 실행: python3 -m unittest discover tests"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import harness
import plan

FAKE = '''
import json, pathlib, sys, time
turn = pathlib.Path(".harness/turn"); n = int(turn.read_text()) if turn.exists() else 0; turn.write_text(str(n + 1))
print(json.dumps({"type": "tool_execution_start", "toolName": "edit", "args": {"path": "a.py"}}), flush=True)
exec(json.loads(sys.argv[1])[n])
'''
MINE = {"provider": "p", "model": "m", "before": []}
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
        return harness.Run(self.root, flow, MINE).start()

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
        words = harness.command(flow["pi"]["work"], {"provider": "ollama", "model": "qwen", "before": []}, "할 일")
        self.assertEqual((words[words.index("--provider") + 1], words[words.index("--model") + 1], words[-1]), ("ollama", "qwen", "할 일"))
        flow["pi"]["work"] = ["-c", "raise SystemExit(3)"]   # before가 앞에 붙어야만 실행할 수 있는 명령이 된다
        with self.assertRaisesRegex(plan.Stop, "큰모델"):
            harness.Run(self.root, flow, {"provider": "p", "model": "큰모델", "before": [sys.executable]}).start()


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
