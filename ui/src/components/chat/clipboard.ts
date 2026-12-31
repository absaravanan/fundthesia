// Reused from Ather frontend/src/components/chat/clipboard.ts; adapted imports.
type ClipboardFileItem = {
  kind: string;
  type: string;
  getAsFile: () => File | null;
};

type ClipboardDataLike = {
  items?: ArrayLike<ClipboardFileItem> | null;
} | null | undefined;

export function extractClipboardImageFiles(clipboardData: ClipboardDataLike): File[] {
  if (!clipboardData?.items) return [];

  return Array.from(clipboardData.items).flatMap((item) => {
    if (item.kind !== 'file' || !item.type.startsWith('image/')) {
      return [];
    }

    const file = item.getAsFile();
    return file ? [file] : [];
  });
}
