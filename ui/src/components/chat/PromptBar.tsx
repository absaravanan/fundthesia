// Reused from Ather frontend/src/components/chat/PromptBar.tsx; adapted imports.
import { useEffect, useRef, type ClipboardEvent as ReactClipboardEvent, type KeyboardEvent, type FormEvent, type MouseEvent as ReactMouseEvent } from 'react';
import { motion } from 'motion/react';
import { Square, FileText, Download, Upload, ArrowUp, X } from 'lucide-react';
import { extractClipboardImageFiles } from './clipboard';
import { downloadAsset } from './download';

export interface PendingFile {
  id: string;
  file: File;
  previewUrl?: string;
  isImage: boolean;
  uploadStatus: 'pending' | 'uploading' | 'done' | 'error';
  uploadResult?: {
    name: string;
    type: string;
    size: number;
    meta: Record<string, unknown>;
    url: string;
  };
}

export type AttachmentInput = FileList | File[] | null;

const ACCEPTED_ATTACHMENT_TYPES =
  'image/*,.csv,.xlsx,.xls,.xlsm,.pdf,.doc,.docx,.ppt,.pptx,.html,.htm,.wav,.mp3,.ogg,.tex,.latex,.txt,.md,.json,.xml,.yaml,.yml,.mp4,.mov,.avi,.mkv,.webm';

