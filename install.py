"""lh 명령과 Pi의 /lh를 등록하고, 점검하고, 지운다. 다른 프로그램은 설치하지도 지우지도 않는다."""
import os
import shutil
import subprocess
from pathlib import Path

import harness
import plan
from plan import Stop

PI = Path(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi/agent").expanduser()
LINKS = {   # 무엇: (놓을 곳, 저장소의 파일)
    "lh 명령": (Path.home() / ".local/bin/lh", harness.HOME / "lh"),
    "Pi의 /lh": (PI / "extensions/lh.ts", harness.HOME / "chat.ts"),
}


def has_model():
    """등록된 모델이 있으면 표가, 없으면 안내 글이 나온다. 일할 때처럼 확장은 끄고 묻는다."""
    if not shutil.which("pi"):
        return False
    table = subprocess.run(["pi", "--no-extensions", "--list-models"], stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout
    return any(line.split()[:2] == ["provider", "model"] for line in table.splitlines())


def linked(name):
    link, target = LINKS[name]
    return link.is_symlink() and link.resolve() == target


def setup():
    lines = []
    for name, (link, target) in LINKS.items():
        if linked(name):
            continue
        ours = link.is_symlink() and (not link.exists() or (link.resolve().parent / "harness.py").exists())   # 끊긴 링크나 다른 곳에 받은 하네스
        if link.exists() and not ours:
            raise Stop(f"{link}에 다른 파일이 있어요. 먼저 확인하세요.")
        link.parent.mkdir(parents=True, exist_ok=True)
        link.unlink(missing_ok=True)
        link.symlink_to(target)
        lines.append(f"등록했어요: {name}")
    return [*lines, *doctor(), "", "'확인'이 있으면 그것부터 고치세요. 없으면 프로젝트 폴더에서 pi를 새로 열고 /lh를 치세요."]


def doctor():
    def works(check):
        try:
            return check()
        except Stop:
            return False
    checks = [
        (shutil.which("lh"), "lh 명령", """터미널에서 실행하고 새 창 열기: echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc"""),
        (works(plan.identity), "git 이름과 메일", 'git config --global user.name "이름" 그리고 git config --global user.email "메일"'),
        (shutil.which("pi"), "Pi", "npm install -g @earendil-works/pi-coding-agent"),
        (linked("Pi의 /lh"), "Pi의 /lh", f"{harness.HOME / 'lh'} setup"),
        (works(has_model), "Pi에 등록된 모델", "README의 준비물을 보고 ~/.pi/agent/models.json에 적기"),
    ]
    return [f"{'정상' if ok else '확인'}  {name}" + ("" if ok else f" → {fix}") for ok, name, fix in checks]


def uninstall():
    lines = []
    for name, (link, _target) in LINKS.items():
        if linked(name):
            link.unlink()
            lines.append(f"지웠어요: {link}")
    if harness.CONFIG.parent.exists():
        shutil.rmtree(harness.CONFIG.parent)
        lines.append(f"지웠어요: {harness.CONFIG.parent} (개인 설정)")
    return [*(lines or ["지울 것이 없어요."]), "",
            f"마지막으로 이 폴더를 지우면 끝이에요: {harness.HOME}",
            "만든 프로젝트와 Pi는 그대로 있어요. 프로젝트 안의 .harness 폴더는 계획과 기록이라 지워도 돼요."]
