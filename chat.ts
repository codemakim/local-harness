// 채팅 속 모델의 도구. lh chat으로 열면 바로 켜지고, 평소의 Pi에서는 /lh로 켠다.
// 규칙과 저장은 모두 파이썬(plan.py)이 맡고, 여기서는 묻고 전해 주기만 한다.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Text } from "@earendil-works/pi-tui";
import { Type } from "typebox";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { realpathSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const LH = process.env.LH ?? join(dirname(realpathSync(fileURLToPath(import.meta.url))), "lh");   // Pi에는 링크로 들어가 있다
const say = (text: string) => ({ content: [{ type: "text" as const, text }], details: {} });
const strings = (description: string) => Type.Array(Type.String(), { description });

const lh = (cwd: string, name: string, params: unknown = {}) => call(cwd, ["tool", name], params);

function call(cwd: string, words: string[], params: unknown = {}) {
  const result = spawnSync("python3", [LH, ...words], { cwd, input: JSON.stringify(params), encoding: "utf8", timeout: 30000 });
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
  if (process.env.LH) return void addTools(pi, cwd => cwd);

  let on: { root: string; prompt: string; before: { tools: string[]; model: any } } | null = null;
  let busy: (() => boolean) | null = null;
  pi.registerCommand("lh", {
    description: "로컬 하네스 켜고 끄기. /lh 또는 /lh 가계부",
    handler: async (args, ctx) => {
      const name = args.trim();
      if (busy?.()) return ctx.ui.notify("하네스가 일하는 중이에요. 끝난 뒤에 다시 하세요.", "warning");
      if (on && !name) {
        pi.setActiveTools(on.before.tools);
        if (on.before.model) await pi.setModel(on.before.model);
        on = null;
        ctx.ui.setStatus("lh", undefined);
        return ctx.ui.notify("하네스를 껐어요. 평소의 Pi예요.", "info");
      }
      let next: any;
      const open = (folder: string) => { next = JSON.parse(call(ctx.cwd, ["open", folder])); };
      try {
        try { open(name || "."); } catch (error: any) {
          if (name || !error.message.startsWith("만들 프로젝트의 이름")) throw error;   // 여기는 프로젝트 폴더가 아니다. 이름을 묻는다
          const typed = (await ctx.ui.input("프로젝트 이름을 적어 주세요. 있으면 열고, 없으면 새로 만들어요", "예: 가계부"))?.trim();
          if (!typed) return;
          open(typed);
        }
      } catch (error: any) { return ctx.ui.notify(error.message, "error"); }
      const before = on?.before ?? { tools: pi.getActiveTools(), model: ctx.model };
      const model = ctx.modelRegistry.find(next.provider, next.model);
      if (!model || !(await pi.setModel(model))) return ctx.ui.notify(`Pi에서 ${next.model}을(를) 찾지 못했어요. 터미널에서 lh model로 다시 고르세요.`, "error");
      busy ??= addTools(pi, () => on!.root);
      pi.setActiveTools(next.tools);
      on = { root: next.root, prompt: `${next.prompt}\n\n프로젝트 폴더: ${next.root}\n파일은 이 폴더의 것만, 전체 경로로 읽는다.`, before };
      ctx.ui.setStatus("lh", "하네스: " + next.root.split("/").at(-1));
      ctx.ui.notify(`하네스를 켰어요 (${next.model}). 무엇을 만들지 말해 주세요. 끄려면 /lh`, "info");
    },
  });
  pi.on("before_agent_start", event => {
    if (on) event.systemPromptOptions.sections = { ...event.systemPromptOptions.sections, harness: on.prompt };
    else if (event.systemPromptOptions.sections) delete event.systemPromptOptions.sections.harness;
  });
}

// 도구를 등록하고, 지금 일하는 중인지 알려 주는 함수를 돌려준다
function addTools(pi: ExtensionAPI, rootOf: (cwd: string) => string) {
  let worker: ChildProcess | null = null;
  const passes = (name: string, label: string, detail: (args: any) => string, description: string, properties: Parameters<typeof Type.Object>[0]) =>
    pi.registerTool({
      name, label, description, promptSnippet: description, executionMode: "sequential", parameters: Type.Object(properties),
      ...show(label, detail),
      async execute(_id, params, _signal, _update, ctx) { return say(lh(rootOf(ctx.cwd), name, params)); },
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
      const cwd = rootOf(ctx.cwd);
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
  return () => worker !== null;
}
