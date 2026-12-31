import { afterEach, expect, it, vi } from "vitest";
import { appPath, appRoute } from "../appPath";
import { apiUrl, routeWorkspace, workspaceBase, workspaceHref } from "../workspace";
afterEach(() => vi.unstubAllEnvs());
it("keeps workspace navigation and API requests under the deployment prefix", () => {
  vi.stubEnv("BASE_URL", "/fundthesia/");
  expect(routeWorkspace("/fundthesia/w/frontier/intel")).toBe("frontier");
  expect(workspaceBase("/fundthesia/w/frontier/intel")).toBe("/fundthesia/w/frontier");
  expect(workspaceBase("/fundthesia/login")).toBe("/fundthesia");
  expect(workspaceHref("frontier", "/intel/reports")).toBe("/fundthesia/w/frontier/intel/reports");
  expect(apiUrl("/auth/me", "/fundthesia/w/frontier/intel")).toBe("/fundthesia/api/auth/me");
  expect(apiUrl("/intel/feed", "/fundthesia/w/frontier/intel")).toBe("/fundthesia/api/workspaces/frontier/intel/feed");
  expect(appRoute("/fundthesia/login")).toBe("/login");
  expect(appPath("/fundthesia/login")).toBe("/fundthesia/login");
  expect(appRoute("/fundthesia-other")).toBe("/fundthesia-other");
});
it("preserves root deployments", () => {
  vi.stubEnv("BASE_URL", "/");
  expect(workspaceHref("frontier")).toBe("/w/frontier/intel");
  expect(apiUrl("/auth/me", "/login")).toBe("/api/auth/me");
});
