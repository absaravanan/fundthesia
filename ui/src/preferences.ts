/** Preserve personal preferences when moving from the legacy Frontier app. */
export function readPreference(name: string, fallback = "", kind: "local" | "session" = "local"): string {
  try {
    const storage = kind === "local" ? localStorage : sessionStorage;
    const key = `fundthesia_${name}`;
    const current = storage.getItem(key);
    if (current !== null) return current;
    const legacy = storage.getItem(`fi_${name}`);
    if (legacy !== null) {
      storage.setItem(key, legacy);
      storage.removeItem(`fi_${name}`);
      return legacy;
    }
  } catch { /* Restricted browser storage. */ }
  return fallback;
}

export function writePreference(name: string, value: string | null, kind: "local" | "session" = "local") {
  try {
    const storage = kind === "local" ? localStorage : sessionStorage;
    if (value === null) storage.removeItem(`fundthesia_${name}`);
    else storage.setItem(`fundthesia_${name}`, value);
    storage.removeItem(`fi_${name}`);
  } catch { /* Restricted browser storage. */ }
}
