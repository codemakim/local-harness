"""이 컴퓨터의 개인 설정. 어떤 모델을 쓸지 고르고 저장소 밖에 적어 둔다."""
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from plan import Stop

FOLDER = Path.home() / ".config/local-harness"   # 하네스가 저장소 밖에 만드는 것은 이 폴더와 install.py의 링크뿐이다
PI = Path(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi/agent").expanduser()   # 평소에 쓰는 Pi의 설정 폴더
FILE = FOLDER / "config.toml"

NO_PI = "Pi가 없어요. 먼저 설치하세요: npm install -g @earendil-works/pi-coding-agent"
NO_MODEL = """Pi에 등록된 모델이 없어요. 쓰는 로컬 서버를 ~/.pi/agent/models.json에 적고 다시 실행하세요.
예: Ollama에서 qwen2.5-coder:7b를 쓸 때

{
  "providers": {
    "ollama": {
      "baseUrl": "http://localhost:11434/v1",
      "api": "openai-completions",
      "apiKey": "ollama",
      "models": [{ "id": "qwen2.5-coder:7b" }]
    }
  }
}

LM Studio, llama.cpp, vLLM, oMLX도 같아요. baseUrl과 모델 id만 바꾸면 돼요.
확인: pi --list-models"""


def models():
    """Pi에 등록된 모델 [(provider, model)]. 일할 때처럼 확장은 끄고 묻는다."""
    if not shutil.which("pi"):
        raise Stop(NO_PI)
    result = subprocess.run(["pi", "--no-extensions", "--list-models"], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if result.returncode:
        raise Stop("Pi가 모델 목록을 주지 않아요: " + (result.stderr or result.stdout).strip()[-500:])
    return parse(result.stdout)


def parse(table):
    lines = table.splitlines()
    head = next((i for i, line in enumerate(lines) if line.split()[:3] == ["provider", "model", "context"]), None)
    if head is None:   # 등록된 모델이 없으면 표 대신 안내 글이 나온다
        return []
    return [tuple(line.split()[:2]) for line in lines[head + 1:] if len(line.split()) > 2]


def read():
    if not FILE.exists():
        return None
    try:
        mine = tomllib.loads(FILE.read_text())
        return {"provider": mine["provider"], "model": mine["model"], "before": mine.get("before", [])}
    except (tomllib.TOMLDecodeError, KeyError) as error:
        raise Stop(f"{FILE}을 읽을 수 없어요 ({error}). 고치거나, 지우고 다시 고르세요.")


def load():
    """고른 모델. 아직 안 골랐으면 지금 묻는다."""
    if not shutil.which("pi"):
        raise Stop(NO_PI)
    return read() or choose()


def choose():
    found = models()
    if not found:
        raise Stop(NO_MODEL)
    if not sys.stdin.isatty():
        raise Stop("아직 모델을 고르지 않았어요. 터미널에서 lh model을 실행하세요.")
    old = read() or {"before": []}
    print("어떤 모델을 쓸까요?")
    for i, (provider, model) in enumerate(found, 1):
        print(f"  {i}. {model} ({provider})")
    while True:
        try:
            answer = input(f"번호 (1~{len(found)}): ").strip()
        except EOFError:
            raise Stop("고르지 않았어요.")
        if answer.isdecimal() and 1 <= int(answer) <= len(found):
            break
    provider, model = found[int(answer) - 1]
    mine = {"provider": provider, "model": model, "before": old["before"]}
    write(mine)
    print(f"{model}을(를) 써요. 바꾸려면 lh model")
    return mine


def write(mine):
    FOLDER.mkdir(parents=True, exist_ok=True)
    quote = lambda value: json.dumps(value, ensure_ascii=False)   # 이 정도 글자와 목록은 JSON과 TOML의 모양이 같다
    FILE.write_text(f"""# lh model로 다시 고를 수 있다
provider = {quote(mine["provider"])}
model = {quote(mine["model"])}
# 일하는 Pi 앞에 붙일 명령. 샌드박스나 순서를 기다리는 도구를 쓸 때만 적는다
before = {quote(mine["before"])}
""")
