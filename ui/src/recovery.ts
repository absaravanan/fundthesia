/** Vite emits this when an open tab refers to a chunk removed by a new build. */
export function recoverPreload(event: Event, storage: Pick<Storage, "getItem" | "setItem">, build: string, reload: () => void) {
  const key = "fundthesia_preload_recovery";
  try {
    if (storage.getItem(key) === build) return;
    storage.setItem(key, build);
  } catch { return; }
  event.preventDefault();
  reload();
}
