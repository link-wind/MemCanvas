import { createContext, type RefObject } from "react";

// Scope direct file sends to the composer that owns this conversation.
export type SendFileNotes = (notes: DiffNote[]) => Promise<void>;
export const NoteSender = createContext<RefObject<SendFileNotes | null> | null>(null);

type DiffLine = {
  side: "add" | "del" | "context";
  line: number;
  text: string;
};

export type DiffNote = Omit<DiffLine, "text"> & {
  id: string;
  runId: string;
  path: string;
  lineTextFingerprint: string;
  linePreview: string;
  comment: string;
  targetAttemptId?: string;
  targetSessionId?: string;
  attached: boolean;
};

export function parsePatch(patch: string): DiffLine[] {
  let old = 0,
    next = 0,
    active = false;
  const lines: DiffLine[] = [];
  for (const raw of patch.split("\n")) {
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(raw);
    if (hunk) {
      old = Number(hunk[1]);
      next = Number(hunk[2]);
      active = true;
    } else if (active && /^[ +\-]/.test(raw)) {
      const side = raw[0] === "+" ? "add" : raw[0] === "-" ? "del" : "context";
      lines.push({ side, line: side === "del" ? old : next, text: raw.slice(1) });
      if (side !== "add") old++;
      if (side !== "del") next++;
    }
  }
  return lines;
}

export async function fingerprint(text: string) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return "sha256:" + Array.from(new Uint8Array(bytes), (b) => b.toString(16).padStart(2, "0")).join("");
}

export function withoutSent(prev: DiffNote[], sent: DiffNote[]) {
  const ids = new Set(sent.map((n) => n.id));
  return prev.filter((n) => !ids.has(n.id));
}

export function withNotes(draft: string, notes: DiffNote[]) {
  if (!notes.length) return draft;
  const refs = notes.map(({ attached: _, ...note }) => note);
  return [draft, "Review notes (check line fingerprints before edits)", JSON.stringify(refs)]
    .filter(Boolean)
    .join("\n");
}
