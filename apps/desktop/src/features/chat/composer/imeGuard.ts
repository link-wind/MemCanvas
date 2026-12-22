const composing = new Set<string>();
export function setComposing(session: string, active: boolean) {
  if (active) composing.add(session);
  else composing.delete(session);
}
export const composingDraft = (session: string) => composing.has(session);

type DraftState = { draftsBySession: Record<string, string> };

export function draftAction(set: (update: (state: DraftState) => DraftState) => void) {
  return (id: string, text: string) => {
    if (composingDraft(id)) return;
    set(state => ({ draftsBySession: { ...state.draftsBySession, [id]: text } }));
  };
}
