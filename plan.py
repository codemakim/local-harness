"""계획과 작업 목록. 채팅과 하네스가 모두 여기를 거쳐 읽고 쓴다. 저장하는 곳: 프로젝트의 .harness/"""
import fcntl
import json
import subprocess
from contextlib import contextmanager
from pathlib import Path


class Stop(Exception):
    """사용자나 모델에게 이유를 알리고 멈춘다."""


def git(root, *words):
    result = subprocess.run(["git", *words], cwd=root, capture_output=True, text=True)
    if result.returncode:
        raise Stop(f"git {words[0]} 실패: {result.stderr.strip()[-300:]}")
    return result.stdout


def identity():
    """이름과 메일이 없으면 git에 저장할 수 없다. 일을 다 한 뒤에 막히지 않게 먼저 본다."""
    if subprocess.run(["git", "var", "GIT_COMMITTER_IDENT"], capture_output=True).returncode:
        raise Stop('git에 이름과 메일이 없어요. 한 번만 적어 주세요.\n  git config --global user.name "이름"\n  git config --global user.email "메일"')
    return True


def top(folder):
    """이 폴더가 들어 있는 git 저장소. 없으면 None."""
    result = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=folder, capture_output=True, text=True)
    return None if result.returncode else Path(result.stdout.strip()).resolve()


def ready(root):
    """되돌아갈 저장 지점이 있는 git 저장소인지."""
    return (root / ".git").exists() and not subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=root, capture_output=True).returncode


def inside(root):
    return [p.name for p in root.iterdir() if p.name not in (".DS_Store", ".git")]


def start(root):
    """git 저장소를 만들고 지금 있는 파일을 첫 저장 지점으로 남긴다."""
    if not (root / ".gitignore").exists():
        (root / ".gitignore").write_text("__pycache__/\nnode_modules/\n.DS_Store\n.env\n")
    for words in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "시작"]):
        git(root, *words)


def box(root):
    """.harness 폴더. git에는 올라가지 않게 한다."""
    root = Path(root)
    if not (root / ".git").exists():
        raise Stop("git 저장소가 아니에요. 실패하면 되돌리려고 git을 써요. Pi에서 /lh init을 치면 준비해 줘요.")
    folder = root / ".harness"
    folder.mkdir(exist_ok=True)
    exclude = root / git(root, "rev-parse", "--git-path", "info/exclude").strip()
    text = exclude.read_text() if exclude.exists() else ""
    if "/.harness/" not in text.splitlines():
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(text.rstrip("\n") + "\n/.harness/\n")
    return folder


def read(root):
    path = Path(root) / ".harness/plan.json"
    empty = {"goal": "", "done_when": [], "not_doing": [], "features": [], "tasks": []}
    return {**empty, **json.loads(path.read_text())} if path.exists() else empty


