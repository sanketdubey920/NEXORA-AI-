"use client";

import React, { memo, useEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeSanitize from "rehype-sanitize";
import {
  AlertCircle,
  ArrowUp,
  Briefcase,
  CheckCircle2,
  Download,
  Eye,
  FileText,
  FolderOpen,
  Loader2,
  Mic,
  MicOff,
  Paperclip,
  ShieldCheck,
  Sparkles,
  Target,
  Volume2,
  X,
} from "lucide-react";
import { api, type ChatMessage, type ResumeVersion } from "@/lib/api";
import { NexoraLogo } from "./NexoraLogo";

export interface PendingAttachment {
  id: string;
  filename: string;
  file_type: string;
}

export type HomeActionKey =
  | "resume_tailoring"
  | "company_research"
  | "ats_check"
  | "interview_prep";

interface ChatWorkspaceProps {
  messages: ChatMessage[];
  streamingText: string;
  toolStatus: string | null;
  isGenerating: boolean;
  error: string | null;
  latestResume: ResumeVersion | null;
  resumes?: ResumeVersion[];
  onSendMessage: (
    content: string,
    attachmentIds?: string[],
    options?: {
      selectedAction?: HomeActionKey | null;
      selectedResumeId?: string | null;
    }
  ) => Promise<void>;
  onUploadAttachment: (file: File) => Promise<PendingAttachment | null>;
  onPreviewResume: (versionId: string) => void;
  onOpenResumeLibrary: () => void;
}

const QUICK_ACTIONS: Array<{
  key: HomeActionKey;
  title: string;
  subtitle: string;
  promptMessage: string;
  placeholder: string;
  needsResumeSelector: boolean;
  icon: typeof FileText;
}> = [
  {
    key: "resume_tailoring",
    title: "Tailor Resume for a Role",
    subtitle: "Optimize bullets & keywords for a target JD",
    promptMessage: "Please provide the Job Description for which you want to tailor your resume.",
    placeholder: "Paste the Job Description here (or attach a JD PDF/DOCX/screenshot)...",
    needsResumeSelector: true,
    icon: FileText,
  },
  {
    key: "company_research",
    title: "Research a Company",
    subtitle: "Products, tech stack, culture & cited sources",
    promptMessage: "Which company would you like me to research?",
    placeholder: "Enter company name, optional website, or specific research focus...",
    needsResumeSelector: false,
    icon: Briefcase,
  },
  {
    key: "ats_check",
    title: "Check Resume ATS Score",
    subtitle: "Evaluate structure, formatting & keywords",
    promptMessage: "Select or upload the resume you want to evaluate.",
    placeholder: "Optionally paste a Job Description for JD-specific ATS analysis, or attach a resume...",
    needsResumeSelector: true,
    icon: Target,
  },
  {
    key: "interview_prep",
    title: "Prepare Interview Notes",
    subtitle: "Topic-wise questions & detailed study answers",
    promptMessage: "Select your resume or upload an external resume to generate interview preparation.",
    placeholder: "Click Send (or attach a PDF/DOCX resume) to generate Q&As and an automatic PDF...",
    needsResumeSelector: true,
    icon: Sparkles,
  },
];

const FOLLOWUP_CHIPS = [
  "Check ATS readiness",
  "Generate interview questions",
  "Summarize my strongest projects",
];

const ChatMessageItem = memo(function ChatMessageItem({
  msg,
  onSpeak,
  onPreviewResume,
  onOpenResumeLibrary,
}: {
  msg: ChatMessage;
  onSpeak: (text: string) => void;
  onPreviewResume: (versionId: string) => void;
  onOpenResumeLibrary: () => void;
}) {
  const payload = msg.panel_payload as Record<string, unknown> | null;
  const versionId =
    typeof payload?.tailored_resume_version_id === "string"
      ? payload.tailored_resume_version_id
      : null;
  const displayName =
    typeof payload?.tailored_resume_display_name === "string"
      ? payload.tailored_resume_display_name
      : null;
  const targetRole = typeof payload?.target_role === "string" ? payload.target_role : null;
  const targetCompany = typeof payload?.target_company === "string" ? payload.target_company : null;
  const prepSessionId =
    typeof payload?.interview_prep_session_id === "string"
      ? payload.interview_prep_session_id
      : null;
  const prepResumeRef =
    typeof payload?.interview_prep_resume_ref === "string"
      ? payload.interview_prep_resume_ref
      : null;
  const atsReport = payload?.ats_report as
    | { before_keyword_coverage_pct?: number; keyword_coverage_pct?: number }
    | undefined;
  const groundingResult = payload?.grounding_result as
    | { is_valid?: boolean; ungrounded_claims?: string[] }
    | undefined;

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
      className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}
    >
      <div
        className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
          msg.role === "user"
            ? "bg-gradient-to-br from-indigo-600 to-indigo-700 text-white shadow-sm"
            : "prose prose-slate prose-base max-w-none border border-slate-200/70 bg-slate-50/90 text-slate-800 dark:prose-invert dark:border-slate-800 dark:bg-slate-900/90 dark:text-slate-200"
        }`}
      >
        {msg.role === "user" ? (
          <p className="whitespace-pre-wrap">{msg.content_markdown}</p>
        ) : (
          <>
            <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeSanitize]}>
              {msg.content_markdown}
            </ReactMarkdown>
            <div className="mt-2 flex justify-end border-t border-slate-200/60 pt-1.5 dark:border-slate-800">
              <button
                type="button"
                onClick={() => onSpeak(msg.content_markdown)}
                className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[16px] text-slate-500 transition hover:bg-slate-200/70 dark:hover:bg-slate-800"
                title="Read response aloud"
              >
                <Volume2 className="h-3 w-3" />
                Listen
              </button>
            </div>
          </>
        )}
      </div>

      {msg.role === "assistant" && versionId && (
        <div className="mt-2.5 flex max-w-[85%] flex-col gap-2.5 rounded-2xl border border-indigo-200/80 bg-indigo-50/70 px-4 py-3 text-[16px] shadow-xs dark:border-indigo-900/70 dark:bg-indigo-950/40">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 font-semibold text-indigo-950 dark:text-indigo-200">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              {displayName || targetRole || "Tailored Resume"}
              {!displayName && targetCompany ? ` @ ${targetCompany}` : ""}
            </span>
            <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[16px] font-medium text-emerald-700 ring-1 ring-emerald-200/70 dark:bg-emerald-950/60 dark:text-emerald-300">
              Saved to Resume Library
            </span>
            {atsReport && typeof atsReport.keyword_coverage_pct === "number" && (
              <span className="rounded-full bg-white px-2.5 py-0.5 text-[16px] font-medium text-slate-700 ring-1 ring-slate-200/70 dark:bg-slate-800 dark:text-slate-200 dark:ring-slate-700">
                Est. Match:{" "}
                {typeof atsReport.before_keyword_coverage_pct === "number"
                  ? `${atsReport.before_keyword_coverage_pct}% → `
                  : ""}
                {atsReport.keyword_coverage_pct}%
              </span>
            )}
            {groundingResult && (
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[16px] font-medium ${
                  groundingResult.is_valid
                    ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                    : "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300"
                }`}
              >
                <ShieldCheck className="h-3 w-3" />
                {groundingResult.is_valid
                  ? "Verified Grounded"
                  : `${groundingResult.ungrounded_claims?.length ?? 0} Flagged`}
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => onPreviewResume(versionId)}
              className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-white px-3 py-1.5 text-[16px] font-medium text-indigo-700 transition hover:bg-indigo-50 dark:border-indigo-800 dark:bg-slate-900 dark:text-indigo-300"
            >
              <Eye className="h-3 w-3" />
              Preview
            </button>
            <a
              href={api.exportResumeUrl(versionId, "pdf")}
              className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-[16px] font-medium text-white shadow-xs transition hover:bg-indigo-500"
            >
              <Download className="h-3 w-3" />
              Download PDF
            </a>
            <a
              href={api.exportResumeUrl(versionId, "docx")}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[16px] font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
            >
              <Download className="h-3 w-3" />
              Download DOCX
            </a>
            <button
              type="button"
              onClick={onOpenResumeLibrary}
              className="ml-auto inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-[16px] font-medium text-indigo-700 hover:bg-indigo-100/70 dark:text-indigo-300 dark:hover:bg-indigo-950/60"
            >
              <FolderOpen className="h-3 w-3" />
              Open in Resume Library
            </button>
          </div>
        </div>
      )}

      {msg.role === "assistant" && prepSessionId && (
        <div className="mt-2.5 flex max-w-[85%] flex-wrap items-center justify-between gap-3 rounded-2xl border border-emerald-200/80 bg-emerald-50/70 px-4 py-3 text-[16px] shadow-xs dark:border-emerald-900/70 dark:bg-emerald-950/40">
          <div className="flex items-center gap-2 font-semibold text-emerald-950 dark:text-emerald-200">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            <span>Interview Preparation Ready ({prepResumeRef || "Resume"})</span>
          </div>
          <a
            href={api.interviewPrepSessionPdfUrl(prepSessionId)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-[15px] font-medium text-white shadow-xs transition hover:bg-indigo-500"
          >
            <Download className="h-4 w-4" />
            Download Interview Prep PDF
          </a>
        </div>
      )}
    </motion.div>
  );
});

