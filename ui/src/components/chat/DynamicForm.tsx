// Reused from Ather packages/chat-components/src/DynamicForm.tsx (ISC).
import React, { useState, useRef, useEffect, useCallback } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Card, CardHeader, CardTitle } from "../ui/card";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Textarea } from "../ui/textarea";
import { Badge } from "../ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../ui/select";
import { Checkbox } from "../ui/checkbox";
import { RadioGroup, RadioGroupItem } from "../ui/radio-group";
import { Label } from "../ui/label";
import { Progress } from "../ui/progress";
import {
  CheckCircle,
  Loader2,
  Send,
  AlertCircle,
  Upload,
  File,
  X,
  Plus,
  Pencil,
  Trash2,
  ChevronLeft,
  ChevronRight,
  Maximize2,
} from "lucide-react";
import { cn } from "../ui/utils";

/* ------------------------------------------------------------------ */
/*  Types                                                              */
/* ------------------------------------------------------------------ */

interface FieldOption {
  id: string;
  label: string;
  description?: string;
}

interface TodoItem {
  id: string;
  content: string;
  status: "pending" | "completed";
}

type MediaType = "image" | "video" | "mixed";

interface MediaApprovalValue {
  decision: "approved" | "needs_modification" | null;
  feedback: string;
  media_urls: string[];
  media_type: MediaType;
}

interface MediaPreviewState {
  url: string;
  type: "image" | "video";
}

interface MediaSelectValue {
  selected_urls: string[];
  media_urls: string[];
  media_type: MediaType;
}

export interface DynamicFormField {
  id: string;
  type:
    | "text"
    | "textarea"
    | "number"
    | "select"
    | "multiselect"
    | "checkbox"
    | "radio"
    | "approval"
    | "media_approval"
    | "media_select"
    | "todo_list"
    | "file";
  label?: string;
  description?: string;
  placeholder?: string;
  required?: boolean;
  default_value?: unknown;
  options?: FieldOption[];
  items?: TodoItem[];
  accept?: string;
  multiple?: boolean;
  media_urls?: string[];
  media_type?: MediaType;
  approve_label?: string;
  reject_label?: string;
  feedback_label?: string;
  feedback_placeholder?: string;
  min_select?: number;
  max_select?: number;
}

export interface DynamicFormProps {
  workspaceId: string;
  userId: string;
  email: string;
  conversationId: string;
  messageId?: string;
  isActive: boolean;
  embedded?: boolean;
  submitted?: boolean;
  submittedValues?: Record<string, unknown>;
  uiProps: {
    title?: string;
    description?: string;
    fields?: DynamicFormField[];
    submit_button_text?: string;
    cancel_button_text?: string;
    _componentName?: string;
    [key: string]: unknown;
  };
  meta?: Record<string, unknown>;
  onSubmit: (
    values: Record<string, unknown>,
    message?: string,
  ) => Promise<void> | void;
  onFileUpload?: (
    formData: FormData,
    onProgress?: (percent: number) => void,
  ) => Promise<{ status: string; data?: { download_url: string } }>;
  /** Resolves a path to the full API URL (e.g. /workspaces/... -> https://host/ather/api/v1/workspaces/...) */
  apiUrl?: (path: string) => string;
}

/* ------------------------------------------------------------------ */
/*  File-upload state                                                  */
/* ------------------------------------------------------------------ */

interface FileUploadState {
  isUploading: boolean;
  progress: number;
  fileName: string | null;
  error: string | null;
}

function stripWrappingCodeFence(text: string): string {
  const match = text.match(/^```(?:markdown)?\s*\n([\s\S]*?)\n\s*```\s*$/);
  return match ? match[1] : text;
}

