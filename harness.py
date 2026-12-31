"""로컬 모델용 코딩 하네스. 순서는 flow.toml이 정하고, 여기에는 칸마다 하는 일만 있다."""
import ast
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import tomllib
from pathlib import Path

import plan
from plan import Stop, git

HOME = Path(__file__).resolve().parent
CONFIG = Path.home() / ".config/local-harness/config.toml"   # 개인 설정. 없어도 된다


def load_flow(path=HOME / "flow.toml"):
    flow = tomllib.loads(Path(path).read_text())
    for name, stage in flow["stages"].items():
        if name not in STEPS:
            raise Stop(f"flow.toml의 '{name}' 칸이 할 일이 harness.py에 없어요.")
        for edge in stage["next"]:
            if edge["to"] != "end" and edge["to"] not in flow["stages"]:
                raise Stop(f"flow.toml의 '{name}' 칸이 없는 칸 '{edge['to']}'(으)로 가요.")
    return flow


def before():
    """일하는 Pi 앞에 붙일 명령. 샌드박스나 차례를 기다리는 도구를 쓰는 사람만 적는다."""
    try:
        return tomllib.loads(CONFIG.read_text()).get("before", []) if CONFIG.exists() else []
    except tomllib.TOMLDecodeError as error:
        raise Stop(f"{CONFIG}을 읽을 수 없어요: {error}")


def command(parts, model, prompt):
    """flow.toml의 Pi 명령을 채운다. model은 (provider, 모델 id)이고, 비었으면 Pi의 기본 모델을 쓴다."""
    values = {"{prompt}": [prompt], "{model}": ["--provider", model[0], "--model", model[1]] if model else []}
    return [word for part in parts for word in values.get(part, [part])]


def changed(root):
    rows = git(root, "status", "--porcelain", "--no-renames", "-uall", "-z").split("\0")
    return [row[3:] for row in rows if row]


