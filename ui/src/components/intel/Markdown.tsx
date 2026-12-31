import { TableRegion } from "../ui";
import { Fragment, type ReactNode } from "react";
import { Link } from "react-router";
import { CitationChip } from "./CitationChip";

/**
 * A tiny, safe markdown renderer (no HTML passthrough, no dangerouslySetInnerHTML): headings, paragraphs, lists,
 * blockquotes, code, pipe tables, bold/italic/code/links, footnotes, and `[ev-…]` citation chips.
 */

const INLINE = new RegExp([
  "(`[^`]+`)", // 1 code
  "(\\[\\^[^\\]\\s]+\\])", // 2 footnote ref
  "(\\[ev-[A-Za-z0-9_.:-]+(?:\\s*[,;]\\s*ev-[A-Za-z0-9_.:-]+)*\\])", // 3 citations
  "(\\[[^\\]]+\\]\\([^)\\s]+\\))", // 4 link
  "(\\*\\*[^*]+\\*\\*|__[^_]+__)", // 5 bold
  "((?<![\\w*])\\*[^*\\s][^*]*\\*(?![\\w*])|(?<![\\w])_[^_\\s][^_]*_(?![\\w]))", // 6 italic
  "(\\\\[\\\\`*_{}\\[\\]<>#|!+.-])", // 7 escaped punctuation
].join("|"), "g");

function safeHref(u: string): string | null {
  return /^(https?:|mailto:|\/|#)/i.test(u) ? u : null;
}

function inline(text: string, fn: Map<string, number>, key = "i"): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0, n = 0;
  for (const m of text.matchAll(INLINE)) {
    const i = m.index ?? 0;
    if (i > last) out.push(text.slice(last, i));
    const k = `${key}-${n++}`;
    const [tok] = m;
    if (m[1]) out.push(<code key={k}>{tok.slice(1, -1)}</code>);
    else if (m[2]) {
      const id = tok.slice(2, -1);
      const num = fn.get(id);
      out.push(num ? <sup key={k}><a href={`#fn-${id}`} id={`fnref-${id}`}>{num}</a></sup> : tok);
    } else if (m[3]) {
      tok.slice(1, -1).split(/\s*[,;]\s*/).forEach((ev, j) => out.push(<CitationChip key={`${k}-${j}`} ev={ev} />));
    } else if (m[4]) {
      const mm = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(tok)!;
      const href = safeHref(mm[2]);
      const kids = inline(mm[1], fn, k);
      if (!href) out.push(<Fragment key={k}>{kids}</Fragment>);
      else if (href.startsWith("/")) out.push(<Link key={k} to={href}>{kids}</Link>);
      else if (href.startsWith("#")) out.push(<a key={k} href={href}>{kids}</a>);
      else out.push(<a key={k} href={href} target="_blank" rel="noreferrer">{kids}</a>);
    } else if (m[5]) out.push(<strong key={k}>{inline(tok.slice(2, -2), fn, k)}</strong>);
    else if (m[6]) out.push(<em key={k}>{inline(tok.slice(1, -1), fn, k)}</em>);
    else if (m[7]) out.push(tok.slice(1));
    last = i + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

type Block =
  | { t: "h"; level: number; text: string } | { t: "p"; text: string } | { t: "hr" }
  | { t: "code"; text: string } | { t: "quote"; text: string } | { t: "list"; ordered: boolean; items: string[] }
  | { t: "table"; head: string[]; rows: string[][] };

function cells(line: string): string[] {
  let value = line.trim().replace(/^\|/, "");
  if (value.endsWith("|")) {
    const backslashes = /\\*$/.exec(value.slice(0, -1))?.[0].length ?? 0;
    if (backslashes % 2 === 0) value = value.slice(0, -1);
  }
  const result: string[] = [];
  let current = "", backslashes = 0;
  for (const char of value) {
    if (char === "|" && backslashes % 2 === 0) { result.push(current.trim()); current = ""; }
    else current += char;
    backslashes = char === "\\" ? backslashes + 1 : 0;
  }
  result.push(current.trim());
  return result;
}

export function parseMarkdown(src: string): { blocks: Block[]; notes: [string, string][] } {
  const lines = src.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  const notes: [string, string][] = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) { i++; continue; }
    const fnd = /^\[\^([^\]\s]+)\]:\s*(.*)$/.exec(l);
    if (fnd) {
      let text = fnd[2]; i++;
      while (i < lines.length && /^\s{2,}\S/.test(lines[i])) text += " " + lines[i++].trim();
      notes.push([fnd[1], text]); continue;
    }
    if (/^```/.test(l)) {
      const buf: string[] = []; i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++; blocks.push({ t: "code", text: buf.join("\n") }); continue;
    }
    const h = /^(#{1,6})\s+(.*?)\s*#*$/.exec(l);
    if (h) { blocks.push({ t: "h", level: h[1].length, text: h[2] }); i++; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { blocks.push({ t: "hr" }); i++; continue; }
    if (/^\s*>/.test(l)) {
      const buf: string[] = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      blocks.push({ t: "quote", text: buf.join(" ") }); continue;
    }
    if (/^\s*\|/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const head = cells(l); i += 2;
      const rows: string[][] = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(cells(lines[i++]));
      blocks.push({ t: "table", head, rows }); continue;
    }
    const li = /^\s*([-*+]|\d+[.)])\s+(.*)$/.exec(l);
    if (li) {
      const ordered = /\d/.test(li[1]);
      const items: string[] = [];
      while (i < lines.length) {
        const m = /^\s*([-*+]|\d+[.)])\s+(.*)$/.exec(lines[i]);
        if (m) { items.push(m[2]); i++; continue; }
        if (lines[i].trim() && /^\s{2,}/.test(lines[i]) && items.length) { items[items.length - 1] += " " + lines[i].trim(); i++; continue; }
        break;
      }
      blocks.push({ t: "list", ordered, items }); continue;
    }
    const buf: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|```|\s*>|\s*([-*+]|\d+[.)])\s+|\[\^[^\]]+\]:)/.test(lines[i])) buf.push(lines[i++].trim());
    if (!buf.length) { buf.push(lines[i++].trim()); }
    blocks.push({ t: "p", text: buf.join(" ") });
  }
  return { blocks, notes };
}

