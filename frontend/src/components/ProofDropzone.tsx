import { useCallback, useEffect, useRef, useState } from "react";
import {
  ExternalLink,
  FileCode2,
  FileText,
  Film,
  Image as ImageIcon,
  Loader2,
  ShieldCheck,
  UploadCloud,
} from "lucide-react";
import type { ProofAsset } from "../types/workspace";

const ALLOWED_EXTS = new Set([
  ".png",
  ".jpg",
  ".jpeg",
  ".webp",
  ".gif",
  ".pdf",
  ".txt",
  ".log",
  ".md",
  ".json",
  ".csv",
  ".diff",
  ".patch",
  ".mp4",
  ".webm",
]);

const MAX_BYTES = 15 * 1024 * 1024;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function getExt(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot).toLowerCase() : "";
}

interface PendingPreview {
  file: File;
  previewUrl: string | null;
  textSnippet: string | null;
}

interface Props {
  assets: ProofAsset[];
  disabled?: boolean;
  onUpload: (file: File) => Promise<void>;
}

export function ProofDropzone({ assets, disabled = false, onUpload }: Props) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [pending, setPending] = useState<PendingPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);

  useEffect(() => {
    return () => {
      if (pending?.previewUrl) URL.revokeObjectURL(pending.previewUrl);
    };
  }, [pending]);

  const stageFile = useCallback(async (file: File) => {
    setError(null);
    const ext = getExt(file.name);
    if (!ALLOWED_EXTS.has(ext)) {
      setError(`Unsupported file type '${ext || "unknown"}'. Use PNG/JPG/WebP, LOG/TXT/DIFF/JSON, PDF, or MP4/WebM.`);
      return;
    }
    if (file.size === 0) {
      setError("File is empty.");
      return;
    }
    if (file.size > MAX_BYTES) {
      setError("File exceeds the 15 MB limit.");
      return;
    }

    let previewUrl: string | null = null;
    let textSnippet: string | null = null;
    if (file.type.startsWith("image/") || file.type.startsWith("video/")) {
      previewUrl = URL.createObjectURL(file);
    } else if (
      [".txt", ".log", ".diff", ".patch", ".json", ".csv", ".md"].includes(ext)
    ) {
      try {
        const text = await file.slice(0, 1200).text();
        textSnippet = text;
      } catch {
        textSnippet = null;
      }
    }
    setPending({ file, previewUrl, textSnippet });
  }, []);

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    if (disabled || uploading) return;
    const file = e.dataTransfer.files?.[0];
    if (file) void stageFile(file);
  };

  const confirmUpload = async () => {
    if (!pending) return;
    setUploading(true);
    setError(null);
    try {
      await onUpload(pending.file);
      if (pending.previewUrl) URL.revokeObjectURL(pending.previewUrl);
      setPending(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  };

  const cancelPending = () => {
    if (pending?.previewUrl) URL.revokeObjectURL(pending.previewUrl);
    setPending(null);
    setError(null);
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
          <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
          Verification Proof Artifacts ({assets.length})
        </h4>
        <span className="text-[11px] text-slate-400">Required before resolution</span>
      </div>

      {!disabled && (
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={handleDrop}
          onClick={() => !pending && inputRef.current?.click()}
          className={`rounded-xl border-2 border-dashed p-4 transition-colors ${
            dragging
              ? "border-indigo-500 bg-indigo-50/70"
              : "border-slate-200 bg-slate-50 hover:border-indigo-300 hover:bg-indigo-50/30"
          } ${pending ? "cursor-default" : "cursor-pointer"}`}
        >
          <input
            ref={inputRef}
            type="file"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void stageFile(f);
              e.target.value = "";
            }}
          />

          {!pending ? (
            <div className="flex flex-col items-center gap-1.5 text-center">
              <div className="flex h-9 w-9 items-center justify-center rounded-full bg-white text-indigo-600 shadow-sm ring-1 ring-slate-200">
                <UploadCloud className="h-4 w-4" />
              </div>
              <p className="text-sm font-medium text-slate-700">
                Drop logs, diffs, screenshots, or recordings
              </p>
              <p className="text-xs text-slate-500">
                Click to browse · PNG, JPG, WebP, GIF, LOG, TXT, DIFF, JSON, PDF, MP4/WebM (max 15 MB)
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-slate-800">{pending.file.name}</p>
                  <p className="text-xs text-slate-500">
                    {formatBytes(pending.file.size)} · Ready for upload preview
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <button
                    type="button"
                    onClick={cancelPending}
                    disabled={uploading}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-100"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={() => void confirmUpload()}
                    disabled={uploading}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-60"
                  >
                    {uploading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    Attach Proof
                  </button>
                </div>
              </div>

              {pending.previewUrl && pending.file.type.startsWith("image/") && (
                <img
                  src={pending.previewUrl}
                  alt="Upload preview"
                  className="max-h-44 w-full rounded-lg border border-slate-200 bg-white object-contain"
                />
              )}
              {pending.previewUrl && pending.file.type.startsWith("video/") && (
                <video
                  src={pending.previewUrl}
                  controls
                  className="max-h-44 w-full rounded-lg border border-slate-200 bg-black"
                />
              )}
              {pending.textSnippet !== null && (
                <pre className="max-h-36 overflow-auto rounded-lg border border-slate-200 bg-slate-950 p-2.5 font-mono text-[11px] leading-relaxed text-emerald-300">
                  {pending.textSnippet}
                </pre>
              )}
            </div>
          )}
        </div>
      )}

      {error && (
        <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
          {error}
        </p>
      )}

      {assets.length > 0 && (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {assets.map((asset) => {
            const isImg = asset.content_type.startsWith("image/");
            const isVid = asset.content_type.startsWith("video/");
            const isCode =
              asset.filename.endsWith(".diff") ||
              asset.filename.endsWith(".patch") ||
              asset.filename.endsWith(".log") ||
              asset.filename.endsWith(".json");
            return (
              <a
                key={asset.key}
                href={asset.url}
                target="_blank"
                rel="noopener noreferrer"
                className="group flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white transition hover:border-indigo-300 hover:shadow-sm"
              >
                {isImg && (
                  <div className="h-24 w-full overflow-hidden bg-slate-100">
                    <img
                      src={asset.url}
                      alt={asset.filename}
                      className="h-full w-full object-cover transition group-hover:scale-[1.02]"
                    />
                  </div>
                )}
                <div className="flex items-center gap-2.5 px-3 py-2.5">
                  <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
                    {isImg ? (
                      <ImageIcon className="h-3.5 w-3.5" />
                    ) : isVid ? (
                      <Film className="h-3.5 w-3.5" />
                    ) : isCode ? (
                      <FileCode2 className="h-3.5 w-3.5" />
                    ) : (
                      <FileText className="h-3.5 w-3.5" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-semibold text-slate-800">{asset.filename}</p>
                    <p className="text-[11px] text-slate-400">{formatBytes(asset.size_bytes)}</p>
                  </div>
                  <ExternalLink className="h-3.5 w-3.5 shrink-0 text-slate-300 group-hover:text-indigo-500" />
                </div>
              </a>
            );
          })}
        </div>
      )}
    </div>
  );
}