class Run:
    def __init__(self, root, flow, model=(), before=()):
        self.root, self.flow, self.model, self.before = Path(root).resolve(), flow, model, before
        plan.identity()
        self.box = plan.box(self.root)
        if changed(self.root):
            raise Stop("저장하지 않은 변경이 있어요. 먼저 commit 하세요. 실패하면 되돌리기 때문에 섞이면 안 돼요.")
        self.task = None
        self.next_task()

    def next_task(self):
        """아직 안 끝난 첫 작업. 일하는 동안 채팅에서 더한 작업도 여기서 잡힌다."""
        tasks = plan.read(self.root)["tasks"]
        self.finished = [t for t in tasks if t["done"]]
        self.task = next((t for t in tasks if not t["done"]), None)
        self.tries, self.error, self.test = 0, "", None

    def log(self, kind, **data):
        with open(self.box / "events.jsonl", "a") as file:
            file.write(json.dumps({"at": time.time(), "kind": kind, **data}, ensure_ascii=False) + "\n")

    def start(self):
        with open(self.box / "run.lock", "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Stop("이 프로젝트에서 이미 일하고 있어요.")
            return self.work()

    def work(self):
        if not self.task:
            raise Stop("남은 작업이 없어요.")
        self.log("start", pid=os.getpid())
        name, status = next(iter(self.flow["stages"])), "error"
        try:
            while name != "end":
                stage, began, title = self.flow["stages"][name], time.time(), self.task["title"]
                self.log("stage", stage=name, task=title, tries=self.tries + (name == "build"))
                print(f"[{stage['title']}] {title}", flush=True)
                outcome, detail = STEPS[name](self)
                self.log("result", stage=name, task=title, outcome=outcome, detail=detail, seconds=round(time.time() - began, 1))
                if detail:
                    print("  " + detail.strip().splitlines()[-1], flush=True)
                if not stage["next"]:
                    status = "needs_me"
                    return status
                name = next((e["to"] for e in stage["next"] if e["when"] == outcome), None)
                if name is None:
                    raise Stop(f"flow.toml에 '{stage['title']}' 칸의 '{outcome}' 다음 길이 없어요.")
            status = "finished"
            return status
        except BaseException as error:
            self.undo()
            self.log("problem", detail=str(error) or "중간에 멈췄어요.")
            raise
        finally:
            self.log("end", status=status)

    def undo(self):
        """마지막 저장 지점으로 되돌린다. 버린 코드는 .harness/에 남긴다."""
        names = changed(self.root)
        if not names:
            return None
        patch = self.keep(names)
        git(self.root, "reset", "--hard", "-q")
        return patch

    def keep(self, names):
        """버리기 전에 patch로 남긴다. 일하는 동안 사용자가 고친 것이 섞여 있을 수 있다."""
        git(self.root, "add", "-A")   # 이름을 적으면 모델이 git rm 한 파일에서 오류가 난다
        diff = subprocess.run(["git", "diff", "--cached", "--binary", "HEAD", "--", *names], cwd=self.root, capture_output=True, check=True).stdout
        base, count = f"버린코드-{time.strftime('%m%d-%H%M%S')}", 1
        patch = self.box / f"{base}.patch"
        while patch.exists():   # 같은 초에 또 버려도 앞의 것을 덮지 않는다
            count += 1
            patch = self.box / f"{base}-{count}.patch"
        patch.write_bytes(diff)
        self.log("discard", patch=patch.name, files=names)
        return patch


# ── 칸마다 하는 일. (결과, 설명)을 돌려준다 ──────────────────
def test(run):
    task, path = run.task, run.root / run.task["test"]
    if path.exists():
        run.test = path.read_bytes()
        return "done", "이미 있는 테스트를 써요."
    error = ""
    for _ in range(run.flow["limits"]["tries"]):
        late, problems = call(run, "test", error), []
        outside = restore(run, [f for f in changed(run.root) if f != task["test"]])
        if outside:
            problems.append("테스트 파일이 아닌 것을 바꿔서 되돌렸다: " + ", ".join(outside))
        if not path.exists():
            problems.append(f"{task['test']} 파일이 없다.")
        else:
            wrong = syntax(run.root, task["test"])
            ok, output = (False, "") if wrong else check_clean(run, task["check"])
            missing = stray_import(output, task["files"])
            if wrong:
                problems.append("테스트 파일의 문법이 틀렸다.\n" + wrong)
            elif not asserts(path):
                problems.append("테스트가 아무것도 확인하지 않는다. 예시의 결과를 assert로 확인한다.")
            elif ok is None:
                problems.append("테스트가 끝나지 않는다. " + output)
            elif missing:
                problems.append(f"구현할 파일이 아닌 '{missing}'을(를) 찾지 못해서 실패한다. import할 이름과 경로를 고친다. 구현할 파일: {', '.join(task['files'])}")
            elif ok:
                problems.append("구현이 없는데 테스트가 통과한다. 예시를 실제로 확인하지 않는다는 뜻이다.")
        if not problems:
            run.test = path.read_bytes()
            return "done", ""
        error = "\n".join([*problems, late])
    run.error = error
    return "give_up", error


def syntax(root, name):
    command = ["python3", "-c", "import ast,sys;ast.parse(open(sys.argv[1],encoding='utf-8').read())", name] if name.endswith(".py") else ["node", "--check", name]
    result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=30)
    return result.stderr.strip()[-800:] if result.returncode else ""


