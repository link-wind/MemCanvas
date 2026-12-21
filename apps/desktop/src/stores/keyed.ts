import { useStore, type StoreApi } from "zustand";
import { useShallow } from "zustand/react/shallow";

type Entry<S, K extends keyof S> = S[K] extends Record<string, infer Value> ? Value : never;

export function useEntityEntry<S, K extends keyof S>(
  store: StoreApi<S>, key: K, id?: string | null,
): Entry<S, K> | undefined {
  return useStore(store, s => id == null ? undefined : (s[key] as Record<string, Entry<S, K>>)[id]);
}

export function useEntityField<S, K extends keyof S, F extends keyof Entry<S, K>>(
  store: StoreApi<S>, key: K, id: string | null | undefined, field: F,
): Entry<S, K>[F] | undefined {
  return useStore(store, s => id == null ? undefined : (s[key] as Record<string, Entry<S, K>>)[id]?.[field]);
}

export function useEntityEntries<S, K extends keyof S>(
  store: StoreApi<S>, key: K, ids: Iterable<string | null | undefined>,
) {
  return useStore(store, useShallow((state: S) => {
    const source = state[key] as Record<string, Entry<S, K>>;
    const picked: Record<string, Entry<S, K>> = {};
    for (const id of ids) if (id && Object.hasOwn(source, id)) picked[id] = source[id];
    return picked;
  }));
}

// Snapshots are plain JSON. Preserve references for equal nested values even
// when the server sends a freshly allocated array of records.
function equal(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b))
    return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length &&
    keys.every(key => Object.hasOwn(b, key) && equal(Reflect.get(a, key), Reflect.get(b, key)));
}

export function replaceRecordEntries<T>(old: Record<string, T>, incoming: Record<string, T>): Record<string, T> {
  let changed = Object.keys(old).length !== Object.keys(incoming).length;
  const next = { ...incoming };
  for (const id of Object.keys(next)) {
    if (Object.hasOwn(old, id) && equal(old[id], next[id])) next[id] = old[id];
    else changed = true;
  }
  return changed ? next : old;
}