export function PromptBar({
  isActive,
  onClick,
  promptText,
  setPromptText,
  handleImageUpload,
  uploadedImages,
  removeImage,
  onSubmit,
  isResponding = false,
  onStop,
  onViewAllImages,
  setGalleryIsFromMessage,
  compact = false,
  disabled = false,
  uploadsInProgress = false,
  hasQueuedSubmit = false,
  focusToken = 0,
  focusSelectionMode = 'cursor-end',
}: {
  isActive: boolean;
  onClick: () => void;
  promptText: string;
  setPromptText: (text: string) => void;
  handleImageUpload: (files: AttachmentInput) => void;
  uploadedImages: PendingFile[];
  removeImage: (id: string) => void;
  onSubmit: () => void;
  isResponding?: boolean;
  onStop?: () => void;
  onViewAllImages?: () => void;
  setGalleryIsFromMessage: (val: boolean) => void;
  compact?: boolean;
  disabled?: boolean;
  uploadsInProgress?: boolean;
  hasQueuedSubmit?: boolean;
  focusToken?: number;
  focusSelectionMode?: 'cursor-end' | 'select-all';
}) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const compactInputRef = useRef<HTMLInputElement>(null);
  const expandedInputRef = useRef<HTMLTextAreaElement>(null);
  const initialPlaceholder = 'What needs to get done?';
  const disabledPlaceholder = isResponding
    ? 'Waiting for a response...'
    : 'Respond using the options above to continue...';

  const handleSubmit = () => {
    if (disabled || hasQueuedSubmit) return;
    if ((compact || isActive) && (promptText.trim() || uploadedImages.length > 0)) {
      onSubmit();
    }
  };

  const handleTextareaKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      handleSubmit();
    }
  };

  const handleInputKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
      event.preventDefault();
      handleSubmit();
    }
  };

  const handleFormSubmit = (e: FormEvent) => {
    e.preventDefault();
    handleSubmit();
  };

  const handlePaste = (
    event: ReactClipboardEvent<HTMLInputElement | HTMLTextAreaElement>,
  ) => {
    if (disabled) return;

    const imageFiles = extractClipboardImageFiles(event.clipboardData);
    if (imageFiles.length === 0) return;

    event.preventDefault();
    handleImageUpload(imageFiles);
  };

  const visibleImages = uploadedImages.slice(0, 8);
  const remainingCount = uploadedImages.length - 8;

  const canSend = promptText.trim() || uploadedImages.length > 0;
  const submitButtonTitle = hasQueuedSubmit
    ? 'Waiting for attachments to finish uploading'
    : uploadsInProgress
      ? 'Send now and automatically continue after uploads finish'
      : 'Send message';

  const handleDownloadAttachment = async (
    event: ReactMouseEvent<HTMLButtonElement>,
    attachment: PendingFile,
  ) => {
    event.stopPropagation();
    const downloadUrl = attachment.uploadResult?.url;
    if (!downloadUrl) return;

    try {
      await downloadAsset(downloadUrl, attachment.file.name);
    } catch (error) {
      console.error('Download failed', error);
    }
  };

  const downloadPendingAttachment = async (attachment: PendingFile) => {
    const downloadUrl = attachment.uploadResult?.url;
    if (!downloadUrl) return;

    try {
      await downloadAsset(downloadUrl, attachment.file.name);
    } catch (error) {
      console.error('Download failed', error);
    }
  };

  useEffect(() => {
    if (disabled) return;
    const target = compact ? compactInputRef.current : expandedInputRef.current;
    if (!target) return;
    requestAnimationFrame(() => {
      target.focus();
      const length = target.value.length;
      if (focusSelectionMode === 'select-all') {
        target.setSelectionRange(0, length);
      } else {
        target.setSelectionRange(length, length);
      }
    });
  }, [compact, disabled, focusSelectionMode, focusToken]);

  if (compact) {
    return (
      <form onSubmit={handleFormSubmit} className="w-full py-[10px]" data-id="prompt-bar">
        <input ref={fileInputRef} type="file" accept={ACCEPTED_ATTACHMENT_TYPES} multiple className="hidden" data-id="prompt-bar-file-input" onChange={(e) => handleImageUpload(e.target.files)} />
        <div className="relative w-full rounded-[16px] bg-[var(--alias-surface-base)] shadow-[0_1px_2px_0_rgba(0,0,0,0.04),0_12px_32px_-16px_rgba(0,0,0,0.10)] transition-shadow focus-within:shadow-[0_1px_2px_0_rgba(0,0,0,0.04),0_16px_40px_-16px_rgba(0,0,0,0.14)]">
          <div aria-hidden="true" className="absolute inset-0 pointer-events-none rounded-[16px] border border-[var(--alias-border-subtle)]" />
          <div className="flex flex-col gap-[8px] p-[12px]">
            {uploadedImages.length > 0 && (
              <div className="flex flex-wrap gap-[6px]">
                {uploadedImages.map((attachment) => {
                  const isDone = attachment.uploadStatus === 'done' && !!attachment.uploadResult?.url;
                  return (
                    <div
                      key={attachment.id}
                      className={`group relative inline-flex items-center gap-[8px] rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] pl-[6px] pr-[26px] py-[5px] max-w-[220px] transition-colors hover:bg-[var(--alias-surface-subtle)] ${isDone ? 'cursor-pointer' : ''}`}
                      data-id={`prompt-bar-chip-${attachment.id}`}
                      onClick={() => void downloadPendingAttachment(attachment)}
                    >
                      <div className="relative shrink-0 size-[24px] overflow-hidden rounded-[6px] bg-[var(--alias-surface-subtle)] flex items-center justify-center">
                        {attachment.isImage && attachment.previewUrl ? (
                          <img src={attachment.previewUrl} alt={attachment.file.name} className="block size-full object-cover" />
                        ) : (
                          <FileText className="size-[13px] text-[var(--alias-text---icons-tertiary)]" />
                        )}
                        {attachment.uploadStatus !== 'done' && (
                          <div
                            className="absolute inset-0 flex items-center justify-center"
                            style={{ backgroundColor: 'color-mix(in oklch, var(--alias-surface-base) 65%, transparent)' }}
                          >
                            <div className="size-[11px] border-[1.5px] border-[var(--alias-text---icons-primary)] border-t-transparent rounded-full animate-spin" />
                          </div>
                        )}
                      </div>
                      <span className="truncate text-[12px] leading-[16px] font-['Inter',sans-serif] text-[var(--alias-text---icons-primary)]" title={attachment.file.name}>
                        {attachment.file.name}
                      </span>
                      {isDone && (
                        <button
                          type="button"
                          className="hidden group-hover:inline-flex absolute right-[22px] top-1/2 -translate-y-1/2 size-[18px] items-center justify-center rounded-full text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-base)] hover:text-[var(--alias-text---icons-primary)]"
                          data-id={`prompt-bar-download-${attachment.id}`}
                          onClick={(event) => void handleDownloadAttachment(event, attachment)}
                          aria-label={`Download ${attachment.file.name}`}
                        >
                          <Download className="size-[11px]" />
                        </button>
                      )}
                      <button
                        type="button"
                        className="absolute right-[6px] top-1/2 -translate-y-1/2 inline-flex size-[16px] items-center justify-center rounded-full text-[var(--alias-text---icons-tertiary)] transition-colors hover:bg-[var(--alias-surface-base)] hover:text-[var(--alias-text---icons-primary)]"
                        data-id={`prompt-bar-remove-${attachment.id}`}
                        onClick={(e) => { e.stopPropagation(); removeImage(attachment.id); }}
                        aria-label={`Remove ${attachment.file.name}`}
                      >
                        <X className="size-[11px]" strokeWidth={2} />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="flex items-center gap-[10px] w-full">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                data-id="prompt-bar-attach"
                className="inline-flex items-center justify-center size-[30px] shrink-0 rounded-full text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] transition-colors"
                aria-label="Attach files"
                title="Attach files"
              >
                <Upload className="size-[15px]" strokeWidth={1.75} />
              </button>

              <input
                ref={compactInputRef}
                type="text"
                value={promptText}
                onChange={(e) => { if (!disabled) setPromptText(e.target.value); }}
                onKeyDown={handleInputKeyDown}
                onPaste={handlePaste}
                placeholder={disabled ? disabledPlaceholder : 'What do you need done?'}
                disabled={disabled}
                className={`flex-1 min-w-0 h-[28px] bg-transparent border-none outline-none font-['Inter',sans-serif] font-normal text-[14px] leading-[20px] text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
                data-id="prompt-bar-input"
                autoFocus={!disabled}
              />

              {uploadedImages.length > 0 && (
                <span className="font-['Inter',sans-serif] font-medium text-[11px] text-[var(--alias-text---icons-tertiary)] tabular-nums shrink-0">
                  {uploadedImages.length} attached
                </span>
              )}

              {isResponding ? (
                <button
                  type="button"
                  className="inline-flex items-center justify-center size-[30px] shrink-0 rounded-full bg-[var(--alias-text---icons-primary)] text-[var(--alias-text---icons-inverse)] cursor-pointer hover:opacity-90 transition-[opacity,transform] duration-150 active:scale-[0.94]"
                  data-id="prompt-bar-stop"
                  onClick={() => onStop?.()}
                  aria-label="Stop response"
                  title="Stop response"
                >
                  <Square className="size-[11px] fill-current" />
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={disabled || !canSend || hasQueuedSubmit}
                  data-id="prompt-bar-submit"
                  className="inline-flex items-center justify-center size-[30px] shrink-0 rounded-full bg-[var(--alias-text---icons-primary)] text-[var(--alias-text---icons-inverse)] transition-[opacity,transform] duration-150 active:scale-[0.94] enabled:cursor-pointer enabled:hover:opacity-90 disabled:opacity-25 disabled:cursor-not-allowed"
                  aria-label={submitButtonTitle}
                  title={submitButtonTitle}
                >
                  {hasQueuedSubmit ? (
                    <div className="size-[13px] rounded-full border-2 border-[var(--alias-text---icons-inverse)] border-t-transparent animate-spin" />
                  ) : (
                    <ArrowUp className="size-[15px]" strokeWidth={2.5} />
                  )}
                </button>
              )}
            </div>
          </div>
        </div>
      </form>
    );
  }

  return (
    <motion.div
      className={`bg-[var(--alias-surface-base)] relative rounded-[16px] shrink-0 w-full cursor-text transition-all shadow-[0_1px_2px_0_rgba(0,0,0,0.04),0_12px_32px_-16px_rgba(0,0,0,0.12)] ${isActive ? 'ring-1 ring-[var(--alias-text---icons-primary)]/12' : ''}`}
      data-id="prompt-bar"
      onClick={onClick}
      transition={{ duration: 0.2 }}
    >
      <div aria-hidden="true" className="absolute border border-[var(--alias-border-subtle)] border-solid inset-0 pointer-events-none rounded-[16px]" />
      <div className="size-full">
        <div className="box-border content-stretch flex flex-col gap-[8px] items-start p-[16px] relative w-full">
          {uploadedImages.length > 0 && (
            <div className="flex gap-[8px] flex-wrap w-full">
              {visibleImages.map((image) => (
                <motion.div
                  key={image.id}
                  className={`relative w-[80px] h-[80px] rounded-[8px] overflow-hidden border border-[var(--alias-border-subtle)] group ${
                    image.uploadStatus === 'done' && image.uploadResult?.url ? 'cursor-pointer' : ''
                  }`}
                  data-id={`prompt-bar-image-${image.id}`}
                  onClick={() => void downloadPendingAttachment(image)}
                  initial={{ opacity: 0, scale: 0.8 }}
                  animate={{ opacity: 1, scale: 1 }}
                  transition={{ duration: 0.2 }}
                >
                  {image.isImage && image.previewUrl ? (
                    <img src={image.previewUrl} alt={image.file.name} className="w-full h-full object-cover" />
                  ) : (
                    <div className="w-full h-full bg-[var(--alias-surface-subtle)] flex flex-col items-center justify-center gap-1 px-1">
                      <FileText className="size-5 text-[var(--alias-text---icons-tertiary)]" />
                      <span className="text-[8px] text-[var(--alias-text---icons-tertiary)] font-['Inter',sans-serif] font-medium uppercase">{image.file.name.split('.').pop()}</span>
                    </div>
                  )}
                  {image.uploadStatus !== 'done' && (
                    <div
                      className="absolute inset-0 flex items-center justify-center rounded-[8px]"
                      style={{ backgroundColor: 'color-mix(in oklch, var(--alias-surface-base) 65%, transparent)' }}
                    >
                      <div className="size-5 border-2 border-[var(--alias-border-focus)] border-t-transparent rounded-full animate-spin" />
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={(event) => void handleDownloadAttachment(event, image)}
                    data-id={`prompt-bar-download-image-${image.id}`}
                    className={`absolute bottom-1 right-1 rounded-full bg-black/50 p-1 text-white transition-opacity ${
                      image.uploadStatus === 'done' && image.uploadResult?.url ? 'opacity-0 group-hover:opacity-100' : 'pointer-events-none opacity-0'
                    } ${image.uploadStatus === 'done' && image.uploadResult?.url ? 'cursor-pointer' : ''}`}
                    aria-label={`Download ${image.file.name}`}
                  >
                    <Download className="w-3 h-3" />
                  </button>
                  <button
                    onClick={(e) => { e.stopPropagation(); removeImage(image.id); }}
                    data-id={`prompt-bar-remove-image-${image.id}`}
                    className="absolute top-1 right-1 rounded-full bg-[var(--alias-fill-error-solid)] p-1 opacity-0 group-hover:opacity-100 transition-opacity"
                  >
                    <X className="w-3 h-3 text-white" />
                  </button>
                  <div className="absolute bottom-0 left-0 right-0 bg-gradient-to-t from-black/60 to-transparent p-1">
                    <p className="text-white text-[8px] truncate">{image.file.name}</p>
                  </div>
                </motion.div>
              ))}
              {remainingCount > 0 && (
                <div
                  className="relative w-[80px] h-[80px] rounded-[8px] overflow-hidden border border-[var(--alias-border-subtle)] bg-[var(--alias-text---icons-primary)] cursor-pointer hover:opacity-90 transition-colors"
                  data-id="prompt-bar-view-more"
                  onClick={(e) => {
                    e.stopPropagation();
                    setGalleryIsFromMessage(false);
                    onViewAllImages?.();
                  }}
                >
                  <div className="absolute inset-0 flex flex-col items-center justify-center px-2">
                    <p className="font-['Inter',sans-serif] font-medium text-white text-[11px] text-center leading-tight">
                      View {remainingCount} more
                    </p>
                  </div>
                </div>
              )}
            </div>
          )}
          {isActive ? (
            <textarea
              ref={expandedInputRef}
              className={`font-['Inter',sans-serif] font-normal min-h-[52px] leading-[20px] relative shrink-0 text-[var(--alias-text---icons-primary)] text-[14px] w-full bg-transparent border-none outline-none resize-none ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
              placeholder={disabled ? disabledPlaceholder : initialPlaceholder}
              value={promptText}
              data-id="prompt-bar-input"
              onChange={(e) => { if (!disabled) setPromptText(e.target.value); }}
              onKeyDown={handleTextareaKeyDown}
              onPaste={handlePaste}
              disabled={disabled}
              autoFocus={!disabled}
            />
          ) : (
            <div className="font-['Inter',sans-serif] font-normal h-[52px] leading-[20px] relative shrink-0 text-[var(--alias-text---icons-tertiary)] text-[14px] w-full">
              <p>{initialPlaceholder}</p>
            </div>
          )}
          <div className="box-border flex items-center justify-between gap-[12px] pt-[6px] relative shrink-0 w-full">
            <div className="flex items-center gap-[6px] min-w-0">
              <input ref={fileInputRef} type="file" accept={ACCEPTED_ATTACHMENT_TYPES} multiple className="hidden" data-id="prompt-bar-file-input" onChange={(e) => handleImageUpload(e.target.files)} />
              <button
                type="button"
                className="group inline-flex items-center justify-center size-[30px] shrink-0 rounded-full text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] transition-colors"
                data-id="prompt-bar-attach"
                onClick={(e) => { e.stopPropagation(); fileInputRef.current?.click(); }}
                aria-label="Attach files"
                title="Attach files"
              >
                <Upload className="size-[15px]" strokeWidth={1.75} />
              </button>
              {uploadedImages.length > 0 && (
                <span className="font-['Inter',sans-serif] font-medium text-[11px] text-[var(--alias-text---icons-tertiary)] tabular-nums">
                  {uploadedImages.length} attached
                </span>
              )}
            </div>

            {isResponding ? (
              <button
                type="button"
                className="inline-flex items-center justify-center size-[32px] shrink-0 rounded-full bg-[var(--alias-text---icons-primary)] text-[var(--alias-text---icons-inverse)] cursor-pointer hover:opacity-90 transition-[opacity,transform] duration-150 active:scale-[0.94]"
                data-id="prompt-bar-stop"
                onClick={(e) => { e.stopPropagation(); onStop?.(); }}
                aria-label="Stop response"
                title="Stop response"
              >
                <Square className="size-[12px] fill-current" />
              </button>
            ) : (
              <button
                type="button"
                disabled={!(isActive && canSend) || disabled || hasQueuedSubmit}
                className="inline-flex items-center justify-center size-[32px] shrink-0 rounded-full bg-[var(--alias-text---icons-primary)] text-[var(--alias-text---icons-inverse)] transition-[opacity,transform] duration-150 active:scale-[0.94] enabled:cursor-pointer enabled:hover:opacity-90 disabled:opacity-25 disabled:cursor-not-allowed"
                data-id="prompt-bar-submit"
                onClick={(e) => { e.stopPropagation(); handleSubmit(); }}
                aria-label={submitButtonTitle}
                title={submitButtonTitle}
              >
                {hasQueuedSubmit ? (
                  <div className="size-[14px] rounded-full border-2 border-[var(--alias-text---icons-inverse)] border-t-transparent animate-spin" />
                ) : (
                  <ArrowUp className="size-[16px]" strokeWidth={2.5} />
                )}
              </button>
            )}
          </div>
        </div>
      </div>
    </motion.div>
  );
}
