import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import { ResourceManager } from "../ResourceManager";
import { Button } from "../ui/button";
import { Empty, Loading } from "../ui";
interface Server { id: string; name: string; enabled: boolean; categories: string[]; read_only: boolean }
interface Tool { name: string; description: string }
export function McpServers({ compact = false }: { compact?: boolean }) {
  const servers = useApi<Server[]>("/admin/mcp");
  const { toast, tokenValue } = useApp();
  const [selected, setSelected] = useState<string | null>(null);
  const [catalog, setCatalog] = useState<Tool[] | null>(null);
  const [busy, setBusy] = useState(false);
  const version = useRef(0);
  useEffect(() => { version.current++; setSelected(null); setCatalog(null); setBusy(false); }, [tokenValue]);
  useEffect(() => () => { version.current++; }, []);
  async function browse(server: Server) {
    const request = ++version.current;
    setSelected(server.id); setCatalog(null); setBusy(true);
    try { const tools = await api.get<Tool[]>(`/admin/mcp/servers/${encodeURIComponent(server.id)}/tools`); if (request === version.current) setCatalog(tools); }
    catch (exception) { if (request === version.current) toast(friendly(exception), "error"); }
    finally { if (request === version.current) setBusy(false); }
  }
  return <section className="stack gap-3"><div className="row between"><h2>MCP servers</h2>{compact && <Link to="/admin/mcp">Configure MCP servers →</Link>}</div>
    <p className="small muted">Connect remote tools using a server URL, categories and encrypted credentials. Configure matching MCP categories on each agent to give it access. Tool discovery reads the remote catalog without calling a tool.</p>
    {!compact && <ResourceManager resource="mcp-servers" label="MCP server" initialOpen />}
    {!servers.data ? <Loading error={servers.error} /> : !servers.data.length ? <Empty>No MCP servers configured. Create a server to connect remote tools.</Empty> : <div className="panel stack">{servers.data.map((server) => <div className="source-update" key={server.id}><div className="row between"><div><b>{server.name}</b><div className="small muted">{server.enabled ? "Enabled" : "Disabled"} · {server.read_only ? "Read-only agent calls allowed" : "Agent calls blocked"} · {server.categories.join(", ") || "No categories configured"}</div></div><Button variant="outline" disabled={busy} onClick={() => browse(server)}>{busy && selected === server.id ? "Connecting…" : "Browse this server’s tools"}</Button></div></div>)}</div>}
    {catalog && <section className="panel stack" aria-label="MCP tool catalog"><h3>{servers.data?.find((server) => server.id === selected)?.name} tools</h3>{catalog.map((tool, index) => <div className="source-update" key={`${tool.name}:${index}`}><b>{tool.name}</b><p className="small muted">{tool.description}</p></div>)}{!catalog.length && <Empty>This server returned no tools.</Empty>}</section>}
  </section>;
}
