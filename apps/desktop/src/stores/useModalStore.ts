import { create } from "zustand";

export type WorkspaceModalTab = "import" | "create" | "open" | "repo";

export type SettingsModalTab = "providers" | "memory" | "coding" | "backup";

interface ModalState {
  settingsModalOpen: boolean;
  settingsModalTab: SettingsModalTab;
  openSettingsModal: (tab?: SettingsModalTab) => void;
  closeSettingsModal: () => void;
  packModalOpen: boolean;
  createCanvasModalOpen: boolean;
  quickAddNodeModalOpen: boolean;
  commandPaletteOpen: boolean;
  workspaceModalOpen: boolean;
  workspaceModalTab: WorkspaceModalTab;
  workspaceTreeModalOpen: boolean;
  driftSyncCanvasId: string | null;
  diffCapsulePair: [string, string] | null;

  openPackModal: () => void;
  closePackModal: () => void;
  openCreateCanvasModal: () => void;
  closeCreateCanvasModal: () => void;
  openQuickAddNodeModal: () => void;
  closeQuickAddNodeModal: () => void;
  openCommandPalette: () => void;
  closeCommandPalette: () => void;
  openWorkspaceModal: (tab?: WorkspaceModalTab) => void;
  setWorkspaceModalTab: (tab: WorkspaceModalTab) => void;
  closeWorkspaceModal: () => void;
  openWorkspaceTreeModal: () => void;
  closeWorkspaceTreeModal: () => void;
  openDriftSyncPanel: (canvasId: string) => void;
  closeDriftSyncPanel: () => void;
  openDiffModal: (leftCapsuleId: string, rightCapsuleId: string) => void;
  closeDiffModal: () => void;
  closeAllModals: () => void;
}

export const useModalStore = create<ModalState>((set) => ({
  settingsModalOpen: false,
  settingsModalTab: "providers",
  openSettingsModal: (settingsModalTab = "providers") => set({ settingsModalOpen: true, settingsModalTab }),
  closeSettingsModal: () => set({ settingsModalOpen: false }),
  packModalOpen: false,
  createCanvasModalOpen: false,
  quickAddNodeModalOpen: false,
  commandPaletteOpen: false,
  workspaceModalOpen: false,
  workspaceModalTab: "create",
  workspaceTreeModalOpen: false,
  driftSyncCanvasId: null,
  diffCapsulePair: null,

  openPackModal: () => set({ packModalOpen: true }),
  closePackModal: () => set({ packModalOpen: false }),
  openCreateCanvasModal: () => set({ createCanvasModalOpen: true }),
  closeCreateCanvasModal: () => set({ createCanvasModalOpen: false }),
  openQuickAddNodeModal: () => set({ quickAddNodeModalOpen: true }),
  closeQuickAddNodeModal: () => set({ quickAddNodeModalOpen: false }),
  openCommandPalette: () => set({ commandPaletteOpen: true }),
  closeCommandPalette: () => set({ commandPaletteOpen: false }),
  openWorkspaceModal: (workspaceModalTab = "create") =>
    set({ workspaceModalOpen: true, workspaceModalTab }),
  setWorkspaceModalTab: (workspaceModalTab) => set({ workspaceModalTab }),
  closeWorkspaceModal: () => set({ workspaceModalOpen: false }),
  openWorkspaceTreeModal: () => set({ workspaceTreeModalOpen: true }),
  closeWorkspaceTreeModal: () => set({ workspaceTreeModalOpen: false }),
  openDriftSyncPanel: (driftSyncCanvasId) => set({ driftSyncCanvasId }),
  closeDriftSyncPanel: () => set({ driftSyncCanvasId: null }),
  openDiffModal: (a, b) => set({ diffCapsulePair: [a, b] }),
  closeDiffModal: () => set({ diffCapsulePair: null }),
  closeAllModals: () =>
    set({
      settingsModalOpen: false,
      packModalOpen: false,
      createCanvasModalOpen: false,
      quickAddNodeModalOpen: false,
      commandPaletteOpen: false,
      workspaceModalOpen: false,
      workspaceTreeModalOpen: false,
      driftSyncCanvasId: null,
      diffCapsulePair: null,
    }),
}));
