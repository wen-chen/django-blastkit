// Selected hits, shared by the hit tables, alignment cards and sidebar (spec v0.2 10).
// Kept in sessionStorage per job, so a page reload keeps the selection.

/** Pure. The key of hit *num* of query *query* (0-based). */
export function hitKey(query, num) {
  return `${query}:${num}`;
}

/** Pure. [query, num] from a key made by hitKey(). */
export function parseHitKey(key) {
  const [query, num] = String(key).split(":").map(Number);
  return [query, num];
}

export class Selection {
  /** *store* is a jsonStore (storage.js); *jobId* keeps selections of jobs apart. */
  constructor(store, jobId) {
    this.store = store;
    this.storageKey = `blastkit:selection:${jobId}`;
    const saved = store ? store.get(this.storageKey, []) : [];
    this.keys = new Set(Array.isArray(saved) ? saved.map(String) : []);
    this.listeners = new Set();
  }

  get size() {
    return this.keys.size;
  }

  has(query, num) {
    return this.keys.has(hitKey(query, num));
  }

  /** Select or unselect hits: items are [query, num] pairs. */
  set(items, selected) {
    let changed = false;
    for (const [query, num] of items) {
      const key = hitKey(query, num);
      if (selected && !this.keys.has(key)) {
        this.keys.add(key);
        changed = true;
      } else if (!selected && this.keys.delete(key)) {
        changed = true;
      }
    }
    if (changed) this.changed();
    return changed;
  }

  toggle(query, num) {
    this.set([[query, num]], !this.has(query, num));
  }

  clear() {
    if (!this.keys.size) return;
    this.keys.clear();
    this.changed();
  }

  /** Selected hits as [query, num] pairs, in query and hit order. */
  items() {
    return [...this.keys].map(parseHitKey).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  }

  /** Call fn(selection) after every change. Returns a function that unsubscribes. */
  subscribe(fn) {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  changed() {
    if (this.store) this.store.set(this.storageKey, [...this.keys]);
    for (const fn of this.listeners) fn(this);
  }
}
