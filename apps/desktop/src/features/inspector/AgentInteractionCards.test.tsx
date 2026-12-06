import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { NodeModel } from "../../api/types";
import { ApprovalReviewCard } from "./ApprovalReviewCard";
import { MarkdownView } from "./MarkdownView";
import { QuestionOptionCard } from "./QuestionOptionCard";

const SAMPLE_NODES: NodeModel[] = [
  {
    id: "m_cache_sync",
    canvas_id: "media_app_arch",
    kind: "module",
    title: "离线缓存与媒体源网关",
    content: "HLS 离线缓存",
    source_ref: null,
    status: "active",
    metadata: {},
  },
];

describe("MarkdownView", () => {
  it("renders markdown headings/bold and turns [node_id] into clickable chips", () => {
    const onFocus = vi.fn();
    render(
      <MarkdownView
        content={"## 架构规划\n\n重点增强 [m_cache_sync] 的**断点续传**能力。"}
        nodes={SAMPLE_NODES}
        onFocusNode={onFocus}
      />
    );
    expect(screen.getByRole("heading", { name: "架构规划" })).toBeInTheDocument();
    const chip = screen.getByRole("button", { name: "离线缓存与媒体源网关" });
    fireEvent.click(chip);
    expect(onFocus).toHaveBeenCalledWith("m_cache_sync");
  });
});

describe("QuestionOptionCard", () => {
  it("renders option cards with recommended default and submits selected answer", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(
      <QuestionOptionCard
        locale="zh"
        pending={{
          run_id: "run_1",
          question_id: "q_1",
          call_id: "call_1",
          questions: [
            {
              question: "优先做哪个端？",
              options: [
                { label: "iOS + Android", description: "原生离线能力最强", recommended: true },
                { label: "Web PWA", description: "跨端快但受限于配额" },
              ],
            },
          ],
        }}
        onSubmit={onSubmit}
      />
    );

    expect(screen.getByText("优先做哪个端？")).toBeInTheDocument();
    expect(screen.getByText("推荐")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Web PWA"));
    fireEvent.click(screen.getByRole("button", { name: "提交选择" }));
    expect(onSubmit).toHaveBeenCalledWith(
      [{ question: "优先做哪个端？", selected: ["Web PWA"] }],
      false
    );
  });
});

describe("ApprovalReviewCard", () => {
  it("renders structured HTML preview instead of raw JSON dump and triggers approve-all", async () => {
    const onRespond = vi.fn().mockResolvedValue(undefined);
    render(
      <ApprovalReviewCard
        locale="zh"
        nodes={SAMPLE_NODES}
        pending={{
          run_id: "run_1",
          approval_id: "apr_1",
          call_id: "call_1",
          name: "attach_artifact",
          args: {
            canvas_id: "media_app_arch",
            node_id: "m_cache_sync",
            type: "html",
            title: "缓存状态面板原型",
            filename: "cache_panel.html",
            content_text: "<!DOCTYPE html><html><body><h1>Cache Panel</h1></body></html>",
          },
        }}
        onRespond={onRespond}
      />
    );

    expect(screen.getByText("挂载 HTML 原型")).toBeInTheDocument();
    expect(screen.getByText("→ 离线缓存与媒体源网关")).toBeInTheDocument();
    // Safe by default: shows source before approval, does not auto-execute HTML scripts
    expect(screen.queryByTitle("缓存状态面板原型")).not.toBeInTheDocument();
    expect(screen.getByText(/<h1>Cache Panel<\/h1>/)).toBeInTheDocument();

    // Opt-in preview mounts sandboxed iframe with strict connect-src 'none' CSP
    fireEvent.click(screen.getByRole("tab", { name: "实时预览" }));
    const frame = screen.getByTitle("缓存状态面板原型") as HTMLIFrameElement;
    expect(frame).toBeInTheDocument();
    expect(frame.getAttribute("srcdoc")).toContain("connect-src 'none'");

    fireEvent.click(screen.getByRole("button", { name: "本轮全部批准" }));
    expect(onRespond).toHaveBeenCalledWith(true, "", true);
  });
});