export function Markdown({ text, className = "" }: { text?: string | null; className?: string }) {
  const { blocks, notes } = parseMarkdown(text ?? "");
  const fn = new Map(notes.map(([id], k) => [id, k + 1]));
  return (
    <div className={`md ${className}`}>
      {blocks.map((b, k) => {
        const key = `b${k}`;
        switch (b.t) {
          case "h": {
            const H = `h${Math.min(b.level, 4)}` as "h1";
            return <H key={key}>{inline(b.text, fn, key)}</H>;
          }
          case "p": return <p key={key}>{inline(b.text, fn, key)}</p>;
          case "hr": return <hr key={key} />;
          case "code": return <pre key={key}><code>{b.text}</code></pre>;
          case "quote": return <blockquote key={key}>{inline(b.text, fn, key)}</blockquote>;
          case "list": {
            const L = b.ordered ? "ol" : "ul";
            return <L key={key}>{b.items.map((it, j) => <li key={j}>{inline(it, fn, `${key}-${j}`)}</li>)}</L>;
          }
          case "table": return (
            <div className="table-wrap" key={key}><TableRegion label="Formatted table"><table>
              <thead><tr>{b.head.map((c, j) => <th key={j}>{inline(c, fn, `${key}h${j}`)}</th>)}</tr></thead>
              <tbody>{b.rows.map((r, j) => <tr key={j}>{r.map((c, x) => <td key={x}>{inline(c, fn, `${key}-${j}-${x}`)}</td>)}</tr>)}</tbody>
            </table></TableRegion></div>
          );
        }
        return null;
      })}
      {notes.length > 0 && (
        <section className="footnotes" aria-label="Footnotes">
          <ol>{notes.map(([id, t]) => <li key={id} id={`fn-${id}`}>{inline(t, fn, `fn${id}`)} <a href={`#fnref-${id}`} aria-label="Back to text">↩</a></li>)}</ol>
        </section>
      )}
    </div>
  );
}
