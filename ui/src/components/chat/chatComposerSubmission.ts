// Reused from Ather frontend/src/components/chat/chatComposerSubmission.ts; adapted imports.
import type { PendingFile } from './PromptBar';

export function hasInProgressUploads(files: PendingFile[]) {
  return files.some((file) => file.uploadStatus === 'pending' || file.uploadStatus === 'uploading');
}

export function hasFailedUploads(files: PendingFile[]) {
  return files.some((file) => file.uploadStatus === 'error');
}

export function areAllUploadsReady(files: PendingFile[]) {
  return files.every((file) => file.uploadStatus === 'done' && !!file.uploadResult?.url);
}

export function canAutoSendQueuedSubmission(files: PendingFile[]) {
  return !hasInProgressUploads(files) && !hasFailedUploads(files) && areAllUploadsReady(files);
}

export function buildMessageWithAttachments(text: string, files: PendingFile[]) {
  const trimmedText = text.trim();
  const attachmentUrls = files
    .filter((file) => file.uploadStatus === 'done' && file.uploadResult?.url)
    .map((file) => file.uploadResult!.url);

  if (attachmentUrls.length === 0) {
    return trimmedText;
  }

  const attachmentBlock = `Attached file(s):\n${attachmentUrls.join('\n')}`;
  return trimmedText ? `${trimmedText}\n\n${attachmentBlock}` : attachmentBlock;
}
