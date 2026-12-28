"""빈 컴퓨터를 흉내 낸 홈 폴더와 가짜 Pi로 lh를 처음부터 끝까지 써 본다. 모델은 부르지 않는다."""
import json
import os
import pty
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
        self.table, self.called = tools / "table", tools / "called"
        self.table.write_text(TABLE)
        pi = tools / "pi"
        pi.write_text(f'#!/bin/sh\ncase "$*" in *--list-models*) cat "{self.table}";; *) printf "%s\\n" "$PWD" "$@" > "{self.called}";; esac\n')
        pi.chmod(0o755)
        self.env = {"HOME": str(self.home), "PATH": f"{self.home}/.local/bin:{tools}:{os.environ['PATH']}",
                    "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@b"}
        self.config = self.home / ".config/local-harness/config.toml"

    def lh(self, *words, typed=None, **env):
        """typed가 있으면 사람이 터미널에서 치는 것처럼 한다."""
        options = dict(cwd=self.home, env={**self.env, **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30)
        if typed is None:
            return subprocess.run([sys.executable, LH, *words], stdin=subprocess.DEVNULL, **options).stdout
        ours, theirs = pty.openpty()
        try:
            os.write(ours, typed.encode())
            return subprocess.run([sys.executable, LH, *words], stdin=theirs, **options).stdout
        finally:
            os.close(ours); os.close(theirs)

    def everything(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*") if not p.is_dir() or p.is_symlink())

    def test_install_use_uninstall(self):
        self.assertIn("등록했어요", self.lh("setup"))
        self.assertNotIn("등록했어요", self.lh("setup"))
        self.assertNotIn("확인  ", self.lh("doctor"))
        self.assertTrue((self.home / ".pi/agent/extensions/lh.ts").resolve().samefile(LH.parent / "chat.ts"))
        self.lh("chat", "가계부", typed="9\n2\n")   # 없는 번호는 다시 묻는다
        project = self.home / "Projects/가계부"
        words = self.called.read_text().splitlines()
        self.assertEqual(words[0], str(project))
        self.assertIn("org/big-model", words)
        self.assertEqual(tomllib.loads(self.config.read_text())["provider"], "lmstudio")
        self.lh("chat", "가계부")   # 두 번째부터는 묻지 않는다
        self.assertIn("정상  고른 모델: org/big-model", self.lh("doctor"))
        self.assertIn("지웠어요", self.lh("uninstall"))
        self.assertEqual([p for p in self.everything() if not p.startswith("Projects/")], [])
        self.assertTrue((project / ".git").exists())

    def test_open_from_pi(self):
        self.assertIn("lh model", self.lh("open", "가계부"))   # 아직 모델을 고르지 않았다
        self.lh("model", typed="1\n")
        got = json.loads(self.lh("open", "가계부"))
        self.assertEqual((got["root"], got["model"]), (str(self.home / "Projects/가계부"), "qwen2.5-coder:7b"))
        self.assertIn("start_work", got["tools"])
        self.assertNotIn("bash", got["tools"])
        self.assertIn("아직 계획이 없다", got["prompt"])

    def test_choose_again_keeps_before(self):
        self.lh("model", typed="1\n")
        self.config.write_text(self.config.read_text().replace("before = []", 'before = ["nice", "-n5"]'))
        self.lh("model", typed="2\n")
        mine = tomllib.loads(self.config.read_text())
        self.assertEqual((mine["model"], mine["before"]), ("org/big-model", ["nice", "-n5"]))

    def test_no_model_explains_and_makes_nothing(self):
        self.table.write_text("No models available. Use /login to log into a provider\n  /docs/models.md\n")
        self.assertIn("models.json", self.lh("chat", "가계부", typed="1\n"))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_options_are_not_project_names(self):
        for words in (["chat", "--h"], ["--help"], ["run", "-x"]):
            self.assertIn("lh chat 이름", self.lh(*words))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_folder_with_only_ds_store_is_empty(self):
        project = self.home / "Projects/새것"
        project.mkdir(parents=True)
        (project / ".DS_Store").write_text("")
        self.lh("chat", "새것", typed="1\n")
        self.assertTrue((project / ".git").exists() and self.called.exists())

    def test_asks_for_git_name_first(self):
        text = self.lh("chat", "가계부", typed="1\n", GIT_COMMITTER_NAME="", GIT_AUTHOR_NAME="")
        self.assertIn("user.name", text)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_other_lh_is_kept(self):
        other = self.home / ".local/bin/lh"
        other.parent.mkdir(parents=True)
        other.write_text("남의 것")
        self.assertIn("다른 파일", self.lh("setup"))
        self.lh("uninstall")
        self.assertEqual(other.read_text(), "남의 것")


if __name__ == "__main__":
    unittest.main()
