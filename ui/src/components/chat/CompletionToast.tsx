import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { motion, AnimatePresence } from "motion/react";
import { X } from "lucide-react";
import { api } from "../../api";
import { useApp } from "../../context";
import { Button } from "../ui/button";
interface Completion { notification_id: string; conversation_id: string; title: string; body: string }
export function CompletionToast() {
  const { tokenValue } = useApp();
  const location = useLocation();
  const [notes, setNotes] = useState<Completion[]>([]);
  const seen = useRef<Set<string> | null>(null);
  const path = useRef(location.pathname);
  path.current = location.pathname;
  useEffect(() => {
    let live = true;
    seen.current = null; setNotes([]);
    const poll = async () => {
      try {
        const data = await api.get<{ items: Completion[] }>("/notifications?status=unread&limit=100");
        if (!live) return;
        const completed = data.items.filter((n) => n.conversation_id);
        if (seen.current === null) { seen.current = new Set(completed.map((n) => n.notification_id)); return; }
        const fresh = completed.filter((n) => !seen.current!.has(n.notification_id) && path.current !== `/intel/ask/${n.conversation_id}`);
        completed.forEach((n) => seen.current!.add(n.notification_id));
        if (fresh.length) { setNotes((old) => [...fresh, ...old].slice(0, 3)); window.dispatchEvent(new Event("fi:conversations")); }
      } catch { /* inbox errors do not interrupt the current page */ }
    };
    poll(); const timer = setInterval(poll, 5000);
    return () => { live = false; clearInterval(timer); };
  }, [tokenValue]);
  return <div className="fixed right-4 top-16 z-50 stack" aria-live="polite"><AnimatePresence>{notes.map((n) => <motion.div key={n.notification_id} initial={{ opacity: 0, x: 16 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }} className="panel shadow-lg max-w-sm row">
    <Link className="grow" to={`/intel/ask/${n.conversation_id}`} onClick={() => setNotes((old) => old.filter((x) => x.notification_id !== n.notification_id))}><b>{n.title}</b><div className="small muted line-clamp-1">{n.body}</div></Link><Button variant="ghost" size="icon" aria-label="Dismiss completion notification" onClick={() => setNotes((old) => old.filter((x) => x.notification_id !== n.notification_id))}><X size={14} /></Button>
  </motion.div>)}</AnimatePresence></div>;
}
