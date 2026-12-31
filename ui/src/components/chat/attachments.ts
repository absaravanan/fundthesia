import { token } from '../../api';
import { apiUrl } from '../../workspace';

// Ather's progress-aware upload handshake, using Fundthesia's private raw-file endpoint.
export function uploadChatFile(file: File, progress?: (percent: number) => void): Promise<{status: string; data: {download_url: string; meta: Record<string, unknown>}}> {
  const target = apiUrl(`/chat-attachments/upload?filename=${encodeURIComponent(file.name)}`);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', target);
    xhr.setRequestHeader('Authorization', `Bearer ${token()}`);
    xhr.setRequestHeader('Content-Type', file.type || 'application/octet-stream');
    xhr.upload.onprogress = event => { if (event.lengthComputable) progress?.(Math.round(event.loaded / event.total * 100)); };
    xhr.onerror = () => reject(new Error('Attachment upload failed'));
    xhr.onload = () => {
      if (xhr.status < 200 || xhr.status >= 300) { reject(new Error(`Attachment upload failed (${xhr.status})`)); return; }
      try { resolve(JSON.parse(xhr.responseText)); } catch { reject(new Error('Invalid upload response')); }
    };
    xhr.send(file);
  });
}

export async function uploadFormFile(form: FormData, progress?: (percent: number) => void) {
  const file = Array.from(form.values()).find(value => value instanceof File);
  if (!(file instanceof File)) throw new Error('Select a file');
  return uploadChatFile(file, progress);
}
