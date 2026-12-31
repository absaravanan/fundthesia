import { Component, type ReactNode } from "react";

/** A failed page must leave the navigation and a recovery action available. */
export class PageBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (this.state.failed) return <div role="alert" className="panel stack">
      <h1 className="page">This page could not open</h1>
      <p className="muted">The app may have been updated, or the connection was interrupted. Reload to try again.</p>
      <button className="primary" onClick={() => window.location.reload()}>Reload page</button>
    </div>;
    return this.props.children;
  }
}
