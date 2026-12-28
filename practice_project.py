"""연습 프로젝트: 작은 메모장. 작업 3개와 그 테스트가 들어 있다."""
import json
import shutil
import subprocess

import plan

FILES = {
    ".gitignore": "__pycache__/\n",
    "notes.py": '''"""메모장. 메모는 {"id": 1, "text": "우유 사기"} 모양이고 JSON 파일에 저장한다."""


class Notes:
    def __init__(self, path):
        self.path = path
''',
    "test_add.py": '''import tempfile, unittest
from pathlib import Path
from notes import Notes

class TestAdd(unittest.TestCase):
    def test_saved_to_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.json"
            first = Notes(path)
            self.assertEqual(first.all(), [])
            self.assertEqual(first.add("우유 사기"), 1)
            self.assertEqual(first.add("Call Mom"), 2)
            self.assertEqual(Notes(path).all(), [{"id": 1, "text": "우유 사기"}, {"id": 2, "text": "Call Mom"}])
            self.assertIn("우유", path.read_text(encoding="utf-8"))

    def test_empty_text(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                Notes(Path(folder) / "n.json").add("   ")
''',
    "test_delete.py": '''import tempfile, unittest
from pathlib import Path
from notes import Notes

class TestDelete(unittest.TestCase):
    def test_id_is_never_reused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.json"
            notes = Notes(path)
            notes.add("a"); notes.add("b")
            self.assertTrue(notes.delete(2))
            self.assertFalse(notes.delete(2))
            self.assertEqual(Notes(path).add("c"), 3)
            self.assertEqual([n["id"] for n in Notes(path).all()], [1, 3])
''',
    "test_search.py": '''import tempfile, unittest
from pathlib import Path
from notes import Notes

class TestSearch(unittest.TestCase):
    def test_search(self):
        with tempfile.TemporaryDirectory() as folder:
            notes = Notes(Path(folder) / "notes.json")
            for text in ("Call Mom", "우유 사기", "call the bank"):
                notes.add(text)
            self.assertEqual([n["id"] for n in notes.search("CALL")], [1, 3])
            self.assertEqual([n["id"] for n in notes.search("call mom")], [1])
            self.assertEqual([n["id"] for n in notes.search("bank call")], [3])
            self.assertEqual(notes.search("  "), [])
''',
}


PLAN = {
    "goal": "작은 메모장 만들기",
    "done_when": ["메모를 추가하고, 지우고, 찾을 수 있다"],
    "not_doing": ["화면"],
    "features": ["메모 저장", "메모 찾기"],
    "tasks": [
        {"feature": "메모 저장", "title": "메모 추가하고 저장하기", "test": "test_add.py",
         "do": "Notes에 add(text)와 all()을 만든다. add는 메모를 JSON 파일에 저장하고 새 번호를 돌려준다. 한글은 그대로 읽히게 저장한다.",
         "examples": ["첫 add('우유 사기') → 1", "add('   ') → ValueError"]},
        {"feature": "메모 저장", "title": "메모 지우기", "test": "test_delete.py",
         "do": "Notes에 delete(id)를 만든다. 지웠으면 True, 없는 번호면 False. 한 번 쓴 번호는 지운 뒤에도, 프로그램을 다시 켜도 다시 쓰지 않는다.",
         "examples": ["1, 2번을 만들고 delete(2) → True", "다시 delete(2) → False", "그다음 add('c') → 3"]},
        {"feature": "메모 찾기", "title": "메모 찾기", "test": "test_search.py",
         "do": "Notes에 search(query)를 만든다. 띄어 쓴 단어가 순서와 상관없이 모두 들어 있는 메모를 돌려준다. 대소문자는 가리지 않는다.",
         "examples": ["'call the bank'가 있을 때 search('bank call') → 그 메모", "search('  ') → []"]},
    ],
}


def make(folder):
    if folder.exists():
        shutil.rmtree(folder)   # 연습용이라 새로 만든다. practice/ 폴더만 지운다
    folder.mkdir()
    for name, text in FILES.items():
        (folder / name).write_text(text, encoding="utf-8")
    for words in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "연습 시작"]):
        subprocess.run(["git", *words], cwd=folder, check=True)
    with plan.change(folder) as data:
        data.update(PLAN, tasks=[{**t, "files": ["notes.py"], "check": plan.check_of(t["test"]), "done": False} for t in PLAN["tasks"]])
    return folder
