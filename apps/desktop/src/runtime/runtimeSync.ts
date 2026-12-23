import type { MemCanvasApiClient } from "../api/client";
import type { AgentModelCatalogEntry, ServerEvent, TaskSnapshot } from "../api/types";

type Listener = () => void;

// The socket cursor advances only on delivery. A fast HTTP response for one
// entity cannot acknowledge outstanding events for another.
export class RuntimeSync {
  private cursor = 0;
  private epoch = 0;
  private globalRev = 0;
  private revisions = new Map<string, number>();
  private snapshots = new Map<string, number>();
  private listeners = new Map<string, Set<Listener>>();

  private catalogs = new Set<(entry: AgentModelCatalogEntry) => void>();

  onCatalog(listener: (entry: AgentModelCatalogEntry) => void) {
    this.catalogs.add(listener);
    return () => this.catalogs.delete(listener);
  }

  get generation() { return this.epoch; }
  get sinceRev() { return this.cursor; }

  appliedRev(canvas: string) {
    return Math.max(this.globalRev, this.revisions.get(canvas) ?? 0);
  }

  acceptSnapshot(canvas: string, key: string, rev?: number, epoch = this.epoch) {
    if (epoch !== this.epoch) return false;
    if (rev === undefined) return this.appliedRev(canvas) === 0;
    const id = JSON.stringify([canvas, key]);
    if (rev < Math.max(this.appliedRev(canvas), this.snapshots.get(id) ?? 0)) return false;
    this.snapshots.set(id, rev);
    return true;
  }

  // A concurrent WS change can supersede the only in-flight task read (for
  // example, an approval arriving during dispatch). Retry the read, never a write.
  async readTask(client: MemCanvasApiClient, canvas: string, id: string, current: () => boolean) {
    const epoch = this.generation;
    let previous: number | undefined;
    while (current() && epoch === this.generation) {
      const snapshot: TaskSnapshot = await client.getTaskSnapshot(id);
      if (!current() || epoch !== this.generation) return;
      if (snapshot.task.id !== id || snapshot.task.canvas_id !== canvas)
        throw Error("Invalid task context");
      if (this.acceptSnapshot(canvas, "task:" + id, snapshot.state_rev, epoch)) return snapshot;
      if (snapshot.state_rev == null || snapshot.state_rev === previous) return;
      previous = snapshot.state_rev;
      await new Promise(resolve => setTimeout(resolve, 40));
    }
  }

  private reset(rev: number) {
    this.epoch++;
    this.revisions.clear();
    this.snapshots.clear();
    this.globalRev = this.cursor = rev;
  }

  private subscribe(key: string, listener: Listener) {
    const listeners = this.listeners.get(key) ?? new Set<Listener>();
    listeners.add(listener);
    this.listeners.set(key, listeners);
    return () => {
      listeners.delete(listener);
      if (!listeners.size) this.listeners.delete(key);
    };
  }

  onMcp(id: string, listener: Listener) { return this.subscribe("mcp:" + id, listener); }
  onHome(canvas: string, listener: Listener) { return this.subscribe("home:" + canvas, listener); }
  onBot(canvas: string, listener: Listener) { return this.subscribe("bot:" + canvas, listener); }
  onTask(id: string, listener: Listener) { return this.subscribe("task:" + id, listener); }

  private invalidate(prefix: string, id?: string | null) {
    if (id) this.listeners.get(prefix + id)?.forEach(fn => fn());
    else for (const [key, listeners] of this.listeners)
      if (key.startsWith(prefix)) listeners.forEach(fn => fn());
  }

  decisionChanged(item: { task_id: string; canvas_id: string }) {
    this.taskChanged(item.task_id);
    this.homeChanged(item.canvas_id);
  }
  homeChanged(canvas?: string | null) { this.invalidate("home:", canvas); }
  taskChanged(id?: string | null) { this.invalidate("task:", id); }

  apply(event: ServerEvent, projectId?: string) {
    const { rev, canvas_id: canvas, event_type: kind } = event;
    if (kind === "catalog.updated") {
      if (rev != null && rev <= this.cursor) return false;
      if (rev != null) this.cursor = rev;
      if (event.project_id != null && event.project_id !== projectId) return false;
      const entry = event.payload?.entry as AgentModelCatalogEntry | undefined;
      if (entry?.agent_id && Array.isArray(entry.models)) this.catalogs.forEach(fn => fn(entry));
      return true;
    }
    if (projectId && event.project_id && projectId !== event.project_id) {
      if (rev != null) this.cursor = Math.max(this.cursor, rev);
      return false;
    }
    if (kind === "sync.reset") {
      this.reset(rev ?? 0);
      this.invalidate("mcp:");
      this.homeChanged();
      this.invalidate("bot:");
      this.taskChanged();
      return true;
    }
    if (rev != null) {
      if (rev <= this.cursor) return false;
      this.cursor = rev;
      if (canvas) this.revisions.set(canvas, rev);
      else this.globalRev = rev;
    }
    if (kind === "mcp.updated") {
      const ids = event.payload?.affected_session_ids;
      if (Array.isArray(ids)) for (const id of ids) {
        if (typeof id === "string" && id) this.invalidate("mcp:", id);
      }
    }
    if (kind === "bot.updated") this.invalidate("bot:", canvas);
    if (["task.updated", "bot.updated", "session.updated", "memory.candidate_reviewed"].includes(kind)
        || kind.startsWith("agent.run.")) this.homeChanged(canvas);
    if (typeof event.payload?.task_id === "string" &&
        (kind.endsWith("_required") || kind === "agent.tool.interaction_resolved" || kind.startsWith("agent.run."))) {
      this.taskChanged(event.payload.task_id);
    }
    if (kind === "task.updated") {
      const id = event.payload?.task_id;
      this.taskChanged(typeof id === "string" ? id : event.entity_id);
    }
    return true;
  }

  connect(client: MemCanvasApiClient, valid: () => boolean, consume: (event: ServerEvent) => void,
          status: (connected: boolean) => void) {
    this.reset(0);
    return client.connectEvents(
      event => { if (valid() && this.apply(event, client.projectId)) consume(event); },
      ok => { if (valid()) status(ok); },
      () => this.sinceRev,
    );
  }
}

export const runtimeSync = new RuntimeSync();