export function ChatWorkspace({
  messages,
  streamingText,
  toolStatus,
  isGenerating,
  error,
  latestResume,
  resumes = [],
  onSendMessage,
  onUploadAttachment,
  onPreviewResume,
  onOpenResumeLibrary,
}: ChatWorkspaceProps) {
  const [input, setInput] = useState("");
  const [uploading, setUploading] = useState(false);
  const [attachments, setAttachments] = useState<PendingAttachment[]>([]);
  const [selectedAction, setSelectedAction] = useState<HomeActionKey | null>(null);
  const [selectedResumeId, setSelectedResumeId] = useState<string>(latestResume?.id || "");
  const [companyInput, setCompanyInput] = useState("");
  const [roleOrWebsiteInput, setRoleOrWebsiteInput] = useState("");
  const [voiceLang, setVoiceLang] = useState<"en-US" | "hi-IN">("en-US");
  const [isListening, setIsListening] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!selectedResumeId && latestResume?.id) {
      setSelectedResumeId(latestResume.id);
    }
  }, [latestResume?.id, selectedResumeId]);

  useEffect(() => {
    if (messages.length === 0) return;
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, streamingText]);

  const activeActionSpec = QUICK_ACTIONS.find((a) => a.key === selectedAction) ?? null;

  const handleSelectAction = (key: HomeActionKey) => {
    setSelectedAction((prev) => (prev === key ? null : key));
    setCompanyInput("");
    setRoleOrWebsiteInput("");
  };

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const trimmed = input.trim();
    const comp = companyInput.trim();
    const extra = roleOrWebsiteInput.trim();

    let composed = trimmed;
    if (selectedAction === "resume_tailoring") {
      if (!trimmed && attachments.length === 0) return;
      const prefixParts: string[] = [];
      if (comp) prefixParts.push(`Target Company: ${comp}`);
      if (extra) prefixParts.push(`Target Role: ${extra}`);
      composed = [...prefixParts, trimmed].filter(Boolean).join("\n\n");
    } else if (selectedAction === "company_research") {
      const target = comp || trimmed;
      if (!target) return;
      const parts = [`Research company: ${target}`];
      if (extra) parts.push(`Website: ${extra}`);
      if (trimmed && comp) parts.push(`Focus: ${trimmed}`);
      composed = parts.join("\n");
    } else if (selectedAction === "ats_check") {
      if (!trimmed && attachments.length === 0 && !selectedResumeId) return;
      composed = trimmed || "Evaluate my selected resume ATS compatibility, structure, and formatting.";
    } else if (selectedAction === "interview_prep") {
      if (!trimmed && attachments.length === 0 && !selectedResumeId) return;
      composed = trimmed || "Generate personalized interview preparation Q&As and PDF from my resume.";
    }

    if ((!composed && attachments.length === 0) || isGenerating) return;
    const msgText =
      composed ||
      `Please analyze the attached file(s): ${attachments.map((a) => a.filename).join(", ")}`;
    const ids = attachments.map((a) => a.id);
    setInput("");
    setCompanyInput("");
    setRoleOrWebsiteInput("");
    setAttachments([]);
    await onSendMessage(msgText, ids, {
      selectedAction,
      selectedResumeId: activeActionSpec?.needsResumeSelector ? selectedResumeId || null : null,
    });
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setVoiceError(null);
    try {
      const uploaded = await onUploadAttachment(file);
      if (uploaded) {
        setAttachments((prev) => [...prev, uploaded]);
      }
    } catch (err) {
      setVoiceError(err instanceof Error ? err.message : "File upload failed");
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  };

  const handleToggleMic = async () => {
    setVoiceError(null);
    const SpeechRec =
      (
        window as unknown as {
          SpeechRecognition?: new () => unknown;
          webkitSpeechRecognition?: new () => unknown;
        }
      ).SpeechRecognition ||
      (window as unknown as { webkitSpeechRecognition?: new () => unknown }).webkitSpeechRecognition;

    if (!SpeechRec) {
      setVoiceError("Browser Speech-to-Text is unavailable here; please type your message.");
      return;
    }
    try {
      await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new SpeechRec() as {
        lang: string;
        interimResults: boolean;
        onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
        onerror: () => void;
        onend: () => void;
        start: () => void;
      };
      rec.lang = voiceLang;
      rec.interimResults = false;
      rec.onresult = (event) => {
        const transcript = event.results[0]?.[0]?.transcript ?? "";
        if (transcript) {
          setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
        }
      };
      rec.onerror = () => setIsListening(false);
      rec.onend = () => setIsListening(false);
      setIsListening(true);
      rec.start();
    } catch {
      setVoiceError("Microphone permission denied.");
      setIsListening(false);
    }
  };

  const speakReply = (text: string) => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(text.replace(/[#*`_]/g, "").slice(0, 1500));
      utter.lang = voiceLang;
      window.speechSynthesis.speak(utter);
    }
  };

  const isEmpty = messages.length === 0 && !streamingText;

  return (
    <div className="relative flex flex-1 flex-col overflow-hidden">
      <div className="flex-1 overflow-y-auto px-4 py-6">
        <div className="mx-auto max-w-3xl space-y-5">
          {isEmpty ? (
            <motion.div
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.28 }}
              className="flex flex-col items-center justify-center py-10 text-center"
            >
              <div className="mb-4">
                <NexoraLogo size="lg" />
              </div>
              <h1 className="text-3xl font-semibold tracking-tight text-slate-900 dark:text-slate-100">
                NEXORA AI
              </h1>
              <p className="mt-1.5 text-[16px] font-semibold uppercase tracking-widest text-indigo-600 dark:text-indigo-400">
                Your Career. Your Partner. Your Next Move.
              </p>
              <p className="mt-3 max-w-lg text-sm leading-relaxed text-slate-500 dark:text-slate-400">
                One intelligent partner for resume tailoring, company research, ATS diagnostics,
                and interview mastery — grounded in your verified career profile.
              </p>

              <div className="mt-4 inline-flex items-center gap-2 rounded-full border border-slate-200/90 bg-slate-50 px-3.5 py-1.5 text-[16px] font-medium text-slate-600 shadow-2xs dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300">
                <FileText className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
                {latestResume
                  ? `Active Resume: ${latestResume.display_name || "Master Resume"}`
                  : "Upload your Master Resume in Resume Library to personalize tailoring"}
              </div>

              <div className="mt-8 grid w-full grid-cols-1 gap-3.5 sm:grid-cols-2">
                {QUICK_ACTIONS.map(({ key, title, subtitle, icon: Icon }) => {
                  const isSelected = selectedAction === key;
                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => handleSelectAction(key)}
                      aria-pressed={isSelected}
                      className={`group flex items-start gap-3.5 rounded-2xl border p-4 text-left transition ${
                        isSelected
                          ? "border-indigo-500 bg-indigo-50/80 shadow-md ring-2 ring-indigo-500/30 dark:border-indigo-400 dark:bg-indigo-950/50"
                          : "border-slate-200/90 bg-white shadow-2xs hover:-translate-y-0.5 hover:border-indigo-300 hover:shadow-md dark:border-slate-800 dark:bg-slate-900 dark:hover:border-indigo-700"
                      }`}
                    >
                      <div
                        className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl transition ${
                          isSelected
                            ? "bg-indigo-600 text-white"
                            : "bg-indigo-50 text-indigo-600 group-hover:bg-indigo-600 group-hover:text-white dark:bg-indigo-950/70 dark:text-indigo-400"
                        }`}
                      >
                        <Icon className="h-5 w-5" />
                      </div>
                      <div>
                        <p className="text-[17px] font-semibold text-slate-900 dark:text-slate-100">
                          {title}
                        </p>
                        <p className="mt-0.5 text-[15px] text-slate-500 dark:text-slate-400">
                          {subtitle}
                        </p>
                      </div>
                    </button>
                  );
                })}
              </div>

              {activeActionSpec && (
                <div className="animate-fade-in-up mt-6 w-full rounded-2xl border border-indigo-200 bg-indigo-50/60 p-4 text-left dark:border-indigo-900/60 dark:bg-indigo-950/30">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <span className="inline-block rounded-full bg-indigo-600 px-2.5 py-0.5 text-[13px] font-semibold text-white">
                        {activeActionSpec.title}
                      </span>
                      <p className="mt-2 text-[17px] font-medium text-slate-900 dark:text-slate-100">
                        {activeActionSpec.promptMessage}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedAction(null)}
                      className="rounded-lg px-2.5 py-1 text-[14px] font-medium text-slate-600 hover:bg-white dark:text-slate-300 dark:hover:bg-slate-800"
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </motion.div>
          ) : (
            <>
              {messages.map((msg) => (
                <ChatMessageItem
                  key={msg.id}
                  msg={msg}
                  onSpeak={speakReply}
                  onPreviewResume={onPreviewResume}
                  onOpenResumeLibrary={onOpenResumeLibrary}
                />
              ))}

              {(toolStatus || streamingText) && (
                <div className="flex justify-start">
                  <div className="prose prose-slate prose-base max-w-[85%] rounded-2xl border border-slate-200/70 bg-slate-50/90 px-4 py-3 text-[16.5px] text-slate-800 dark:prose-invert dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200">
                    {toolStatus && !streamingText && (
                      <div className="flex items-center gap-2.5 text-[16px] font-medium text-slate-500">
                        <span className="inline-flex gap-1">
                          <span className="h-1.5 w-1.5 rounded-full bg-indigo-500 animate-pulse" />
                          <span className="h-1.5 w-1.5 rounded-full bg-indigo-500 animate-pulse [animation-delay:150ms]" />
                          <span className="h-1.5 w-1.5 rounded-full bg-indigo-500 animate-pulse [animation-delay:300ms]" />
                        </span>
                        <span>{toolStatus}</span>
                      </div>
                    )}
                    {streamingText && (
                      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeSanitize]}>
                        {streamingText}
                      </ReactMarkdown>
                    )}
                  </div>
                </div>
              )}

              {!isGenerating && messages.length > 0 && (
                <div className="flex flex-wrap gap-2 pt-1">
                  {FOLLOWUP_CHIPS.map((chip) => (
                    <button
                      key={chip}
                      type="button"
                      onClick={() => onSendMessage(chip)}
                      className="rounded-full border border-slate-200 bg-white px-3 py-1 text-[16px] font-medium text-slate-600 transition hover:border-indigo-300 hover:bg-indigo-50/60 hover:text-indigo-700 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:border-indigo-700"
                    >
                      {chip}
                    </button>
                  ))}
                </div>
              )}
              <div ref={bottomRef} />
            </>
          )}
        </div>
      </div>

      {(error || voiceError) && (
        <div className="mx-auto mb-2 flex w-full max-w-3xl items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-[16px] text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error || voiceError}</span>
        </div>
      )}

      <div className="border-t border-slate-200/80 bg-white/90 px-4 py-3 backdrop-blur-md dark:border-slate-800 dark:bg-slate-950/90">
        {activeActionSpec && (
          <div className="mx-auto mb-2.5 flex max-w-3xl flex-wrap items-center gap-2 rounded-xl border border-indigo-200/80 bg-indigo-50/60 px-3 py-2 text-[14px] dark:border-indigo-900/60 dark:bg-indigo-950/30">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-indigo-600 px-2.5 py-0.5 font-semibold text-white">
              {activeActionSpec.title}
              <button
                type="button"
                onClick={() => setSelectedAction(null)}
                className="ml-0.5 hover:text-indigo-200"
                aria-label="Cancel selected task"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </span>

            {activeActionSpec.needsResumeSelector && resumes.length > 0 && (
              <select
                value={selectedResumeId}
                onChange={(e) => setSelectedResumeId(e.target.value)}
                aria-label="Select resume"
                className="max-w-[230px] truncate rounded-lg border border-indigo-200 bg-white px-2.5 py-1 text-[14px] text-slate-800 dark:border-indigo-800 dark:bg-slate-900 dark:text-slate-100"
              >
                {resumes.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.display_name} (v{r.version_number})
                  </option>
                ))}
              </select>
            )}

            {selectedAction === "resume_tailoring" && (
              <>
                <input
                  value={companyInput}
                  onChange={(e) => setCompanyInput(e.target.value)}
                  placeholder="Company (optional)"
                  className="w-36 rounded-lg border border-indigo-200 bg-white px-2.5 py-1 text-[14px] text-slate-800 dark:border-indigo-800 dark:bg-slate-900 dark:text-slate-100"
                />
                <input
                  value={roleOrWebsiteInput}
                  onChange={(e) => setRoleOrWebsiteInput(e.target.value)}
                  placeholder="Job role (optional)"
                  className="w-36 rounded-lg border border-indigo-200 bg-white px-2.5 py-1 text-[14px] text-slate-800 dark:border-indigo-800 dark:bg-slate-900 dark:text-slate-100"
                />
              </>
            )}

            {selectedAction === "company_research" && (
              <>
                <input
                  value={companyInput}
                  onChange={(e) => setCompanyInput(e.target.value)}
                  placeholder="Company name"
                  className="w-40 rounded-lg border border-indigo-200 bg-white px-2.5 py-1 text-[14px] text-slate-800 dark:border-indigo-800 dark:bg-slate-900 dark:text-slate-100"
                />
                <input
                  value={roleOrWebsiteInput}
                  onChange={(e) => setRoleOrWebsiteInput(e.target.value)}
                  placeholder="Website (optional)"
                  className="w-40 rounded-lg border border-indigo-200 bg-white px-2.5 py-1 text-[14px] text-slate-800 dark:border-indigo-800 dark:bg-slate-900 dark:text-slate-100"
                />
              </>
            )}
          </div>
        )}
        {attachments.length > 0 && (
          <div className="mx-auto mb-2 flex max-w-3xl flex-wrap gap-1.5">
            {attachments.map((att) => (
              <span
                key={att.id}
                className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-[16px] text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-300"
              >
                <FileText className="h-3 w-3" />
                {att.filename}
                <button
                  type="button"
                  onClick={() => setAttachments((prev) => prev.filter((x) => x.id !== att.id))}
                  className="hover:text-rose-600"
                  aria-label={`Remove ${att.filename}`}
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        )}
        <form
          onSubmit={handleSubmit}
          className="mx-auto flex max-w-3xl items-end gap-1.5 rounded-2xl border border-slate-200/90 bg-slate-50/80 p-2 shadow-sm transition focus-within:border-indigo-500 focus-within:bg-white focus-within:ring-2 focus-within:ring-indigo-500/15 dark:border-slate-700 dark:bg-slate-900 dark:focus-within:bg-slate-900"
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,.docx,.txt,.csv,.xlsx,.png,.jpg,.jpeg"
            className="hidden"
            onChange={handleFileChange}
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading || isGenerating}
            title="Attach PDF, DOCX, TXT, CSV, XLSX, or Image/Screenshot"
            className="rounded-xl p-2 text-slate-500 transition hover:bg-slate-200/70 hover:text-slate-800 disabled:opacity-50 dark:hover:bg-slate-800 dark:hover:text-slate-200"
          >
            {uploading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Paperclip className="h-4 w-4" />
            )}
          </button>

          <textarea
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                handleSubmit();
              }
            }}
            placeholder={
              activeActionSpec?.placeholder ||
              "Message NEXORA AI (English, Hindi, Hinglish)..."
            }
            className="max-h-40 flex-1 resize-none bg-transparent py-2 text-[16px] text-slate-900 placeholder:text-slate-400 focus:outline-none dark:text-slate-100"
          />

          <select
            value={voiceLang}
            onChange={(e) => setVoiceLang(e.target.value as "en-US" | "hi-IN")}
            title="Voice Language"
            className="rounded-lg border border-slate-200 bg-white px-1.5 py-1 text-[16px] font-medium text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
          >
            <option value="en-US">EN</option>
            <option value="hi-IN">HI</option>
          </select>

          <button
            type="button"
            onClick={handleToggleMic}
            title="Voice input"
            className={`rounded-xl p-2 transition ${
              isListening
                ? "bg-rose-100 text-rose-600 dark:bg-rose-950 dark:text-rose-400"
                : "text-slate-500 hover:bg-slate-200/70 dark:hover:bg-slate-800"
            }`}
          >
            {isListening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
          </button>

          <button
            type="submit"
            disabled={
              isGenerating ||
              (!input.trim() &&
                attachments.length === 0 &&
                !(selectedAction === "company_research" && companyInput.trim()) &&
                !((selectedAction === "ats_check" || selectedAction === "interview_prep") && selectedResumeId))
            }
            aria-label="Send message"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-xs transition hover:bg-indigo-500 disabled:bg-slate-300 dark:disabled:bg-slate-700"
          >
            {isGenerating ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <ArrowUp className="h-4 w-4" />
            )}
          </button>
        </form>
      </div>
    </div>
  );
}
