import { appPath } from "../appPath";
import { Check, ChevronDown, LayoutGrid } from "lucide-react";
import { Menu } from "../components/ui";
import { useApp } from "../context";
import { workspaceHref } from "../workspace";

export function WorkspaceSwitcher() {
  const { configuration, workspaces } = useApp();
  if (!configuration) return null;
  const current = configuration.workspace;
  const choices = (workspaces ?? []).filter((workspace) => workspace.status === "active" || workspace.id === current.id);
  if (!choices.some((workspace) => workspace.id === current.id)) choices.unshift({ ...current, role: configuration.me.role, read_only: configuration.me.read_only });
  return <div className="workspace-switcher">
    <Menu ariaLabel="Switch workspace" label={<>
      <span className="workspace-avatar" aria-hidden="true">{current.name.slice(0, 1).toUpperCase()}</span>
      <span className="workspace-identity"><strong>{current.name}</strong><span>Workspace{current.status === "archived" ? " · Archived" : ""}</span></span>
      <ChevronDown size={14} aria-hidden="true" />
    </>}>
      {(close) => <>
        <div className="workspace-menu-label">Your workspaces</div>
        {choices.map((workspace) => <a key={workspace.id} role="menuitemradio" aria-checked={workspace.id === current.id} href={workspaceHref(workspace.id)} onClick={(event) => { if (workspace.id === current.id) event.preventDefault(); close(); }}>
          <span className="workspace-avatar" aria-hidden="true">{workspace.name.slice(0, 1).toUpperCase()}</span><span className="workspace-option-name">{workspace.name}{workspace.status === "archived" && <small>Archived</small>}</span>{workspace.id === current.id && <Check size={14} aria-hidden="true" />}
        </a>)}
        <div className="workspace-menu-divider" />
        <a href={appPath("/workspaces")} role="menuitem" onClick={close}><LayoutGrid size={15} aria-hidden="true" />Manage workspaces</a>
      </>}
    </Menu>
  </div>;
}
