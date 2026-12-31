export function WatchHistoryNotice({ count = 0 }: { count?: number }) {
  return count > 0 ? <p className="small muted" role="status">Historical state is unavailable for {count} watch condition{count === 1 ? "" : "s"}. Their current values are hidden.</p> : null;
}