@contextmanager
def change(root):
    """채팅과 하네스가 동시에 고쳐도 서로 지우지 않게 잠그고 고친다."""
    folder = box(root)
    with open(folder / "plan.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read(root)
        yield data
        part = folder / "plan.part"
        part.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        part.replace(folder / "plan.json")


def check_of(test):
    """테스트 파일 이름으로 확인 명령을 정한다. 모델이 명령을 틀릴 일이 없다."""
    if test.endswith(".py"):
        return f"python3 -m unittest {test}"
    if test.endswith(".test.mjs"):
        return f"node --test {test}"
    raise Stop("test는 test_이름.py 또는 이름.test.mjs 여야 한다.")


def save_plan(root, limits, goal, done_when, not_doing, features):
    if not goal.strip() or not done_when:
        raise Stop("목표와 완료 기준이 있어야 한다.")
    if not 1 <= len(features) <= 8 or len(set(features)) != len(features):
        raise Stop("기능은 서로 다른 이름으로 1~8개여야 한다. 많으면 안 만들 것으로 미룬다.")
    with change(root) as data:
        used = {t["feature"] for t in data["tasks"]} - set(features)
        if used:
            raise Stop(f"작업이 딸린 기능은 이름을 바꾸거나 지울 수 없다: {', '.join(used)}")
        data.update(goal=goal, done_when=done_when, not_doing=not_doing, features=features)
    return "적었다."


def add_task(root, limits, feature, title, do, examples, files, test):
    root, problems = Path(root), []
    data = read(root)
    if feature not in data["features"]:
        problems.append(f"feature는 계획에 있는 기능이어야 한다: {', '.join(data['features']) or 'save_plan부터 한다'}")
    if any(t["title"] == title for t in data["tasks"]):
        problems.append("같은 이름의 작업이 이미 있다.")
    if len(title) > 40:
        problems.append("title이 40자를 넘는다. 동작 하나만 남긴다.")
    if len(do) > 400:
        problems.append("do가 400자를 넘는다. 작업이 크다는 뜻이니 둘로 나눈다.")
    if not 1 <= len(files) <= limits["files"]:
        problems.append(f"files는 1~{limits['files']}개여야 한다. 더 필요하면 작업을 나눈다.")
    if not 2 <= len(examples) <= limits["examples"]:
        problems.append(f"examples는 2~{limits['examples']}개여야 한다. 많으면 작업을 나누고, 적으면 틀린 입력의 예시를 더한다.")
    if any(len(e.strip()) < 8 for e in examples):
        problems.append("너무 짧은 예시가 있다. 실제 입력과 나와야 할 결과를 함께 적는다.")
    if test in files:
        problems.append("test는 files에 넣지 않는다.")
    for name in [*files, test]:
        if name.startswith(("/", "~", ".git/", ".harness")) or ".." in Path(name).parts:
            problems.append(f"프로젝트 안의 경로만 쓴다: {name}")
    if (root / test).exists() or any(t["test"] == test for t in data["tasks"]):
        problems.append(f"{test}은 이미 있다. 작업마다 새 테스트 파일을 쓴다.")
    try:
        check = check_of(test)
    except Stop as error:
        problems.append(str(error))
    if problems:
        raise Stop("작업을 넣지 않았다. 고쳐서 다시 넣는다.\n- " + "\n- ".join(problems))
    with change(root) as data:
        data["tasks"].append({"feature": feature, "title": title, "do": do, "examples": examples, "files": files, "test": test, "check": check, "done": False})
        left = sum(not t["done"] for t in data["tasks"])
    return f"넣었다. 남은 작업 {left}개."


def remove_task(root, limits, title):
    with change(root) as data:
        task = next((t for t in data["tasks"] if t["title"] == title), None)
        if not task:
            raise Stop("그런 작업이 없다: " + title)
        if task["done"]:
            raise Stop("끝난 작업은 지울 수 없다.")
        data["tasks"].remove(task)
    return "지웠다."


def show_plan(root, limits=None):
    data = read(root)
    if not data["goal"]:
        return "아직 계획이 없다."
    lines = ["목표: " + data["goal"], "완료 기준: " + " / ".join(data["done_when"]), "안 만들 것: " + (" / ".join(data["not_doing"]) or "없음")]
    for feature in data["features"]:
        lines.append(f"기능: {feature}")
        for t in data["tasks"]:
            if t["feature"] == feature:
                lines.append(f"  - [{'끝남' if t['done'] else '남음'}] {t['title']} ({', '.join(t['files'])}): {t['do']}")
                if not t["done"]:
                    lines += [f"      예시: {e}" for e in t["examples"]]
    return "\n".join(lines)


def summary(root, limits=None):
    """시작하기 전에 사용자에게 보여줄 짧은 목록"""
    left = [t["title"] for t in read(root)["tasks"] if not t["done"]]
    if not left:
        raise Stop("남은 작업이 없다. add_task로 먼저 넣는다.")
    return "\n".join(["이대로 시작할까요?", *(f"  {i}. {title}" for i, title in enumerate(left, 1))])