function DescriptionMarkdown({
  content,
  className,
}: {
  content?: string;
  className?: string;
}) {
  if (!content?.trim()) return null;

  return (
    <div className={cn("break-words text-inherit", className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          p: ({ node: _node, className: childClassName, ...props }) => (
            <p className={cn("my-0 leading-snug", childClassName)} {...props} />
          ),
          ul: ({ node: _node, className: childClassName, ...props }) => (
            <ul className={cn("my-1 list-disc pl-4", childClassName)} {...props} />
          ),
          ol: ({ node: _node, className: childClassName, ...props }) => (
            <ol className={cn("my-1 list-decimal pl-4", childClassName)} {...props} />
          ),
          li: ({ node: _node, className: childClassName, ...props }) => (
            <li className={cn("my-0.5", childClassName)} {...props} />
          ),
          strong: ({ node: _node, className: childClassName, ...props }) => (
            <strong className={cn("font-semibold text-foreground", childClassName)} {...props} />
          ),
          em: ({ node: _node, className: childClassName, ...props }) => (
            <em className={cn("italic", childClassName)} {...props} />
          ),
          code: ({ node: _node, className: childClassName, ...props }) => (
            <code
              className={cn(
                "rounded bg-muted px-1 py-0.5 font-mono text-[0.95em]",
                childClassName,
              )}
              {...props}
            />
          ),
          pre: ({ node: _node, className: childClassName, ...props }) => (
            <pre
              className={cn(
                "my-1 overflow-x-auto rounded-md bg-muted px-2 py-1.5 font-mono text-[10px] leading-relaxed",
                childClassName,
              )}
              {...props}
            />
          ),
          a: ({ node: _node, className: childClassName, ...props }) => (
            <a
              className={cn("text-primary underline underline-offset-2 break-all", childClassName)}
              rel="noreferrer"
              target="_blank"
              {...props}
            />
          ),
          blockquote: ({ node: _node, className: childClassName, ...props }) => (
            <blockquote
              className={cn("my-1 border-l-2 border-border pl-3 italic", childClassName)}
              {...props}
            />
          ),
        }}
      >
        {stripWrappingCodeFence(content)}
      </ReactMarkdown>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Component                                                          */
/* ------------------------------------------------------------------ */

export function DynamicForm(props: DynamicFormProps) {
  const {
    embedded,
    submitted,
    submittedValues,
    uiProps,
    onSubmit,
    onFileUpload,
  } = props;

  const title = uiProps.title;
  const description = uiProps.description;
  const fields: DynamicFormField[] = (uiProps.fields ?? []) as DynamicFormField[];
  const submitText = uiProps.submit_button_text ?? "Submit";
  const cancelText = uiProps.cancel_button_text;

  const getTextValue = (value: unknown, fallback = ""): string => {
    if (typeof value === "string") return value;
    if (typeof value === "number" || typeof value === "boolean") return String(value);
    if (value && typeof value === "object") {
      const obj = value as Record<string, unknown>;
      if (typeof obj.label === "string") return obj.label;
      if (typeof obj.text === "string") return obj.text;
      if (typeof obj.value === "string") return obj.value;
    }
    return fallback;
  };

  const normalizeMediaUrls = (raw: unknown): string[] => {
    if (Array.isArray(raw)) {
      return raw.filter((item): item is string => typeof item === "string" && item.trim().length > 0);
    }
    if (typeof raw === "string" && raw.trim().length > 0) {
      const maybeJson = raw.trim();
      if (maybeJson.startsWith("[") && maybeJson.endsWith("]")) {
        try {
          const parsed = JSON.parse(maybeJson);
          if (Array.isArray(parsed)) {
            return parsed.filter(
              (item): item is string => typeof item === "string" && item.trim().length > 0,
            );
          }
        } catch {
          // Fall back to comma/newline split below.
        }
      }
      return maybeJson
        .split(/[\n,]/)
        .map((part) => part.trim())
        .filter(Boolean);
    }
    return [];
  };

  const inferMediaTypeFromUrl = (url: string): "image" | "video" => {
    const cleanUrl = (url || "").split("?")[0].toLowerCase();
    const videoExts = [".mp4", ".mov", ".webm", ".m4v", ".avi", ".mkv"];
    const imageExts = [".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic"];
    if (videoExts.some((ext) => cleanUrl.endsWith(ext))) return "video";
    if (imageExts.some((ext) => cleanUrl.endsWith(ext))) return "image";
    return "image";
  };

  /* ---- initial values ---- */
  const getInitialValues = (): Record<string, unknown> => {
    if (submittedValues) return { ...submittedValues };
    const values: Record<string, unknown> = {};
    fields.forEach((field) => {
      if (field.default_value !== undefined) {
        values[field.id] = field.default_value;
      } else if (field.type === "checkbox" || field.type === "multiselect") {
        values[field.id] = [];
      } else if (field.type === "todo_list" && field.items) {
        values[field.id] = field.items.map((item) => ({ ...item }));
      } else if (field.type === "approval") {
        values[field.id] = null;
      } else if (field.type === "media_approval") {
        const mediaUrls = normalizeMediaUrls(field.media_urls);
        values[field.id] = {
          decision: null,
          feedback: "",
          media_urls: mediaUrls,
          media_type: field.media_type ?? "mixed",
        } as MediaApprovalValue;
      } else if (field.type === "media_select") {
        const mediaUrls = normalizeMediaUrls(field.media_urls);
        values[field.id] = {
          selected_urls: [],
          media_urls: mediaUrls,
          media_type: field.media_type ?? "mixed",
        } as MediaSelectValue;
      } else {
        values[field.id] = "";
      }
    });
    return values;
  };

  const [formValues, setFormValues] = useState<Record<string, unknown>>(getInitialValues);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isSubmitted, setIsSubmitted] = useState(submitted ?? false);
  const [submittedData, setSubmittedData] = useState<Record<string, unknown> | null>(
    submittedValues ?? null,
  );

  const [editingTodoId, setEditingTodoId] = useState<string | null>(null);
  const [editingTodoContent, setEditingTodoContent] = useState("");
  const [newTodoInputs, setNewTodoInputs] = useState<Record<string, string>>({});

  const [fileUploadState, setFileUploadState] = useState<Record<string, FileUploadState>>({});
  const [mediaPreview, setMediaPreview] = useState<MediaPreviewState | null>(null);
  const [carouselIndices, setCarouselIndices] = useState<Record<string, number>>({});
  const [mediaLoading, setMediaLoading] = useState<Record<string, boolean>>({});

  /* ---- scroll-fade detection ---- */
  const scrollRef = useRef<HTMLDivElement>(null);
  const [canScrollUp, setCanScrollUp] = useState(false);
  const [canScrollDown, setCanScrollDown] = useState(false);

  const checkScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    const threshold = 4;
    setCanScrollUp(el.scrollTop > threshold);
    setCanScrollDown(el.scrollTop + el.clientHeight < el.scrollHeight - threshold);
  }, []);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const raf = requestAnimationFrame(checkScroll);
    el.addEventListener("scroll", checkScroll, { passive: true });
    const ro = new ResizeObserver(checkScroll);
    ro.observe(el);
    const mo = new MutationObserver(checkScroll);
    mo.observe(el, { childList: true, subtree: true });
    return () => {
      cancelAnimationFrame(raf);
      el.removeEventListener("scroll", checkScroll);
      ro.disconnect();
      mo.disconnect();
    };
  }, [checkScroll, isSubmitted, isLoading]);

  useEffect(() => {
    if (error && scrollRef.current) {
      scrollRef.current.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
    }
  }, [error]);

  /* ---- field change helpers ---- */

  const handleFieldChange = (fieldId: string, value: unknown) => {
    setFormValues((prev) => ({ ...prev, [fieldId]: value }));
    setError(null);
  };

  const handleCheckboxChange = (fieldId: string, optionId: string, checked: boolean) => {
    setFormValues((prev) => {
      const cur = (prev[fieldId] as string[]) || [];
      return {
        ...prev,
        [fieldId]: checked ? [...cur, optionId] : cur.filter((id) => id !== optionId),
      };
    });
  };

  /* ---- todo helpers ---- */

  const handleTodoToggle = (fieldId: string, itemId: string) => {
    setFormValues((prev) => {
      const items = (prev[fieldId] as TodoItem[]) || [];
      return {
        ...prev,
        [fieldId]: items.map((item) =>
          item.id === itemId
            ? { ...item, status: item.status === "completed" ? "pending" : "completed" }
            : item,
        ),
      };
    });
  };

  const handleTodoEdit = (fieldId: string, itemId: string, newContent: string) => {
    setFormValues((prev) => {
      const items = (prev[fieldId] as TodoItem[]) || [];
      return {
        ...prev,
        [fieldId]: items.map((item) =>
          item.id === itemId ? { ...item, content: newContent } : item,
        ),
      };
    });
  };

  const handleTodoAdd = (fieldId: string, content: string) => {
    if (!content.trim()) return;
    const newItem: TodoItem = {
      id: `user_step_${Date.now()}`,
      content: content.trim(),
      status: "pending",
    };
    setFormValues((prev) => {
      const items = (prev[fieldId] as TodoItem[]) || [];
      return { ...prev, [fieldId]: [...items, newItem] };
    });
  };

  const handleTodoDelete = (fieldId: string, itemId: string) => {
    setFormValues((prev) => {
      const items = (prev[fieldId] as TodoItem[]) || [];
      return { ...prev, [fieldId]: items.filter((item) => item.id !== itemId) };
    });
  };

  /* ---- file upload ---- */

  const handleFileUpload = async (fieldId: string, files: FileList | null, multiple = false) => {
    if (!files || files.length === 0 || !onFileUpload) return;

    const totalFiles = files.length;

    setFileUploadState((prev) => ({
      ...prev,
      [fieldId]: { isUploading: true, progress: 0, fileName: null, error: null },
    }));

    try {
      const uploadedUrls: string[] = [];
      const fileNames: string[] = [];

      for (let i = 0; i < totalFiles; i++) {
        const file = files[i];
        const fd = new FormData();
        fd.append("file", file);

        setFileUploadState((prev) => ({
          ...prev,
          [fieldId]: { ...prev[fieldId], fileName: file.name },
        }));

        const fileBaseProgress = (i / totalFiles) * 100;
        const fileWeight = 100 / totalFiles;

        const result = await onFileUpload(fd, (percent: number) => {
          const overall = Math.round(fileBaseProgress + (percent / 100) * fileWeight);
          setFileUploadState((prev) => ({
            ...prev,
            [fieldId]: { ...prev[fieldId], progress: Math.min(overall, 99) },
          }));
        });

        if (result.status === "SUCCESS" && result.data?.download_url) {
          uploadedUrls.push(result.data.download_url);
          fileNames.push(file.name);
        } else {
          throw new Error("Upload failed");
        }
      }

      const value = multiple ? uploadedUrls : uploadedUrls[0];
      handleFieldChange(fieldId, value);

      setFileUploadState((prev) => ({
        ...prev,
        [fieldId]: {
          isUploading: false,
          progress: 100,
          fileName: multiple ? `${fileNames.length} file(s)` : fileNames[0],
          error: null,
        },
      }));
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Upload failed";
      console.error("File upload error:", err);
      setFileUploadState((prev) => ({
        ...prev,
        [fieldId]: { isUploading: false, progress: 0, fileName: null, error: msg },
      }));
    }
  };

  const handleFileClear = (fieldId: string) => {
    handleFieldChange(fieldId, "");
    setFileUploadState((prev) => ({
      ...prev,
      [fieldId]: { isUploading: false, progress: 0, fileName: null, error: null },
    }));
  };

  /* ---- field status text ---- */

  const getFieldStatusText = (field: DynamicFormField): string | null => {
    const value = formValues[field.id];
    switch (field.type) {
      case "text":
      case "textarea": {
        const s = value as string;
        return s && s.trim().length > 0 ? `Text entered (${s.length} characters)` : null;
      }
      case "number":
        return value !== "" && value !== null && value !== undefined
          ? `Value set: ${value}`
          : null;
      case "select": {
        if (!value) return null;
        const opt = field.options?.find((o) => o.id === value);
        return `Selected: ${opt?.label ?? value}`;
      }
      case "multiselect":
      case "checkbox": {
        const arr = value as string[];
        if (!Array.isArray(arr) || arr.length === 0) return null;
        const labels = arr.map((v) => {
          const o = field.options?.find((opt) => opt.id === v);
          return o?.label ?? v;
        });
        return `${arr.length} option(s) selected: ${labels.join(", ")}`;
      }
      case "radio": {
        if (!value) return null;
        const opt = field.options?.find((o) => o.id === value);
        return `Selected: ${opt?.label ?? value}`;
      }
      default:
        return null;
    }
  };

  /* ---- approval handler ---- */

  const handleApproval = async (fieldId: string, approved: boolean) => {
    const action = approved ? "approve" : "reject";
    handleFieldChange(fieldId, action);
    await submitForm(approved ? "Approve" : "Reject", { ...formValues, [fieldId]: action });
  };

  const handleMediaApprovalDecision = async (
    field: DynamicFormField,
    decision: "approved" | "needs_modification",
  ) => {
    const current = (formValues[field.id] as MediaApprovalValue | undefined) ?? {
      decision: null,
      feedback: "",
      media_urls: Array.isArray(field.media_urls) ? field.media_urls : [],
      media_type: field.media_type ?? "mixed",
    };
    const feedback = current.feedback?.trim() ?? "";

    if (decision === "needs_modification" && !feedback) {
      setError("Feedback is required when requesting modifications.");
      return;
    }

    const nextValue: MediaApprovalValue = {
      ...current,
      decision,
      feedback,
      media_urls: current.media_urls ?? (Array.isArray(field.media_urls) ? field.media_urls : []),
      media_type: current.media_type ?? field.media_type ?? "mixed",
    };
    handleFieldChange(field.id, nextValue);
    await submitForm(
      decision === "approved" ? "Approve" : "Needs Modification",
      { ...formValues, [field.id]: nextValue },
    );
  };

  /* ---- validation ---- */

  const validateForm = (): boolean => {
    for (const field of fields) {
      if (field.type === "media_select") {
        const msVal = formValues[field.id] as MediaSelectValue | undefined;
        const count = msVal?.selected_urls?.length ?? 0;
        const minSel = field.min_select ?? (field.required ? 1 : 0);
        const maxSel = field.max_select;
        if (minSel > 0 && count < minSel) {
          setError(`${field.label}: select at least ${minSel} item${minSel > 1 ? "s" : ""}`);
          return false;
        }
        if (maxSel !== undefined && count > maxSel) {
          setError(`${field.label}: select at most ${maxSel} item${maxSel > 1 ? "s" : ""}`);
          return false;
        }
        continue;
      }
      if (field.required) {
        const value = formValues[field.id];
        if (
          value === undefined ||
          value === null ||
          value === "" ||
          (Array.isArray(value) && value.length === 0)
        ) {
          setError(`${field.label} is required`);
          return false;
        }
      }
    }
    return true;
  };

  /* ---- submit ---- */

  const submitForm = async (userAction: string, values: Record<string, unknown>) => {
    setIsLoading(true);

    let preparedValues = values;
    const requestId =
      typeof uiProps.request_id === "string" && uiProps.request_id
        ? uiProps.request_id
        : undefined;
    const sessionId =
      typeof uiProps.session_id === "string" && uiProps.session_id
        ? uiProps.session_id
        : undefined;

    const resumePayload = {
      user_action: userAction,
      form_title: title,
      values: preparedValues,
      ...(requestId ? { request_id: requestId } : {}),
      ...(sessionId ? { session_id: sessionId } : {}),
    };

    const messageText = `User clicked "${userAction}" on form "${title}"`;

    try {
      preparedValues = await prepareSubmissionValues(values);
      resumePayload.values = preparedValues;
      await onSubmit(resumePayload, messageText);
      setSubmittedData({ user_action: userAction, values: preparedValues });
      setIsSubmitted(true);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Failed to submit form";
      console.error("DynamicForm submit error:", err);
      setError(msg);
    } finally {
      setIsLoading(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validateForm()) return;
    await submitForm(submitText, formValues);
  };

  const handleCancel = async () => {
    await submitForm(cancelText ?? "Cancel", formValues);
  };

  const prepareSubmissionValues = async (values: Record<string, unknown>) => {
    return values;
  };

  /* ================================================================ */
  /*  renderField                                                      */
  /* ================================================================ */

  const renderField = (field: DynamicFormField) => {
    switch (field.type) {
      case "text":
        return (
          <Input
            type="text"
            value={(formValues[field.id] as string) || ""}
            onChange={(e) => handleFieldChange(field.id, e.target.value)}
            placeholder={field.placeholder}
            className="bg-background w-full h-8 text-xs"
          />
        );

      case "textarea":
        return (
          <Textarea
            value={(formValues[field.id] as string) || ""}
            onChange={(e) => handleFieldChange(field.id, e.target.value)}
            placeholder={field.placeholder}
            className="bg-background min-h-[72px] w-full text-xs"
          />
        );

      case "number":
        return (
          <Input
            type="number"
            value={(formValues[field.id] as string) || ""}
            onChange={(e) =>
              handleFieldChange(field.id, e.target.value ? Number(e.target.value) : "")
            }
            placeholder={field.placeholder}
            className="bg-background w-full h-8 text-xs"
          />
        );

      case "select":
        return (
          <Select
            value={(formValues[field.id] as string) || ""}
            onValueChange={(value) => handleFieldChange(field.id, value)}
          >
            <SelectTrigger className="bg-background w-full h-8 text-xs">
              <SelectValue placeholder={field.placeholder || "Select an option..."} />
            </SelectTrigger>
            <SelectContent>
              {field.options?.map((option) => (
                <SelectItem key={option.id} value={option.id} className="text-xs">
                  {option.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        );

      case "multiselect":
      case "checkbox":
        return (
          <div className="space-y-0.5">
            {field.options?.map((option) => (
              <label
                key={option.id}
                className="flex items-start gap-2 cursor-pointer py-1 px-1.5 rounded hover:bg-muted/50 transition-colors"
              >
                <Checkbox
                  checked={((formValues[field.id] as string[]) || []).includes(option.id)}
                  onCheckedChange={(checked) =>
                    handleCheckboxChange(field.id, option.id, !!checked)
                  }
                  className="mt-0.5 h-3.5 w-3.5 border-[1.5px] border-muted-foreground/50"
                />
                <div className="flex-1">
                  <span className="text-xs font-medium">{option.label}</span>
                  {option.description && (
                    <DescriptionMarkdown
                      content={option.description}
                      className="mt-0.5 text-[11px] text-muted-foreground"
                    />
                  )}
                </div>
              </label>
            ))}
          </div>
        );

      case "radio":
        return (
          <RadioGroup
            value={(formValues[field.id] as string) || ""}
            onValueChange={(value) => handleFieldChange(field.id, value)}
            className="space-y-0.5"
          >
            {field.options?.map((option) => (
              <label
                key={option.id}
                className="flex items-start gap-2 cursor-pointer py-1 px-1.5 rounded hover:bg-muted/50 transition-colors"
              >
                <RadioGroupItem value={option.id} className="mt-0.5" />
                <div className="flex-1">
                  <span className="text-xs font-medium">{option.label}</span>
                  {option.description && (
                    <DescriptionMarkdown
                      content={option.description}
                      className="mt-0.5 text-[11px] text-muted-foreground"
                    />
                  )}
                </div>
              </label>
            ))}
          </RadioGroup>
        );

      case "approval":
        return null;

      case "media_approval": {
        const mediaValue = ((formValues[field.id] as MediaApprovalValue | undefined) ?? {
          decision: null,
          feedback: "",
          media_urls: normalizeMediaUrls(field.media_urls),
          media_type: field.media_type ?? "mixed",
        }) as MediaApprovalValue;
        const mediaUrls = normalizeMediaUrls(field.media_urls ?? mediaValue.media_urls);
        const feedbackLabel = field.feedback_label ?? "What should be changed?";
        const feedbackPlaceholder =
          field.feedback_placeholder ?? "Describe what needs to be modified.";
        const carouselIdx = carouselIndices[field.id] ?? 0;
        const hasMultipleMedia = mediaUrls.length > 1;

        return (
          <div className="space-y-3">
            {mediaUrls.length > 0 && (
              <div className="relative rounded-md border border-border overflow-hidden bg-muted/20">
                {mediaLoading[field.id] && (
                  <div className="absolute inset-0 z-20 flex items-center justify-center bg-black/40">
                    <Loader2 className="w-6 h-6 text-white animate-spin" />
                  </div>
                )}
                {(() => {
                  const url = mediaUrls[carouselIdx] ?? mediaUrls[0];
                  const mediaType =
                    field.media_type && field.media_type !== "mixed"
                      ? field.media_type
                      : inferMediaTypeFromUrl(url);
                  return (
                    <button
                      type="button"
                      onClick={() => setMediaPreview({ url, type: mediaType })}
                      className="w-full text-left cursor-zoom-in"
                      title="Click to view full media"
                    >
                      {mediaType === "video" ? (
                        <video
                          src={url}
                          controls
                          className="w-full h-52 object-contain bg-black"
                          onLoadedData={() =>
                            setMediaLoading((prev) => ({ ...prev, [field.id]: false }))
                          }
                        />
                      ) : (
                        <img
                          src={url}
                          alt={`Generated media ${carouselIdx + 1}`}
                          className="w-full h-52 object-contain bg-black"
                          loading="lazy"
                          onLoad={() =>
                            setMediaLoading((prev) => ({ ...prev, [field.id]: false }))
                          }
                        />
                      )}
                    </button>
                  );
                })()}

                {hasMultipleMedia && (
                  <>
                    <button
                      type="button"
                      onClick={() =>
                        setCarouselIndices((prev) => {
                          const nextIndex =
                            (carouselIdx - 1 + mediaUrls.length) % mediaUrls.length;
                          setMediaLoading((prevLoading) => ({
                            ...prevLoading,
                            [field.id]: true,
                          }));
                          return {
                            ...prev,
                            [field.id]: nextIndex,
                          };
                        })
                      }
                      className="absolute left-1.5 top-1/2 -translate-y-1/2 w-7 h-7 rounded-full bg-black/50 hover:bg-black/70 text-white flex items-center justify-center transition-colors backdrop-blur-sm"
                      title="Previous"
                    >
                      <ChevronLeft className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setCarouselIndices((prev) => {
                          const nextIndex = (carouselIdx + 1) % mediaUrls.length;
                          setMediaLoading((prevLoading) => ({
                            ...prevLoading,
                            [field.id]: true,
                          }));
                          return {
                            ...prev,
                            [field.id]: nextIndex,
                          };
                        })
                      }
                      className="absolute right-1.5 top-1/2 -translate-y-1/2 w-7 h-7 rounded-full bg-black/50 hover:bg-black/70 text-white flex items-center justify-center transition-colors backdrop-blur-sm"
                      title="Next"
                    >
                      <ChevronRight className="w-4 h-4" />
                    </button>

                    <div className="absolute bottom-2 left-1/2 -translate-x-1/2 flex items-center gap-1.5 px-2 py-1 rounded-full bg-black/50 backdrop-blur-sm">
                      {mediaUrls.map((_, idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => {
                            setMediaLoading((prevLoading) => ({
                              ...prevLoading,
                              [field.id]: true,
                            }));
                            setCarouselIndices((prev) => ({ ...prev, [field.id]: idx }));
                          }}
                          className={`w-1.5 h-1.5 rounded-full transition-all ${
                            idx === carouselIdx
                              ? "bg-white w-3"
                              : "bg-white/50 hover:bg-white/75"
                          }`}
                          title={`Go to media ${idx + 1}`}
                        />
                      ))}
                    </div>

                    <div className="absolute top-2 right-2 px-2 py-0.5 rounded-full bg-black/50 backdrop-blur-sm text-white text-[10px] font-medium">
                      {carouselIdx + 1} / {mediaUrls.length}
                    </div>
                  </>
                )}
              </div>
            )}

            <div className="space-y-1">
              <Label className="text-xs font-medium">{feedbackLabel}</Label>
              <Textarea
                value={mediaValue.feedback || ""}
                onChange={(e) =>
                  handleFieldChange(field.id, {
                    ...mediaValue,
                    feedback: e.target.value,
                    media_urls: normalizeMediaUrls(mediaValue.media_urls ?? mediaUrls),
                    media_type: mediaValue.media_type ?? field.media_type ?? "mixed",
                  } as MediaApprovalValue)}
                placeholder={feedbackPlaceholder}
                className="bg-background min-h-[72px] w-full text-xs"
              />
            </div>
          </div>
        );
      }

      case "media_select": {
        const allMediaUrls = normalizeMediaUrls(field.media_urls ?? []);
        const selectValue = (formValues[field.id] as MediaSelectValue | undefined) ?? {
          selected_urls: [],
          media_urls: allMediaUrls,
          media_type: field.media_type ?? "mixed",
        };
        const selectedSet = new Set(selectValue.selected_urls);
        const minSelect = field.min_select ?? 0;
        const maxSelect = field.max_select ?? allMediaUrls.length;

        const toggleSelect = (url: string) => {
          const next = new Set(selectedSet);
          if (next.has(url)) {
            next.delete(url);
          } else {
            if (next.size >= maxSelect) return;
            next.add(url);
          }
          handleFieldChange(field.id, {
            ...selectValue,
            selected_urls: Array.from(next),
          } as MediaSelectValue);
        };

        const selectAll = () => {
          const capped = allMediaUrls.slice(0, maxSelect);
          handleFieldChange(field.id, {
            ...selectValue,
            selected_urls: capped,
          } as MediaSelectValue);
        };

        const deselectAll = () => {
          handleFieldChange(field.id, {
            ...selectValue,
            selected_urls: [],
          } as MediaSelectValue);
        };

        return (
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs text-muted-foreground">
                {selectedSet.size} of {allMediaUrls.length} selected
                {minSelect > 0 && ` (min ${minSelect})`}
                {maxSelect < allMediaUrls.length && ` (max ${maxSelect})`}
              </span>
              <div className="flex gap-1.5">
                <button
                  type="button"
                  onClick={selectAll}
                  className="text-[11px] text-primary hover:underline"
                >
                  Select all
                </button>
                <span className="text-muted-foreground text-[11px]">|</span>
                <button
                  type="button"
                  onClick={deselectAll}
                  className="text-[11px] text-primary hover:underline"
                >
                  Deselect all
                </button>
              </div>
            </div>

            <div className="grid grid-cols-3 sm:grid-cols-4 gap-2 max-h-[300px] overflow-y-auto rounded-md border border-border p-2 bg-muted/10">
              {allMediaUrls.map((url, idx) => {
                const isSelected = selectedSet.has(url);
                const mType =
                  field.media_type && field.media_type !== "mixed"
                    ? field.media_type
                    : inferMediaTypeFromUrl(url);

                return (
                  <div
                    key={idx}
                    className={`relative group cursor-pointer aspect-square rounded-md overflow-hidden border-2 transition-all ${
                      isSelected
                        ? "border-primary ring-1 ring-primary/30"
                        : "border-transparent hover:border-muted-foreground/30"
                    }`}
                    onClick={() => toggleSelect(url)}
                  >
                    {mType === "video" ? (
                      <video
                        src={url}
                        muted
                        className="w-full h-full object-cover bg-black"
                      />
                    ) : (
                      <img
                        src={url}
                        alt={`Media ${idx + 1}`}
                        className="w-full h-full object-cover bg-black"
                        loading="lazy"
                      />
                    )}

                    {isSelected && (
                      <div className="absolute top-1 right-1 w-5 h-5 rounded-full bg-primary text-primary-foreground flex items-center justify-center shadow-sm">
                        <CheckCircle className="w-3.5 h-3.5" />
                      </div>
                    )}

                    {!isSelected && (
                      <div className="absolute top-1 right-1 w-5 h-5 rounded-full border-2 border-white/70 bg-black/30 opacity-0 group-hover:opacity-100 transition-opacity" />
                    )}

                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setMediaPreview({ url, type: mType === "video" ? "video" : "image" });
                      }}
                      className="absolute bottom-1 right-1 w-6 h-6 rounded-md bg-black/50 hover:bg-black/70 text-white flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity backdrop-blur-sm"
                      title="Preview"
                    >
                      <Maximize2 className="w-3 h-3" />
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        );
      }

      case "todo_list": {
        const todoItems = (formValues[field.id] as TodoItem[]) || [];
        const completedCount = todoItems.filter((i) => i.status === "completed").length;
        const totalCount = todoItems.length;
        return (
          <div className="space-y-1.5">
            {totalCount > 0 && (
              <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                <CheckCircle className="w-3 h-3" />
                <span>
                  {completedCount} of {totalCount} completed
                </span>
              </div>
            )}
            <div className="space-y-0">
              {todoItems.map((item) => (
                <div
                  key={item.id}
                  className="flex items-start gap-2 py-1 px-1.5 rounded hover:bg-muted/30 transition-all group"
                >
                  <Checkbox
                    checked={item.status === "completed"}
                    onCheckedChange={() => handleTodoToggle(field.id, item.id)}
                    className="mt-0.5 h-3.5 w-3.5 rounded-full border-[1.5px] border-muted-foreground/50"
                  />
                  {editingTodoId === item.id ? (
                    <Input
                      type="text"
                      value={editingTodoContent}
                      onChange={(e) => setEditingTodoContent(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          handleTodoEdit(field.id, item.id, editingTodoContent);
                          setEditingTodoId(null);
                          setEditingTodoContent("");
                        } else if (e.key === "Escape") {
                          setEditingTodoId(null);
                          setEditingTodoContent("");
                        }
                      }}
                      onBlur={() => {
                        handleTodoEdit(field.id, item.id, editingTodoContent);
                        setEditingTodoId(null);
                        setEditingTodoContent("");
                      }}
                      autoFocus
                      className="flex-1 h-6 text-xs bg-background"
                    />
                  ) : (
                    <span
                      className={`text-xs flex-1 leading-snug ${
                        item.status === "completed" ? "line-through text-muted-foreground" : ""
                      }`}
                    >
                      {item.content}
                    </span>
                  )}
                  <div className="flex items-center gap-0.5 flex-shrink-0 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 transition-opacity">
                    {editingTodoId !== item.id && (
                      <>
                        <button
                          type="button"
                          onClick={() => {
                            setEditingTodoId(item.id);
                            setEditingTodoContent(item.content);
                          }}
                          className="p-1 rounded hover:bg-muted text-muted-foreground hover:text-foreground"
                          title="Edit step"
                        >
                          <Pencil className="w-3 h-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleTodoDelete(field.id, item.id)}
                          className="p-1 rounded hover:bg-destructive/10 text-muted-foreground hover:text-destructive"
                          title="Remove step"
                        >
                          <Trash2 className="w-3 h-3" />
                        </button>
                      </>
                    )}
                  </div>
                </div>
              ))}
            </div>
            <div className="flex items-center gap-1.5 pt-1">
              <Input
                type="text"
                value={newTodoInputs[field.id] || ""}
                onChange={(e) =>
                  setNewTodoInputs((prev) => ({ ...prev, [field.id]: e.target.value }))
                }
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    handleTodoAdd(field.id, newTodoInputs[field.id] || "");
                    setNewTodoInputs((prev) => ({ ...prev, [field.id]: "" }));
                  }
                }}
                placeholder="Ask for follow-up changes"
                className="flex-1 h-7 text-xs bg-muted/30 border-transparent hover:bg-muted/50 focus:bg-background transition-colors"
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={!(newTodoInputs[field.id] || "").trim()}
                onClick={() => {
                  handleTodoAdd(field.id, newTodoInputs[field.id] || "");
                  setNewTodoInputs((prev) => ({ ...prev, [field.id]: "" }));
                }}
                className="h-7 px-2"
              >
                <Plus className="w-3.5 h-3.5" />
              </Button>
            </div>
          </div>
        );
      }

      case "file": {
        const uploadState: FileUploadState = fileUploadState[field.id] || {
          isUploading: false,
          progress: 0,
          fileName: null,
          error: null,
        };
        const val = formValues[field.id];
        const hasFile: boolean =
          !!val &&
          (typeof val === "string" ? val.length > 0 : Array.isArray(val) && val.length > 0);

        return (
          <div className="space-y-2">
            {!hasFile && !uploadState.isUploading && (
              <label className="flex flex-col items-center justify-center w-full h-32 border border-dashed rounded-lg cursor-pointer bg-muted/20 hover:bg-muted/40 transition-all duration-200 border-border group">
                <div className="flex flex-col items-center justify-center pt-5 pb-6">
                  <Upload className="w-8 h-8 mb-2 text-muted-foreground group-hover:text-primary transition-colors" />
                  <p className="mb-1 text-sm text-muted-foreground">
                    <span className="font-semibold group-hover:text-foreground transition-colors sm:hidden">
                      Tap to upload
                    </span>
                    <span className="font-semibold group-hover:text-foreground transition-colors hidden sm:inline">
                      Click to upload
                    </span>{" "}
                    <span className="hidden sm:inline">or drag and drop</span>
                  </p>
                  {field.accept && (
                    <p className="text-xs text-muted-foreground/70">Accepted: {field.accept}</p>
                  )}
                </div>
                <input
                  type="file"
                  className="hidden"
                  accept={field.accept}
                  multiple={field.multiple}
                  onChange={(e) => handleFileUpload(field.id, e.target.files, field.multiple)}
                />
              </label>
            )}

            {uploadState.isUploading && (
              <div className="flex flex-col items-center justify-center w-full h-32 border rounded-lg bg-muted/20 border-border">
                <Loader2 className="w-7 h-7 mb-2 text-primary animate-spin" />
                <p className="text-sm text-muted-foreground">
                  Uploading {uploadState.fileName}...
                </p>
                <Progress value={uploadState.progress} className="w-48 mt-2.5 h-1.5" />
                <p className="text-xs text-muted-foreground/70 mt-1.5">
                  {uploadState.progress}%
                </p>
              </div>
            )}

            {hasFile && !uploadState.isUploading && (
              <div className="space-y-2">
                <div className="flex items-center space-x-2 text-emerald-600">
                  <CheckCircle className="w-4 h-4" />
                  <span className="text-sm font-medium">
                    {Array.isArray(val)
                      ? `${val.length} file(s) uploaded successfully`
                      : "File uploaded successfully"}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2 p-3 border rounded-lg bg-muted/30 border-border overflow-hidden">
                  <div className="flex items-center space-x-3 min-w-0 flex-1">
                    <div className="w-10 h-10 bg-muted rounded-md flex items-center justify-center flex-shrink-0">
                      <File className="w-5 h-5 text-muted-foreground" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium truncate">
                        {uploadState.fileName || "File uploaded"}
                      </p>
                      <p className="text-xs text-muted-foreground truncate">
                        {typeof val === "string" ? val : `${(val as string[]).length} file(s)`}
                      </p>
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => handleFileClear(field.id)}
                    className="text-muted-foreground hover:text-destructive transition-colors"
                  >
                    <X className="w-4 h-4" />
                  </Button>
                </div>
              </div>
            )}

            {uploadState.error && (
              <div className="flex items-center gap-2 text-destructive text-sm bg-destructive/5 border border-destructive/20 rounded-lg p-2.5">
                <AlertCircle className="w-4 h-4 flex-shrink-0" />
                <span>{uploadState.error}</span>
              </div>
            )}
          </div>
        );
      }

      default:
        return (
          <div className="text-sm text-muted-foreground">
            Unsupported field type: {field.type}
          </div>
        );
    }
  };

  /* ================================================================ */
  /*  Submitted value renderers (per field type)                       */
  /* ================================================================ */

  const renderSubmittedFieldValue = (field: DynamicFormField, value: unknown): React.ReactNode => {
    switch (field.type) {
      case "text":
      case "textarea": {
        const text = String(value ?? "");
        if (!text) return null;
        return (
          <p className="text-xs text-foreground/80 leading-relaxed whitespace-pre-wrap break-words">
            {text.length > 200 ? text.slice(0, 200) + "..." : text}
          </p>
        );
      }

      case "number":
        return (
          <Badge variant="secondary" className="text-xs font-normal w-fit">
            {String(value)}
          </Badge>
        );

      case "select":
      case "radio": {
        const opt = field.options?.find((o) => o.id === value);
        return (
          <Badge variant="secondary" className="text-xs font-normal w-fit">
            {opt?.label ?? String(value)}
          </Badge>
        );
      }

      case "multiselect":
      case "checkbox": {
        const arr = Array.isArray(value) ? value : [];
        if (arr.length === 0) return null;
        return (
          <div className="flex flex-wrap gap-1">
            {arr.map((v: string) => {
              const opt = field.options?.find((o) => o.id === v);
              return (
                <Badge key={v} variant="secondary" className="text-xs font-normal">
                  {opt?.label ?? v}
                </Badge>
              );
            })}
          </div>
        );
      }

      case "approval": {
        const approved = value === "approve";
        return (
          <Badge
            variant="secondary"
            className={`text-xs font-normal w-fit ${
              approved
                ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400"
                : "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400"
            }`}
          >
            {approved ? "Approved" : "Rejected"}
          </Badge>
        );
      }

      case "media_approval": {
        const maVal = value as MediaApprovalValue;
        const isApproved = maVal.decision === "approved";
        return (
          <div className="space-y-1.5">
            <Badge
              variant="secondary"
              className={`text-xs font-normal w-fit ${
                isApproved
                  ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400"
                  : "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400"
              }`}
            >
              {isApproved ? "Approved" : "Needs Modification"}
            </Badge>
            {maVal.feedback && (
              <p className="text-[11px] text-muted-foreground italic">
                &ldquo;{maVal.feedback}&rdquo;
              </p>
            )}
            {maVal.media_urls?.length > 0 && (
              <div className="flex gap-1 flex-wrap">
                {maVal.media_urls.slice(0, 4).map((url, i) => (
                  <div key={url + i} className="w-10 h-10 rounded border border-border overflow-hidden bg-muted">
                    {inferMediaTypeFromUrl(url) === "video" ? (
                      <video src={url} className="w-full h-full object-cover" muted />
                    ) : (
                      <img src={url} alt="" className="w-full h-full object-cover" loading="lazy" />
                    )}
                  </div>
                ))}
                {maVal.media_urls.length > 4 && (
                  <div className="w-10 h-10 rounded border border-border flex items-center justify-center bg-muted">
                    <span className="text-[10px] text-muted-foreground">+{maVal.media_urls.length - 4}</span>
                  </div>
                )}
              </div>
            )}
          </div>
        );
      }

      case "media_select": {
        const msVal = value as MediaSelectValue;
        const selected = msVal.selected_urls ?? [];
        if (selected.length === 0) return null;
        return (
          <div className="flex gap-1 flex-wrap">
            {selected.slice(0, 6).map((url, i) => (
              <div key={url + i} className="w-10 h-10 rounded border border-border overflow-hidden bg-muted">
                {inferMediaTypeFromUrl(url) === "video" ? (
                  <video src={url} className="w-full h-full object-cover" muted />
                ) : (
                  <img src={url} alt="" className="w-full h-full object-cover" loading="lazy" />
                )}
              </div>
            ))}
            {selected.length > 6 && (
              <div className="w-10 h-10 rounded border border-border flex items-center justify-center bg-muted">
                <span className="text-[10px] text-muted-foreground">+{selected.length - 6}</span>
              </div>
            )}
          </div>
        );
      }

      case "todo_list": {
        const items = Array.isArray(value) ? (value as TodoItem[]) : [];
        if (items.length === 0) return null;
        return (
          <div className="space-y-0.5">
            {items.map((item) => (
              <div key={item.id} className="flex items-center gap-1.5 text-xs">
                <CheckCircle
                  className={`w-3 h-3 flex-shrink-0 ${
                    item.status === "completed" ? "text-emerald-500" : "text-muted-foreground/40"
                  }`}
                />
                <span className={item.status === "completed" ? "line-through text-muted-foreground" : "text-foreground/80"}>
                  {item.content}
                </span>
              </div>
            ))}
          </div>
        );
      }

      case "file": {
        const urls = Array.isArray(value) ? value : value ? [value] : [];
        if (urls.length === 0) return null;
        return (
          <div className="flex flex-wrap gap-1">
            {(urls as string[]).map((url, i) => {
              const name = url.split("/").pop()?.split("?")[0] || `File ${i + 1}`;
              return (
                <Badge key={url + i} variant="secondary" className="text-xs font-normal gap-1">
                  <File className="w-3 h-3" />
                  {name.length > 25 ? name.slice(0, 22) + "..." : name}
                </Badge>
              );
            })}
          </div>
        );
      }

      default:
        return (
          <span className="text-xs text-muted-foreground">{String(value)}</span>
        );
    }
  };

  /* ================================================================ */
  /*  Render states                                                    */
  /* ================================================================ */

  if (isLoading) {
    return (
      <div className="w-full py-8 text-center animate-in fade-in duration-300">
        <div className="flex flex-col items-center justify-center gap-3">
          <Loader2 className="w-6 h-6 text-primary animate-spin" />
          <p className="text-sm text-muted-foreground">Submitting response...</p>
        </div>
      </div>
    );
  }

  if (isSubmitted) {
    const wasCancelled = (submittedData as Record<string, unknown> | null)?.cancelled;
    return (
      <div className="w-fit max-w-full py-2 animate-in fade-in duration-300">
        <div
          className={`rounded-md border p-2.5 flex items-start gap-2 ${
            wasCancelled
              ? "bg-amber-50/50 border-amber-200"
              : "bg-emerald-50/50 border-emerald-200"
          } dark:bg-muted/20 dark:border-border`}
        >
          <div className={`mt-px ${wasCancelled ? "text-amber-500" : "text-emerald-500"}`}>
            <CheckCircle className="w-4 h-4" />
          </div>
          <div className="flex-1 min-w-0">
            <p className="text-xs font-medium leading-tight">
              {wasCancelled ? "Cancelled" : "Submitted"}{title ? ` — ${title}` : ""}
            </p>
            {submittedData && !wasCancelled && fields.length > 0 && (
              <div className="mt-1 space-y-0.5">
                {fields.map((field) => {
                  const vals = (submittedData as Record<string, unknown>).values as Record<string, unknown> | undefined;
                  const value = vals?.[field.id] ?? (submittedData as Record<string, unknown>)[field.id];
                  if (value === undefined || value === null || value === "") return null;
                  const labelText = getTextValue(field.label, field.id);
                  return (
                    <div key={field.id} className="flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5 text-[11px] leading-snug">
                      <span className="font-medium text-muted-foreground shrink-0">{labelText}:</span>
                      <div className="text-foreground/80 min-w-0">{renderSubmittedFieldValue(field, value)}</div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  /* ---- form state ---- */
  const approvalField = fields.find(f => f.type === "approval");
  const mediaApprovalField = fields.length === 1 && fields[0]?.type === "media_approval" ? fields[0] : null;

  const formFields = (
    <div className="space-y-3 pb-2">
      {fields.map((field) => {
        const statusText = getFieldStatusText(field);
        const labelText = getTextValue(field.label, field.id);
        const descriptionText = getTextValue(field.description, "");
        return (
          <div key={field.id} className="space-y-1">
            <Label className="text-xs font-medium flex items-center gap-1.5">
              <span>{labelText}</span>
              {field.required && (
                <span className="text-destructive text-[10px]">*</span>
              )}
            </Label>
            {descriptionText && (
              <DescriptionMarkdown
                content={descriptionText}
                className="text-[11px] text-muted-foreground leading-snug"
              />
            )}
            {renderField(field)}
            {statusText && field.type !== "file" && field.type !== "todo_list" && (
              <div className="flex items-center gap-1 text-emerald-600 mt-0.5">
                <CheckCircle className="w-2.5 h-2.5" />
                <span className="text-[10px]">{statusText}</span>
              </div>
            )}
          </div>
        );
      })}

      {error && (
        <div className="flex items-center gap-2 text-destructive text-xs bg-destructive/5 border border-destructive/20 rounded-md p-2">
          <AlertCircle className="w-3.5 h-3.5 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}
    </div>
  );

  const formActions = (
    <div className={cn(
      "flex justify-end gap-2 flex-shrink-0",
      embedded ? "pt-3" : "px-3 sm:px-5 py-2 border-t border-border/30",
    )}>
      {mediaApprovalField ? (
        <>
          <Button
            type="button"
            variant="destructive"
            size="sm"
            onClick={() => handleMediaApprovalDecision(mediaApprovalField, "needs_modification")}
            className="bg-destructive/10 text-destructive hover:bg-destructive/20 dark:bg-red-500/15 dark:text-red-400 dark:hover:bg-red-500/25 border-transparent shadow-none h-8 text-xs"
            disabled={isLoading}
          >
            <AlertCircle className="w-3 h-3 mr-1.5" />
            {mediaApprovalField.reject_label ?? "Needs Modification"}
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={() => handleMediaApprovalDecision(mediaApprovalField, "approved")}
            className="bg-emerald-600 hover:bg-emerald-700 text-white shadow-none border-transparent h-8 text-xs"
            disabled={isLoading}
          >
            <CheckCircle className="w-3 h-3 mr-1.5" />
            {mediaApprovalField.approve_label ?? "Approve"}
          </Button>
        </>
      ) : approvalField ? (
        <>
          <Button
            type="button"
            variant="destructive"
            size="sm"
            onClick={() => handleApproval(approvalField.id, false)}
            className="bg-destructive/10 text-destructive hover:bg-destructive/20 dark:bg-red-500/15 dark:text-red-400 dark:hover:bg-red-500/25 border-transparent shadow-none h-8 text-xs"
            disabled={isLoading}
          >
            <AlertCircle className="w-3 h-3 mr-1.5" />
            Reject
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={() => handleApproval(approvalField.id, true)}
            className="bg-emerald-600 hover:bg-emerald-700 text-white shadow-none border-transparent h-8 text-xs"
            disabled={isLoading}
          >
            <CheckCircle className="w-3 h-3 mr-1.5" />
            Approve
          </Button>
        </>
      ) : (
        <>
          {cancelText && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={handleCancel}
              className="text-muted-foreground hover:text-foreground h-8 text-xs"
            >
              {cancelText}
            </Button>
          )}
          <Button
            type="submit"
            size="sm"
            className="bg-primary text-primary-foreground shadow-none hover:bg-primary/90 h-8 text-xs"
          >
            <Send className="w-3 h-3 mr-1.5" />
            {submitText}
          </Button>
        </>
      )}
    </div>
  );

  const mediaPreviewOverlay = mediaPreview && (
    <div
      className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4"
      onClick={() => setMediaPreview(null)}
    >
      <div
        className="relative w-full max-w-5xl max-h-[90vh] bg-background rounded-lg border border-border overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => setMediaPreview(null)}
          className="absolute right-2 top-2 z-10 bg-background/80 hover:bg-background"
        >
          <X className="w-4 h-4" />
        </Button>

        <div className="w-full h-full p-2 flex items-center justify-center">
          {mediaPreview.type === "video" ? (
            <video
              src={mediaPreview.url}
              controls
              autoPlay
              className="max-w-full max-h-[84vh] object-contain bg-black rounded"
            />
          ) : (
            <img
              src={mediaPreview.url}
              alt="Full preview"
              className="max-w-full max-h-[84vh] object-contain rounded"
            />
          )}
        </div>
      </div>
    </div>
  );

  if (embedded) {
    return (
      <div className="w-full flex flex-col min-h-0 max-h-[60vh] animate-in fade-in duration-300">
        {title && (
          <div className="pb-2 flex-shrink-0">
            <p className="text-sm font-semibold tracking-tight">{title}</p>
          </div>
        )}
        <form onSubmit={handleSubmit} className="flex flex-1 min-h-0 flex-col">
          <div className="flex-1 min-h-0 overflow-y-auto dynamic-form-scroll">
            {description && (
              <DescriptionMarkdown
                content={description}
                className="text-xs text-muted-foreground leading-snug mb-2"
              />
            )}
            {formFields}
          </div>
          {formActions}
        </form>
        {mediaPreviewOverlay}
      </div>
    );
  }

  return (
    <Card className="w-full lg:w-[75%] max-w-2xl max-h-[70vh] sm:max-h-[60vh] lg:max-h-[45vh] flex flex-col border border-border bg-card shadow-sm animate-in fade-in duration-300">
      <CardHeader className="pb-2 pt-4 px-3 sm:px-5 flex-shrink-0">
        <CardTitle className="text-sm font-semibold tracking-tight">{title}</CardTitle>
      </CardHeader>

      <form onSubmit={handleSubmit} className="relative flex-1 min-h-0 flex flex-col">
        <div className={`scroll-fade-top ${!canScrollUp ? "fade-hidden" : ""}`} />
        <div
          ref={scrollRef}
          className="px-3 sm:px-5 overflow-y-auto flex-1 min-h-0 dynamic-form-scroll"
        >
          {description && (
            <DescriptionMarkdown
              content={description}
              className="text-xs text-muted-foreground leading-snug mb-2"
            />
          )}
          {formFields}
        </div>
        <div className={`scroll-fade-bottom ${!canScrollDown ? "fade-hidden" : ""}`} />
        {formActions}
      </form>

      {mediaPreviewOverlay}
    </Card>
  );
}
