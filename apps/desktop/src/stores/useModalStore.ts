import { create } from "zustand";

interface ModalState {
  packModalOpen: boolean;
  createCanvasModalOpen: boolean;
  quickAddNodeModalOpen: boolean;
  commandPaletteOpen: boolean;
  workspaceModalOpen: boolean;
  workspaceTreeModalOpen: boolean;
  diffCapsulePair: [string, string] | null;

  openPackModal: () => void;
  closePackModal: () => void;
  openCreateCanvasModal: () => void;
  closeCreateCanvasModal: () => void;
  openQuickAddNodeModal: () => void;
  closeQuickAddNodeModal: () => void;
  openCommandPalette: () => void;
  closeCommandPalette: () => void;
  openWorkspaceModal: () => void;
  closeWorkspaceModal: () => void;
  openWorkspaceTreeModal: () => void;
  closeWorkspaceTreeModal: () => void;
  openDiffModal: (leftCapsuleId: string, rightCapsuleId: string) => void;
  closeDiffModal: () => void;
  closeAllModals: () => void;
}

export const useModalStore = create<ModalState>((set) => ({
  packModalOpen: false,
  createCanvasModalOpen: false,
  quickAddNodeModalOpen: false,
  commandPaletteOpen: false,
  workspaceModalOpen: false,
  workspaceTreeModalOpen: false,
  diffCapsulePair: null,

  openPackModal: () => set({ packModalOpen: true }),
  closePackModal: () => set({ packModalOpen: false }),
  openCreateCanvasModal: () => set({ createCanvasModalOpen: true }),
  closeCreateCanvasModal: () => set({ createCanvasModalOpen: false }),
  openQuickAddNodeModal: () => set({ quickAddNodeModalOpen: true }),
  closeQuickAddNodeModal: () => set({ quickAddNodeModalOpen: false }),
  openCommandPalette: () => set({ commandPaletteOpen: true }),
  closeCommandPalette: () => set({ commandPaletteOpen: false }),
  openWorkspaceModal: () => set({ workspaceModalOpen: true }),
  closeWorkspaceModal: () => set({ workspaceModalOpen: false }),
  openWorkspaceTreeModal: () => set({ workspaceTreeModalOpen: true }),
  closeWorkspaceTreeModal: () => set({ workspaceTreeModalOpen: false }),
  openDiffModal: (a, b) => set({ diffCapsulePair: [a, b] }),
  closeDiffModal: () => set({ diffCapsulePair: null }),
  closeAllModals: () =>
    set({
      packModalOpen: false,
      createCanvasModalOpen: false,
      quickAddNodeModalOpen: false,
      commandPaletteOpen: false,
      workspaceModalOpen: false,
      workspaceTreeModalOpen: false,
      diffCapsulePair: null,
    }),
}));
