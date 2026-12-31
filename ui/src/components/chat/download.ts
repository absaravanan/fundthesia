import { appPath, appRoute } from "../../appPath";
import { token } from "../../api";
// Ather's blob-download interaction, with Fundthesia's scoped authorization.
export async function downloadAsset(url: string, fallbackName = "file") {
  const target = new URL(url, window.location.origin);
  if (target.origin !== window.location.origin || !appRoute(target.pathname).startsWith('/api/')) throw new Error("Attachment URL is not a local authorized download");
  target.pathname = appPath(target.pathname);
  const response = await fetch(target.href, { headers: { Authorization: `Bearer ${token()}` } });
  if (!response.ok) throw new Error("Attachment is unavailable");
  const blobUrl = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = blobUrl; anchor.download = fallbackName; anchor.click(); URL.revokeObjectURL(blobUrl);
}
