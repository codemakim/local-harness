# 로컬 하네스 (lh)

내 컴퓨터에서 도는 AI 모델로 작은 프로그램을 만드는 도구입니다.

로컬 모델은 큰 일을 한 번에 맡기면 자주 틀립니다. 그래서 이렇게 합니다.

1. **채팅으로 쪼갭니다.** 무엇을 만들지 이야기하면 모델이 묻고, 아주 작은 작업으로 나눕니다. 너무 크거나 애매한 작업은 코드가 돌려보냅니다.
2. **테스트를 먼저 씁니다.** 작업마다 새 대화에서, 정해 둔 예시로 테스트를 만들고 나서 구현합니다.
3. **판정은 코드가 합니다.** 모델이 "다 했어요"라고 해도 테스트를 통과한 것만 git에 저장합니다.
4. **막히면 되돌리고 묻습니다.** 두 번 실패하면 그 작업에서 바꾼 것을 되돌리고 멈춥니다.

모델과 로컬 서버는 무엇이든 됩니다. [Pi](https://pi.dev)에 등록되어 있으면 고를 수 있습니다.

## 먼저 알아 두세요

**일하는 동안 모델은 묻지 않고 명령을 실행합니다.** 내 계정으로 할 수 있는 일은 모두 할 수 있고, 프로젝트 폴더 밖의 파일도 고치거나 지울 수 있습니다. 하네스가 되돌리는 것은 프로젝트의 git 파일뿐입니다.

- 중요한 자료가 있는 컴퓨터라면 별도 사용자 계정이나 가상 머신에서 쓰세요. [Pi의 안전 안내](https://pi.dev/docs/latest/security)
- 모델이 실행한 명령은 프로젝트의 `.harness/events.jsonl`에 남습니다.
- 채팅하는 동안에는 파일을 읽기만 합니다. "시작해요"를 고른 뒤부터 명령을 실행합니다.

## 준비물

- 맥, git, 파이썬 3.11 이상, Node.js 22.19 이상
- Pi: `npm install -g @earendil-works/pi-coding-agent`
- Pi에 연결된 로컬 모델. `pi --list-models`에 나오면 됩니다

아직 연결하지 않았다면 `~/.pi/agent/models.json`에 적습니다. Ollama의 예:

```json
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
```

LM Studio, llama.cpp, vLLM, oMLX도 `baseUrl`과 모델 `id`만 바꾸면 됩니다. 도구를 부를 줄 아는 모델이어야 합니다.

## 설치

```sh
git clone https://github.com/codemakim/local-harness ~/local-harness
~/local-harness/lh setup
```

`lh` 명령과 Pi의 `/lh`를 등록하고 준비물을 점검합니다. "확인"이라고 나온 줄은 옆에 적힌 대로 고치면 됩니다.

## 첫 실행

```sh
lh chat 가계부
```

처음 한 번 모델을 고르면 `~/Projects/가계부`가 생기고 채팅이 열립니다. 만들고 싶은 것을 말하면 됩니다.

평소처럼 `pi`를 열고 그 안에서 켤 수도 있습니다. 모델은 `lh model`로 고른 것으로 바뀌고, `/lh`를 다시 치면 평소의 Pi로 돌아옵니다.

```
/lh
```

프로젝트 폴더에서 Pi를 열었으면 그 폴더에서 바로 시작하고, 아니면 이름을 묻습니다. `/lh 가계부`처럼 한 번에 적어도 됩니다.

채팅 전에 모델이 잘 되는지 보려면 연습 작업 3개를 시켜 보세요.

```sh
lh practice
lh run ~/local-harness/practice
```

| 명령 | 하는 일 |
|---|---|
| `lh` | 지금 폴더에서 채팅하기 |
| `lh chat 이름` | 그 프로젝트에서 채팅하기. 없으면 새로 만들기 |
| Pi 안에서 `/lh 이름` | 그 창에서 하네스 켜기. `/lh`만 치면 끄기 |
| `lh run 폴더` | 채팅 없이 남은 작업 시작하기 |
| `lh model` | 모델 다시 고르기 |
| `lh doctor` | 점검하기 |

이미 있는 프로젝트는 git 저장소여야 하고, 시작하기 전에 바꾼 것을 commit해 두어야 합니다.

## 지우기

```sh
lh uninstall
rm -rf ~/local-harness
```

`lh` 명령, Pi의 `/lh`, 고른 모델, `lh chat`의 채팅 기록을 지웁니다. 만든 프로젝트와 Pi는 그대로 둡니다.

## 고쳐 쓰기

- `prompts/` 모델에게 주는 글
- `flow.toml` 순서, 시도 횟수, 작업 크기 제한, Pi를 부르는 명령
- `~/.config/local-harness/config.toml` 고른 모델. `before`에 적은 명령은 일하는 Pi 앞에 붙습니다. 예: `before = ["nice", "-n", "10"]`

시험: `python3 -m unittest discover tests` (모델을 부르지 않습니다)

## 라이선스

[MIT](LICENSE)