def asserts(path):
    """결과를 확인하는 곳이 한 군데라도 있는지. 없으면 구현이 틀려도 통과한다."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix == ".py":
        nodes = list(ast.walk(ast.parse(text)))
        calls = [getattr(n.func, "attr", getattr(n.func, "id", "")) for n in nodes if isinstance(n, ast.Call)]
        return any(isinstance(n, ast.Assert) for n in nodes) or any(name.startswith("assert") or name == "fail" for name in calls)
    names, load = {"assert"}, r"""import\s+([^;'"]+?)\s+from\s+['"](?:node:)?assert(?:/strict)?['"]"""
    for found in re.findall(load, text):   # import { equal as same } from "node:assert"이면 same을 찾는다
        names |= set(re.findall(r"[\w$]+", re.sub(r"[\w$*]+\s+as\s+", "", found)))
    return any(re.search(rf"(?<![\w$]){re.escape(name)}\s*[.(]", re.sub(load, "", text)) for name in names)


def stray_import(output, files):
    """못 찾은 모듈이 앞으로 구현할 파일이 아니면 그 이름. 구현할 파일을 못 찾는 것은 정상이다."""
    parts = {part for f in files for part in Path(f).with_suffix("").parts}
    for name in re.findall(r"ModuleNotFoundError: No module named '([^']+)'", output):
        if not set(name.split(".")) <= parts:
            return name
    for kind, name in re.findall(r"Cannot find (module|package) '([^']+)' imported from", output):
        if kind == "package" or not any(name.endswith("/" + f) for f in files):
            return name
    return ""


def check(root, command):
    """(통과했는지, 출력). 시간이 넘으면 통과 자리가 None이다."""
    try:
        result = subprocess.run(command, shell=True, cwd=root, env=ENV, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=CHECK_SECONDS)
        return result.returncode == 0, (result.stdout + result.stderr).strip()[-2500:]
    except subprocess.TimeoutExpired:
        return None, f"{CHECK_SECONDS}초 안에 끝나지 않았다."


def check_clean(run, command):
    """확인 명령을 돌리고, 그동안 새로 바뀐 파일은 되돌린다. 두면 구현하는 모델이 바꾼 것으로 보인다."""
    before = set(changed(run.root))
    result = check(run.root, command)
    restore(run, [f for f in changed(run.root) if f not in before])
    return result


def restore(run, names):
    """마지막 저장 지점의 내용으로 되돌린다. 없던 파일은 지운다."""
    if names:
        run.keep(names)
        git(run.root, "restore", "--source=HEAD", "--staged", "--worktree", "--", *names)
    return names


def build(run):
    run.tries += 1
    return "done", call(run, "build", run.error)


def call(run, name, error):
    """prompts/<name>.md를 채워 새 대화로 모델을 부른다. 시간이 넘어 멈췄으면 그 말을 돌려준다."""
    task, prompt = run.task, (HOME / f"prompts/{name}.md").read_text()
    values = {"do": task["do"], "examples": "\n".join("- " + e for e in task["examples"]), "files": ", ".join(task["files"]), "test": task["test"], "check": task["check"],
              "error": f"\n지난번에 이런 이유로 실패했다. 이것부터 고친다.\n{error}" if error else ""}
    prompt = re.sub(r"\{(\w+)\}", lambda found: values.get(found[1], found[0]), prompt)
    words = [*run.before, *command(run.flow["pi"]["work"], run.model, prompt)]
    head = git(run.root, "rev-parse", "HEAD").strip()
    limits, failed, late, started = run.flow["limits"], "", threading.Event(), False
    with open(run.box / "stderr.txt", "w+") as errors:
        with subprocess.Popen(words, cwd=run.root, env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=errors, text=True, errors="replace", start_new_session=True) as child:
            def limit(minutes):
                timer = threading.Timer(minutes * 60, lambda: (late.set(), kill(child)))
                timer.daemon = True
                timer.start()
                return timer

            timer = limit(limits["start_minutes"])
            try:
                for line in child.stdout:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if not started:   # before의 명령이 기다린 시간은 빼고, Pi가 시작한 때부터 다시 잰다
                        started = True
                        timer.cancel()
                        timer = limit(limits["minutes"])
                    if event.get("type") == "tool_execution_start":
                        args = event.get("args") or {}
                        run.log("tool", name=event.get("toolName"), target=str(args.get("path") or args.get("command") or "")[:200])
                    if event.get("type") == "turn_end":
                        message = event.get("message") or {}
                        failed = message.get("errorMessage", "알 수 없는 오류") if message.get("stopReason") == "error" else ""
                code = child.wait()
            finally:
                timer.cancel()
                kill(child)
        errors.seek(0)
        noise = errors.read().strip()[-300:]
    if git(run.root, "rev-parse", "HEAD").strip() != head:
        git(run.root, "reset", "--soft", head)   # 말을 안 듣고 commit 했으면 푼다
    if late.is_set() and not started:
        raise Stop(f"{limits['start_minutes']}분을 기다려도 Pi가 시작하지 않아서 멈췄어요. 기다리는 시간은 flow.toml의 start_minutes예요.")
    if late.is_set():
        return f"{limits['minutes']}분이 지나서 멈췄어요."
    if failed or code:
        raise Stop(f"모델({run.model[1] if run.model else 'Pi의 기본 모델'})이 일을 마치지 못했어요: {failed or noise or code}\n로컬 서버가 켜져 있는지 보고, 모델을 바꾸려면 Pi에서 /model을 치세요.")
    return ""


# 빨리 고치고 바로 테스트하면 파이썬이 고치기 전의 캐시를 쓸 수 있어서 캐시를 끈다
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
CHECK_SECONDS = 120   # 확인 명령 하나에 주는 시간


def kill(child):
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def judge(run):
    task, problems = run.task, []
    files, path = changed(run.root), run.root / task["test"]
    outside = restore(run, [f for f in files if f not in task["files"] and f != task["test"]])
    if outside:
        problems.append("고치면 안 되는 파일을 바꿔서 되돌렸다: " + ", ".join(outside))
    if not path.exists() or path.read_bytes() != run.test:
        if task["test"] in files:
            run.keep([task["test"]])
        path.write_bytes(run.test)
        problems.append("테스트 파일을 고쳐서 되돌렸다.")
    if not set(files) & set(task["files"]):
        problems.append("고칠 파일이 하나도 안 바뀌었다.")
    ok, output = check_clean(run, task["check"])
    if not ok:
        problems.append("확인 명령이 실패했다.\n" + output)
    for old in run.finished if ok else []:   # 새 코드가 앞에서 끝낸 것을 망가뜨리지 않았는지
        ok, output = check_clean(run, old["check"])
        if not ok:
            problems.append(f"앞에서 끝낸 '{old['title']}'이(가) 망가졌다. ({old['check']})\n" + output)
            break
    if not problems:
        return "pass", ""
    run.error = "\n".join(problems)
    return ("fail" if run.tries < run.flow["limits"]["tries"] else "give_up"), run.error


def save(run):
    task = run.task
    git(run.root, "add", "-A", "--", *[f for f in changed(run.root) if f in [*task["files"], task["test"]]])
    git(run.root, "commit", "-q", "-m", task["title"])
    run.undo()   # 그사이 바뀐 다른 파일은 버린다
    with plan.change(run.root) as data:
        for t in data["tasks"]:
            t["done"] = t["done"] or t["title"] == task["title"]
    run.next_task()
    return ("more" if run.task else "finished"), ""


def ask(run):
    patch = run.undo()
    return "stop", f"되돌렸어요. 버린 코드: {patch.name if patch else '없음'}"


STEPS = {"test": test, "build": build, "judge": judge, "save": save, "ask": ask}


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def events(root):
    path, out = Path(root) / ".harness/events.jsonl", []
    for line in path.read_text().splitlines() if path.exists() else []:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass   # 지금 쓰는 중인 마지막 줄
    return out


def last_run(root):
    """마지막 실행의 기록과, 아직 일하고 있는지."""
    all_ = events(root)
    begin = max((i for i, e in enumerate(all_) if e["kind"] == "start"), default=len(all_))
    now = all_[begin:]
    return now, bool(now) and now[-1]["kind"] != "end" and alive(now[0]["pid"])


def outcome(root):
    """끝난 뒤 채팅에 알려 줄 말."""
    now, busy = last_run(root)
    if busy or not now:
        return "일하는 중이다." if busy else "아직 시작한 적이 없다."
    done = [e["task"] for e in now if e["kind"] == "result" and e["stage"] == "save"]
    lines = ["하네스 결과", f"이번에 끝낸 작업: {', '.join(done) or '없음'}"]
    if now[-1]["status"] == "finished":
        lines.append("남은 작업이 없다.")
    else:
        reason = next((e["detail"] for e in reversed(now) if e["kind"] == "problem" or e.get("outcome") == "give_up"), "알 수 없음")
        stuck = next((e["task"] for e in reversed(now) if e["kind"] == "stage"), "")
        lines.append(f"막힌 작업: {stuck}\n이유: {reason[-1500:]}")
    return "\n".join([*lines, "", plan.show_plan(root)])
