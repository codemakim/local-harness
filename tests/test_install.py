"""빈 컴퓨터를 흉내 낸 홈 폴더와 가짜 Pi로 설치하고, /lh가 부르는 것을 그대로 불러 본다. 모델은 부르지 않는다."""
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

LH = Path(__file__).resolve().parent.parent / "lh"
TABLE = """provider  model                 context  max-out  thinking  images
ollama    qwen2.5-coder:7b      128K     16.4K    no        no    
lmstudio  org/big-model         131.1K   32.8K    yes       yes   
"""


class TestInstall(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home, tools = Path(temp.name).resolve() / "home", Path(temp.name).resolve() / "tools"
        self.home.mkdir(); tools.mkdir()
        self.table = tools / "table"
        self.table.write_text(TABLE)
        (tools / "pi").write_text(f'#!/bin/sh\ncat "{self.table}"\n')
        (tools / "pi").chmod(0o755)
        self.env = {"HOME": str(self.home), "PATH": f"{self.home}/.local/bin:{tools}:{os.environ['PATH']}",
                    "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@b"}
        self.config = self.home / ".config/local-harness/config.toml"

    def lh(self, *words, given="", cwd=None, **env):
        result = subprocess.run([sys.executable, LH, *words], cwd=cwd or self.home, env={**self.env, **env}, input=given, capture_output=True, text=True, timeout=30)
        return result.stdout + result.stderr

    def open(self, folder, **given):
        return json.loads(self.lh("tool", "open", given=json.dumps(given), cwd=folder))

    def choose(self, provider="ollama", model="qwen2.5-coder:7b"):
        self.lh("tool", "choose", given=json.dumps({"provider": provider, "model": model}))

    def folder(self, name="앱", **files):
        path = self.home / name
        path.mkdir()
        for file, text in files.items():
            (path / file).write_text(text)
        return path

    def git(self, root, *words):
        return subprocess.run(["git", *words], cwd=root, env={**os.environ, **self.env}, capture_output=True, text=True).stdout

    def test_install_and_uninstall(self):
        self.assertIn("등록했어요", self.lh("setup"))
        self.assertNotIn("등록했어요", self.lh("setup"))
        self.assertTrue((self.home / ".pi/agent/extensions/lh.ts").resolve().samefile(LH.parent / "chat.ts"))
        self.choose("lmstudio", "org/big-model")
        self.assertNotIn("확인  ", self.lh("doctor"))
        self.assertIn("정상  고른 모델: org/big-model", self.lh("doctor"))
        self.assertIn("지웠어요", self.lh("uninstall"))
        self.assertEqual([p for p in self.home.rglob("*") if p.is_symlink() or not p.is_dir()], [])

    def test_first_time_asks_for_model_and_makes_nothing(self):
        app = self.folder()
        self.assertEqual(self.open(app), {"need": "model"})
        self.assertEqual(json.loads(self.lh("tool", "models", given="{}")), [["ollama", "qwen2.5-coder:7b"], ["lmstudio", "org/big-model"]])
        self.table.write_text("No models available. Use /login to log into a provider\n  /docs/models.md\n")
        self.assertIn("models.json", self.lh("tool", "models", given="{}"))
        self.assertEqual(list(app.iterdir()), [])

    def test_asks_before_preparing_this_folder(self):
        self.choose()
        app = self.folder(**{"a.py": "x = 1", ".DS_Store": ""})
        self.assertEqual(self.open(app), {"need": "init", "root": str(app), "files": 1})
        self.assertFalse((app / ".git").exists())
        got = self.open(app, init=True)
        self.assertEqual((got["root"], got["model"]), (str(app), "qwen2.5-coder:7b"))
        self.assertIn("아직 계획이 없다", got["prompt"])
        self.assertTrue("start_work" in got["tools"] and "bash" not in got["tools"])
        self.assertEqual(self.git(app, "status", "--porcelain"), "")
        self.assertEqual(self.open(app)["root"], str(app))   # 두 번째부터는 묻지 않는다

    def test_repo_is_used_from_inside_and_kept(self):
        self.choose()
        app = self.folder(**{"a.py": "x = 1"})
        self.git(app, "init", "-q")
        self.assertEqual(self.open(app)["need"], "init")   # 저장 지점이 아직 없다
        self.git(app, "add", "-A"); self.git(app, "commit", "-qm", "내 것")
        (app / "src").mkdir()
        self.assertEqual(self.open(app / "src")["root"], str(app))
        self.assertEqual(self.git(app, "log", "--format=%s").split("\n")[0], "내 것")

    def test_home_is_not_a_project(self):
        self.choose()
        self.assertEqual(self.open(self.home), {"need": "name"})
        self.assertEqual(self.open(self.home, init=True), {"need": "name"})
        self.assertEqual(self.open(self.home, name="가계부")["root"], str(self.home / "Projects/가계부"))
        self.assertIn("쓸 수 없어요", self.lh("tool", "open", given='{"name": "../밖"}'))

    def test_choose_again_keeps_before(self):
        self.choose()
        self.config.write_text(self.config.read_text().replace("before = []", 'before = ["nice", "-n5"]'))
        self.choose("lmstudio", "org/big-model")
        mine = tomllib.loads(self.config.read_text())
        self.assertEqual((mine["model"], mine["before"]), ("org/big-model", ["nice", "-n5"]))

    def test_unknown_words_only_show_help(self):
        for words in ([], ["--help"], ["chat", "가계부"], ["init"], ["run", "-x"]):
            self.assertIn("Pi 안에서 /lh로", self.lh(*words))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_asks_for_git_name_first(self):
        self.choose()
        app = self.folder()
        self.assertIn("user.name", self.lh("tool", "open", given='{"init": true}', cwd=app, GIT_COMMITTER_NAME="", GIT_AUTHOR_NAME=""))
        self.assertEqual(list(app.iterdir()), [])

    def test_other_lh_is_kept(self):
        other = self.home / ".local/bin/lh"
        other.parent.mkdir(parents=True)
        other.write_text("남의 것")
        self.assertIn("다른 파일", self.lh("setup"))
        self.lh("uninstall")
        self.assertEqual(other.read_text(), "남의 것")


if __name__ == "__main__":
    unittest.main()
