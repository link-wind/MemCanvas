import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MemCanvasApiClient } from "../../api/client";
import type { BotOffer, BotTemplate, BotView, WorkbenchBot } from "../../api/types";
import { useWorkspaceStore as store } from "../../stores/useWorkspaceStore";
import { BotOfferActions, BotOfferCard, stripBotOffer } from "./BotOfferCard";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useAgentThreadsStore } from "../../stores/useAgentThreadsStore";
import { useBotHome } from "./useBotHome";
import { DeskDialog } from "./DeskDialog";

const bot: WorkbenchBot = {
  id: "b", home_session_id: "s", canvas_id: "c", name: "Scout", role: "", archived: 0, coordinator: 1,
};
const offer: BotOffer = { name: "Luna", template_key: "reviewer", default_agent: "codex" };
const template: BotTemplate = {
  template_key: "reviewer", label_zh: "代码审查", label_en: "Reviewer", role: "核对变更",
  soul_markdown: "按严重度排序", safety_boundaries: ["只读", "保留现场"], recommended_permission: "read-only",
};
const button = (name: string) => screen.getByRole("button", { name });
const key = "mc:bot-offer:c:r";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  useCanvasStore.setState(useCanvasStore.getInitialState(), true);
  localStorage.clear();
  store.setState(store.getInitialState(), true);
});

function proposal(request: () => Promise<BotView | undefined>) {
  return render(
    <BotOfferActions.Provider value={{ request, writable: true }}>
      <BotOfferCard offer={offer} canvasId="c" runId="r" zh />
    </BotOfferActions.Provider>,
  );
}

it("keeps proposals inert until a successful create selects the returned bot", async () => {
  const view: BotView = {
    workspace_id: "w", bot_id: bot.id, canvas_id: "c", bots: [bot], writable: true, tasks: [],
    watermark: 1, before: null, timeline: [],
  };
  const botHome = vi.fn().mockResolvedValueOnce(view)
    .mockRejectedValueOnce(new Error("retry"))
    .mockResolvedValueOnce({ ...view, bot_id: "new", bots: [bot, { ...bot, id: "new", name: "Luna" }] });
  vi.spyOn(useAgentThreadsStore.getState(), "loadSessions").mockResolvedValue(undefined);
  useCanvasStore.setState({ activeCanvasId: "c" });
  store.setState({ client: { botHome } as unknown as MemCanvasApiClient, pushToast: vi.fn() });
  function Home() {
    const { view: current, request } = useBotHome("c", "/workspace");
    return current && <BotOfferActions.Provider value={{ request, writable: true }}>
      <output>{current.bot_id}</output>
      <BotOfferCard offer={offer} canvasId="c" runId="r" zh />
    </BotOfferActions.Provider>;
  }
  render(<Home />);
  await screen.findByText("b");
  expect(botHome).toHaveBeenCalledTimes(1);
  fireEvent.click(button("创建并切换"));
  await waitFor(() => expect(button("创建并切换")).toBeEnabled());
  expect(localStorage.getItem(key)).toBeNull();
  fireEvent.click(button("创建并切换"));
  expect(botHome).toHaveBeenLastCalledWith("c", expect.objectContaining({ action: "create", ...offer }));
  await screen.findByText("new");
  expect(localStorage.getItem(key)).toBe("accepted");
  expect(screen.queryByText(offer.name)).toBeNull();
});

it("persists a local dismissal across remounts without creating a bot", () => {
  const request = vi.fn();
  const card = proposal(request);
  fireEvent.click(button("忽略"));
  expect(localStorage.getItem(key)).toBe("dismissed");
  card.unmount();
  proposal(request);
  expect(screen.queryByText(offer.name)).toBeNull();
  expect(request).not.toHaveBeenCalled();
});

it("only hides validated fences and keeps neighboring Markdown", () => {
  const text = "Intro\n```memcanvas-bot-offer\n" + JSON.stringify(offer) + "\n```\n**End**";
  expect(stripBotOffer(text, offer)).toBe("Intro\n\n**End**");
  expect(stripBotOffer(text)).toBe(text);
  const bad = text.replace(JSON.stringify(offer), "invalid");
  expect(stripBotOffer(bad, offer)).toBe(bad);
});

it("prefills a role and submits edited SOUL, boundaries and selected local skills", async () => {
  const listComposerSkills = vi.fn().mockResolvedValue([{ name: "review", scope: "project" }]);
  store.setState({ client: {
    listBotTemplates: vi.fn().mockResolvedValue([template]), listComposerSkills,
  } as unknown as MemCanvasApiClient });
  const request = vi.fn().mockResolvedValue({ bot_id: "new" });
  render(<DeskDialog sheet={{ kind: "create", bot }} zh sessions={[]} independent={[]}
    close={vi.fn()} request={request} change={vi.fn()} watch={vi.fn()} actions={[]}
    startPlan={vi.fn()} openSession={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "代码审查" }));
  expect(screen.getByLabelText("名称")).toHaveValue("代码审查");
  expect(screen.getByLabelText("职责说明")).toHaveValue(template.role);
  expect(screen.getByLabelText("SOUL")).toHaveValue(template.soul_markdown);
  expect(screen.getByLabelText(/安全边界/)).toHaveValue("只读\n保留现场");
  fireEvent.change(screen.getByLabelText("SOUL"), { target: { value: "只审查变更" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "$review" }));
  fireEvent.click(button("保存"));
  expect(listComposerSkills).toHaveBeenCalledWith("c");
  await waitFor(() => expect(request).toHaveBeenCalledWith(expect.objectContaining({
    name: "代码审查", template_key: "reviewer", action: "create", role: template.role,
    soul_markdown: "只审查变更", safety_boundaries: template.safety_boundaries, default_skills: ["review"],
  })));
});
