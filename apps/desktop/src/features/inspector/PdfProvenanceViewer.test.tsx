import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MemCanvasApiClient } from "../../api/client";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useInspectorStore } from "../../stores/useInspectorStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { CorpusProvenanceTab } from "./CorpusProvenanceTab";
import { PdfProvenanceViewer } from "./PdfProvenanceViewer";

const mockRenderPromise = vi.fn<() => Promise<void>>();
const mockGetTextContent = vi.fn<() => Promise<{ items: Array<{ str: string }> }>>();
const mockGetPage = vi.fn();
const mockDestroy = vi.fn();
const mockGetDocument = vi.fn();

vi.mock("pdfjs-dist", () => ({
  GlobalWorkerOptions: { workerSrc: "" },
  getDocument: (...args: unknown[]) => mockGetDocument(...args),
}));

describe("PdfProvenanceViewer & CorpusProvenanceTab", () => {
  const client = {
    fetchCorpusDocumentBytes: vi.fn<MemCanvasApiClient["fetchCorpusDocumentBytes"]>(),
    artifactRawUrl: vi.fn((uri: string) => `/api/artifacts/raw/${uri}`),
  } as unknown as MemCanvasApiClient;

  beforeEach(() => {
    vi.resetAllMocks();
    mockRenderPromise.mockResolvedValue(undefined);
    mockGetTextContent.mockResolvedValue({
      items: [{ str: "Contractual memory compiler achieves lower latency." }],
    });
    mockGetPage.mockResolvedValue({
      getViewport: ({ scale }: { scale: number }) => ({ width: 200 * scale, height: 300 * scale }),
      render: () => ({ promise: mockRenderPromise(), cancel: vi.fn() }),
      getTextContent: mockGetTextContent,
    });
    mockGetDocument.mockReturnValue({
      promise: Promise.resolve({
        numPages: 3,
        getPage: mockGetPage,
        destroy: mockDestroy,
      }),
      destroy: vi.fn(),
    });
    vi.mocked(client.fetchCorpusDocumentBytes).mockResolvedValue(new Uint8Array([37, 80, 68, 70]).buffer);

    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({} as CanvasRenderingContext2D);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("fetches PDF bytes, renders target page, navigates pages, and counts matched terms", async () => {
    render(
      <PdfProvenanceViewer
        client={client}
        docId="doc_pdf_1"
        initialPage={2}
        highlightText="Contractual memory latency"
        locale="en"
      />
    );

    await waitFor(() => expect(mockGetPage).toHaveBeenCalledWith(2));
    expect(client.fetchCorpusDocumentBytes).toHaveBeenCalledWith("doc_pdf_1");
    expect(screen.getByText("2 / 3")).toBeInTheDocument();
    expect(await screen.findByText("3 matched")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() => expect(mockGetPage).toHaveBeenCalledWith(3));
    expect(screen.getByText("3 / 3")).toBeInTheDocument();
  });

  it("displays an error message when PDF loading fails", async () => {
    vi.mocked(client.fetchCorpusDocumentBytes).mockRejectedValue(new Error("HTTP 401 Unauthorized"));

    render(<PdfProvenanceViewer client={client} docId="doc_err" initialPage={1} locale="en" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("HTTP 401 Unauthorized");
  });

  it("toggles between text chunks and native PDF page viewer in CorpusProvenanceTab", async () => {
    useWorkspaceStore.setState({
      ...useWorkspaceStore.getInitialState(),
      client,
      locale: "en",
      documents: [],
      artifacts: [],
    });
    useCanvasStore.setState(useCanvasStore.getInitialState());
    useInspectorStore.setState({
      ...useInspectorStore.getInitialState(),
      resolvedSource: {
        document: {
          id: "doc_paper",
          title: "MemCanvas Paper",
          authors: ["Alice"],
          source_type: "pdf",
          source_uri: "",
          file_path: "corpus/doc_paper.pdf",
          page_count: 3,
          created_at: "2026-01-01T00:00:00Z",
        },
        target_chunk: {
          doc_id: "doc_paper",
          chunk_id: "p2_c1",
          page_no: 2,
          section: "Page 2",
          text: "Contractual memory compiler achieves lower latency.",
          token_count: 10,
        },
        context_chunks: [
          {
            doc_id: "doc_paper",
            chunk_id: "p2_c1",
            page_no: 2,
            section: "Page 2",
            text: "Contractual memory compiler achieves lower latency.",
            token_count: 10,
          },
        ],
      },
    });

    render(<CorpusProvenanceTab />);
    expect(screen.getByText("MemCanvas Paper")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "PDF p.2" }));
    await waitFor(() => expect(mockGetPage).toHaveBeenCalledWith(2));
    expect(screen.getByLabelText("PDF page preview")).toBeInTheDocument();
  });
});
