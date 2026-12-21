import { create } from "zustand";

export type SettingsModalTab = "general" | "accounts" | "coding" | "memory" | "advanced" | "shortcuts";

interface ModalState {
  settingsModalOpen: boolean;
  settingsModalTab: SettingsModalTab;
  settingsItem?: string;
  openSettingsModal: (tab?: SettingsModalTab, item?: string) => void;
  closeSettingsModal: () => void;
  packModalOpen: boolean;
  createCanvasModalOpen: boolean;
  quickAddNodeModalOpen: boolean;
  commandPaletteOpen: boolean;
  workspaceModalOpen: boolean;
  workspaceAdvancedOpen: boolean;
  workspaceTreeModalOpen: boolean;
  driftSyncCanvasId: string | null;
  diffCapsulePair: [string, string] | null;
  shortcutsModalOpen: boolean;

  openPackModal: () => void;
  closePackModal: () => void;
  openCreateCanvasModal: () => void;
  closeCreateCanvasModal: () => void;
  openQuickAddNodeModal: () => void;
  closeQuickAddNodeModal: () => void;
  openCommandPalette: () => void;
  closeCommandPalette: () => void;
  openWorkspaceModal: (advanced?: boolean) => void;
  closeWorkspaceModal: () => void;
  openWorkspaceTreeModal: () => void;
  closeWorkspaceTreeModal: () => void;
  openDriftSyncPanel: (canvasId: string) => void;
  closeDriftSyncPanel: () => void;
  openDiffModal: (leftCapsuleId: string, rightCapsuleId: string) => void;
  closeDiffModal: () => void;
  openShortcutsModal: () => void;
  closeShortcutsModal: () => void;
  toggleShortcutsModal: () => void;
}

export const useModalStore = create<ModalState>((set) => ({
  settingsModalOpen: false,
  settingsModalTab: "general",
  openSettingsModal: (settingsModalTab = "general", settingsItem) => set({ settingsModalOpen: true, settingsModalTab, settingsItem }),
  closeSettingsModal: () => set({ settingsModalOpen: false, settingsItem: undefined }),
  packModalOpen: false,
  createCanvasModalOpen: false,
  quickAddNodeModalOpen: false,
  commandPaletteOpen: false,
  workspaceModalOpen: false,
  workspaceAdvancedOpen: false,
  workspaceTreeModalOpen: false,
  driftSyncCanvasId: null,
  diffCapsulePair: null,
  shortcutsModalOpen: false,

  openPackModal: () => set({ packModalOpen: true }),
  closePackModal: () => set({ packModalOpen: false }),
  openCreateCanvasModal: () => set({ createCanvasModalOpen: true }),
  closeCreateCanvasModal: () => set({ createCanvasModalOpen: false }),
  openQuickAddNodeModal: () => set({ quickAddNodeModalOpen: true }),
  closeQuickAddNodeModal: () => set({ quickAddNodeModalOpen: false }),
  openCommandPalette: () => set({ commandPaletteOpen: true }),
  closeCommandPalette: () => set({ commandPaletteOpen: false }),
  openWorkspaceModal: (workspaceAdvancedOpen = false) =>
    set({ workspaceModalOpen: true, workspaceAdvancedOpen }),
  closeWorkspaceModal: () => set({ workspaceModalOpen: false }),
  openWorkspaceTreeModal: () => set({ workspaceTreeModalOpen: true }),
  closeWorkspaceTreeModal: () => set({ workspaceTreeModalOpen: false }),
  openDriftSyncPanel: (driftSyncCanvasId) => set({ driftSyncCanvasId }),
  closeDriftSyncPanel: () => set({ driftSyncCanvasId: null }),
  openDiffModal: (a, b) => set({ diffCapsulePair: [a, b] }),
  closeDiffModal: () => set({ diffCapsulePair: null }),
  openShortcutsModal: () => set({ shortcutsModalOpen: true }),
  closeShortcutsModal: () => set({ shortcutsModalOpen: false }),
  toggleShortcutsModal: () => set((s) => ({ shortcutsModalOpen: !s.shortcutsModalOpen })),
}));
