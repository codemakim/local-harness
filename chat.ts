// 채팅 속 모델의 도구. 규칙과 저장은 모두 파이썬(plan.py)이 맡고, 여기서는 묻고 전해 주기만 한다.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Text } from "@earendil-works/pi-tui";
import { Type } from "typebox";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";

const LH = process.env.LH ?? "";
const say = (text: string) => ({ content: [{ type: "text" as const, text }], details: {} });
const strings = (description: string) => Type.Array(Type.String(), { description });

function lh(cwd: string, name: string, params: unknown = {}) {
  const result = spawnSync("python3", [LH, "tool", name], { cwd, input: JSON.stringify(params), encoding: "utf8", timeout: 30000 });
  if (result.status !== 0) throw new Error((result.stderr || result.stdout || "도구를 실행하지 못했다.").trim());
  return result.stdout.trim();
}

// 화면에는 도구 이름과 긴 결과 대신 쉬운 말 한두 줄만 보여준다. 모델은 결과 전문을 받는다.
const show = (label: string, detail: (args: any) => string, done: (text: string) => string = () => "") => ({
  renderCall: (args: any, theme: any) => new Text(theme.fg("toolTitle", theme.bold(label)) + " " + (detail(args ?? {}) ?? ""), 0, 0),
  renderResult: (result: any, _options: any, theme: any, context: any) => {
    const text = result.content?.[0]?.text ?? "";
    return new Text(context?.isError ? theme.fg("error", "다시 쓰는 중: " + text) : theme.fg("muted", done(text)), 0, 0);
  },
});

export default function (pi: ExtensionAPI) {
  let worker: ChildProcess | null = null;
  const passes = (name: string, label: string, detail: (args: any) => string, description: string, properties: Parameters<typeof Type.Object>[0]) =>
    pi.registerTool({
      name, label, description, promptSnippet: description, executionMode: "sequential", parameters: Type.Object(properties),
      ...show(label, detail),
      async execute(_id, params, _signal, _update, ctx) { return say(lh(ctx.cwd, name, params)); },
    });

  pi.registerTool({
    name: "ask_user", label: "묻기", promptSnippet: "사용자에게 질문 하나를 하고 고르게 한다", executionMode: "sequential",
    description: "사용자에게 질문 하나를 하고 보기에서 고르게 한다. 추천하는 보기를 맨 앞에 두고 끝에 (추천)을 붙인다. 사용자는 직접 쓸 수도 있다.",
    parameters: Type.Object({ question: Type.String({ description: "쉬운 말로 된 질문 하나" }), options: Type.Array(Type.String(), { minItems: 2, maxItems: 4 }) }),
    ...show("질문", a => a.question, text => text.replace("사용자의 답: ", "→ ")),
    async execute(_id, { question, options }, _signal, _update, ctx) {
      const own = "직접 쓸게요";
      const choice = await ctx.ui.select(question, [...options, own]);
      const answer = choice === own ? await ctx.ui.input(question, "답을 적어 주세요") : choice;
      return say(answer ? `사용자의 답: ${answer}` : "사용자가 답하지 않고 닫았다. 채팅으로 무엇이 궁금한지 묻고 기다린다.");
    },
  });
  passes("save_plan", "계획", a => a.goal, "목표, 완료 기준, 안 만들 것, 기능 목록을 적는다. 다시 부르면 전체를 바꾼다.", {
    goal: Type.String(), done_when: strings("사용자가 눈으로 확인할 수 있는 완료 기준"), not_doing: strings("이번에 안 만들 것"), features: strings("기능 이름. 먼저 만들 것부터"),
  });
  passes("add_task", "작업 추가", a => a.title, "아주 작은 작업 하나를 목록 끝에 넣는다. 크거나 애매하면 이유와 함께 거절된다.", {
    feature: Type.String({ description: "계획에 있는 기능 이름 그대로" }), title: Type.String({ description: "사용자가 읽을 짧은 이름" }),
    do: Type.String({ description: "함수 이름, 받는 것, 돌려주는 것까지 적은 할 일. 이 대화를 못 본 사람도 만들 수 있게" }),
    examples: strings("실제 입력 → 나와야 할 결과"), files: strings("고칠 파일"), test: Type.String({ description: "새 테스트 파일" }),
  });
  passes("remove_task", "작업 빼기", a => a.title, "아직 안 끝난 작업을 목록에서 뺀다.", { title: Type.String() });
  passes("show_plan", "계획 확인", () => "", "지금 계획과 작업 상태를 본다.", {});

  pi.registerTool({
    name: "start_work", label: "시작", promptSnippet: "사용자에게 확인을 받고 남은 작업을 시작한다", executionMode: "sequential",
    description: "사용자에게 확인을 받고 하네스가 남은 작업을 하나씩 구현하게 한다. 끝나거나 막히면 결과가 채팅으로 온다.",
    parameters: Type.Object({ message: Type.String({ description: "사용자에게 보여줄 쉬운 말 두세 문장. 지금까지 무엇이 되는지, 이번에 끝나면 무엇이 더 되는지. 함수나 파일 이름은 쓰지 않는다" }) }),
    ...show("시작", () => "", text => text.startsWith("시작했다") ? "일을 시작했어요." : "시작하지 않았어요."),
    async execute(_id, { message }, _signal, _update, ctx) {
      if (worker) throw new Error("이미 일하고 있다.");
      const cwd = ctx.cwd;
      const yes = "시작해요";
      if ((await ctx.ui.select(message + "\n\n" + lh(cwd, "summary"), [yes, "아직이요. 바꿀 게 있어요"])) !== yes) return say("사용자가 아직 시작하지 말라고 했다. 무엇을 바꿀지 묻는다.");
      worker = spawn("python3", [LH, "run", "."], { cwd, stdio: ["ignore", "pipe", "pipe"] });
      let problem = "";
      worker.stdout?.setEncoding("utf8").on("data", (text: string) => {
        const now = text.split("\n").filter(line => line.startsWith("[")).at(-1);   // 예: [구현] 메모 지우기
        if (now) ctx.ui.setStatus("harness", "하네스 " + now);
      });
      worker.stderr?.setEncoding("utf8").on("data", (text: string) => { problem = (problem + text).slice(-1500); });
      worker.on("close", () => {
        worker = null;
        ctx.ui.setStatus("harness", undefined);
        try {
          const content = lh(cwd, "outcome") + (problem.trim() ? "\n\n멈춘 이유: " + problem.trim() : "");   // 시작도 못 했으면 이유가 여기에만 있다
          pi.sendMessage({ customType: "harness", content, display: false }, { triggerTurn: true, deliverAs: "followUp" });
        } catch { /* 채팅이 이미 닫혔다 */ }
      });
      ctx.ui.setStatus("harness", "하네스가 일하는 중");
      return say("시작했다. 끝나면 결과가 온다. 사용자에게 지금 하는 일이 화면 아래에 나온다고 한 문장으로 알리고 멈춘다.");
    },
  });
  pi.on("session_shutdown", () => { worker?.kill("SIGTERM"); });
}
