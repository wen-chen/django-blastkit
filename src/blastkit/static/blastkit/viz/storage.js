// localStorage / sessionStorage that never throws (private mode, disabled storage, Node).

function backend(kind) {
  try {
    const store = globalThis[kind];
    if (!store) return null;
    const probe = "blastkit:probe";
    store.setItem(probe, "1");
    store.removeItem(probe);
    return store;
  } catch {
    return null;
  }
}

/** A small JSON store. *kind* is "localStorage" or "sessionStorage"; *store* is for tests. */
export function jsonStore(kind, store = backend(kind)) {
  return {
    get(key, fallback = null) {
      if (!store) return fallback;
      try {
        const text = store.getItem(key);
        return text === null ? fallback : JSON.parse(text);
      } catch {
        return fallback;
      }
    },
    set(key, value) {
      if (!store) return false;
      try {
        store.setItem(key, JSON.stringify(value));
        return true;
      } catch {
        return false; // quota exceeded and the like
      }
    },
  };
}

export const SECTIONS_KEY = "blastkit:sections";

/** Open state of a section type ("hits", "alignments", ...); undefined if never set. */
export function sectionOpen(state, type) {
  return state && typeof state[type] === "boolean" ? state[type] : undefined;
}

/** New section state with *type* set to *open*. */
export function withSection(state, type, open) {
  return { ...(state && typeof state === "object" ? state : {}), [type]: Boolean(open) };
}
