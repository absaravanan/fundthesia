import { useEffect, useRef, useState } from "react";
/** Keep the in-progress line (including its trailing newline) while committing trimmed identifiers. */
export function LineListInput({ value, onChange, ...props }: { value: string[]; onChange: (value: string[]) => void; required?: boolean; rows?: number; placeholder?: string; disabled?: boolean }) {
  const serialized = JSON.stringify(value);
  const committed = useRef(serialized);
  const [draft, setDraft] = useState(() => value.join("\n"));
  useEffect(() => { if (serialized !== committed.current) { committed.current = serialized; setDraft((JSON.parse(serialized) as string[]).join("\n")); } }, [serialized]);
  return <textarea {...props} value={draft} onChange={(event) => { const raw = event.target.value; const next = raw.split("\n").map((line) => line.trim()).filter(Boolean); setDraft(raw); committed.current = JSON.stringify(next); onChange(next); }} />;
}
