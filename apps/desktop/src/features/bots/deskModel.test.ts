import { expect, it } from "vitest";
import type { AgentInboxItem, BotView, WorkbenchBot } from "../../api/types";
import { deskModel } from "./deskModel";

const bot = { id: "owner", home_session_id: "home", canvas_id: "desk" } as WorkbenchBot;
const view = {
  canvas_id: "desk",
  tasks: [1, 2].map((number) => ({
    number,
    bot_id: bot.id,
    kind: "plan",
    source_id: "plan" + number,
    session_ids: ["s" + number],
    status: "running",
  })),
} as BotView;
const question: AgentInboxItem = {
  kind: "question",
  canvas_id: "desk",
  session_id: "s2",
  run_id: "r",
  question_id: "q",
  call_id: "c",
  questions: [],
};

it("keeps legacy plans in history without counting old running states as active", () => {
  const model = deskModel(view, bot, {}, {}, [], true);
  expect(model.tasks.map(model.group)).toEqual(["closed", "closed"]);
  expect(model.count(bot)).toBe("暂无活动");
});

it("retains prior failures for history without projecting them onto the new attempt", () => {
  const task = { ...view.tasks[0], kind: "task", attempts: [
    {attempt_id: "old", item_key: "b", current: false, status: "failed"},
    {attempt_id: "new", item_key: "b", current: true, status: "awaiting_verification"},
    {attempt_id: "removed", item_key: "c", current: false, status: "failed"},
  ] } as BotView["tasks"][number];
  const review = deskModel({ ...view, tasks: [task] }, bot, {}, {}, [], true);
  expect(review.tasks[0].status).toBe("awaiting_verification");
  expect(review.matchesState(review.tasks[0], "failed")).toBe(false);
  expect(review.tasks[0].attempts).toHaveLength(3);
  const done = deskModel({ ...view, tasks: [{...task, status: "completed"}] }, bot, {}, {s1: "old"}, [], true);
  expect(done.tasks[0].status).toBe("completed");
  expect(done.group(done.tasks[0])).toBe("closed");
});

it("routes identical prompts by current attempt, never by a stale or shared session", () => {
  const worker = { ...view.tasks[0], kind: "task", source_id: "task", session_ids: ["shared"], attempts: [
    {attempt_id:"old", current:false, run_id:"r0"},
    {attempt_id:"a", current:true, title:"Alpha", run_id:"r1"},
    {attempt_id:"b", current:true, title:"Beta", run_id:"r2"},
  ] } as BotView["tasks"][number];
  const other = { ...worker, number: 2, source_id:"other", bot_id:"other-bot", attempts:[] };
  const prompts = ["old","a","b"].map((attempt_id, i): [string, AgentInboxItem] => ["r" + i + ":q", {
    ...question, task_id:"task", attempt_id, session_id:"shared", run_id:"r" + i,
  }]);
  const read = deskModel({...view, tasks:[worker, other]}, bot, {}, {},
    [...prompts, prompts[2], ["foreign", {...question, canvas_id:"other", task_id:"task"}]], true);
  expect(read.waiting.map(row => row.attempt?.title)).toEqual(["Alpha", "Beta"]);
  expect(read.pending(other)).toHaveLength(0);
  expect(read.count(bot)).toBe("2 待处理 · 1 进行中");
  expect(read.forBot({...bot, id:"other-bot"})).toHaveLength(0);
  const done = deskModel({...view, tasks:[{...worker, status:"completed"}]}, bot, {}, {}, prompts, true);
  expect(done.waiting).toHaveLength(0);
  expect(done.tasks[0].status).toBe("completed");
});
