"use client";

import React, { useCallback, useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { MotionConfig, motion } from "framer-motion";
import {
  Archive,
  Briefcase,
  Check,
  FileText,
  GitCompare,
  Menu,
  Pencil,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { ChatWorkspace, type PendingAttachment } from "@/components/ChatWorkspace";
import { NexoraLogo } from "@/components/NexoraLogo";
import { type NavSection, Sidebar } from "@/components/Sidebar";
import { EmptyState } from "@/components/ui/EmptyState";
import { CardSkeleton } from "@/components/ui/Skeleton";
import { ToastProvider, useToast } from "@/components/ui/Toast";
import {
  api,
  type ChatMessage,
  type Conversation,
  type ResumeVersion,
  type User,
} from "@/lib/api";

const OnboardingModal = dynamic(
  () => import("@/components/OnboardingModal").then((m) => m.OnboardingModal),
  { ssr: false }
);
const CareerProfileView = dynamic(
  () => import("@/components/CareerProfileView").then((m) => m.CareerProfileView),
  { loading: () => <div className="mx-auto max-w-4xl p-6"><CardSkeleton rows={3} /></div> }
);
const MockInterviewView = dynamic(
  () => import("@/components/MockInterviewView").then((m) => m.MockInterviewView),
  { loading: () => <div className="mx-auto max-w-4xl p-6"><CardSkeleton rows={3} /></div> }
);
const AtsCheckerView = dynamic(
  () => import("@/components/AtsCheckerView").then((m) => m.AtsCheckerView),
  { loading: () => <div className="mx-auto max-w-4xl p-6"><CardSkeleton rows={3} /></div> }
);
const InterviewPrepView = dynamic(
  () => import("@/components/InterviewPrepView").then((m) => m.InterviewPrepView),
  { loading: () => <div className="mx-auto max-w-4xl p-6"><CardSkeleton rows={3} /></div> }
);

export default function HomePage() {
  return (
    <MotionConfig reducedMotion="user">
      <ToastProvider>
        <NexoraApp />
      </ToastProvider>
    </MotionConfig>
  );
}

function NexoraApp() {
  const { notify } = useToast();
  const [user, setUser] = useState<User | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [showOnboarding, setShowOnboarding] = useState(false);

  const [activeSection, setActiveSection] = useState<NavSection>("chat");
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [theme, setTheme] = useState<"light" | "dark">("light");

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streamingText, setStreamingText] = useState("");
  const [toolStatus, setToolStatus] = useState<string | null>(null);
  const [isGenerating, setIsGenerating] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);

  const [resumes, setResumes] = useState<ResumeVersion[]>([]);
  const [libItems, setLibItems] = useState<(ResumeVersion & { is_archived?: boolean })[]>([]);
  const [libTotal, setLibTotal] = useState(0);
  const [libMasterCount, setLibMasterCount] = useState(0);
  const [libTailoredCount, setLibTailoredCount] = useState(0);
  const [libQuery, setLibQuery] = useState("");
  const [libType, setLibType] = useState<"all" | "master" | "tailored">("all");
  const [libArchived, setLibArchived] = useState<"false" | "true" | "all">("false");
  const [libSort, setLibSort] = useState<"newest" | "oldest" | "company">("newest");
  const [libOffset, setLibOffset] = useState(0);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareModal, setCompareModal] = useState<[ResumeVersion, ResumeVersion] | null>(null);
  const [selectedResumeId, setSelectedResumeId] = useState<string | null>(null);
  const [previewResume, setPreviewResume] = useState<ResumeVersion | null>(null);

  const [editingResumeId, setEditingResumeId] = useState<string | null>(null);
  const [editingResumeName, setEditingResumeName] = useState("");
  const [savingResumeName, setSavingResumeName] = useState(false);
  const [resumeError, setResumeError] = useState<string | null>(null);
  const [deleteChoiceModal, setDeleteChoiceModal] = useState<{
    versionId: string;
    count: number;
  } | null>(null);

  const toggleTheme = () => {
    setTheme((prev) => {
      const next = prev === "light" ? "dark" : "light";
      if (typeof document !== "undefined") {
        document.documentElement.classList.toggle("dark", next === "dark");
      }
      return next;
    });
  };

  const handleSaveResumeName = async (versionId: string) => {
    const trimmed = editingResumeName.trim();
    if (!trimmed) return;
    setSavingResumeName(true);
    try {
      const updated = await api.renameResume(versionId, trimmed);
      setResumes((prev) => prev.map((r) => (r.id === versionId ? updated : r)));
      setEditingResumeId(null);
    } finally {
      setSavingResumeName(false);
    }
  };

  const loadResumeLibrary = useCallback(async () => {
    try {
      const page = await api.listResumesPaginated({
        q: libQuery || undefined,
        version_type: libType,
        archived: libArchived,
        sort: libSort,
        limit: 20,
        offset: libOffset,
      });
      setLibItems(page.items);
      setLibTotal(page.total);
      setLibMasterCount(page.master_count);
      setLibTailoredCount(page.tailored_count);
    } catch {
      // Handled gracefully
    }
  }, [libQuery, libType, libArchived, libSort, libOffset]);

  useEffect(() => {
    if (user && activeSection === "resumes") {
      loadResumeLibrary();
    }
  }, [user, activeSection, loadResumeLibrary]);

  const loadWorkspaceData = useCallback(async () => {
    try {
      const [convs, resList] = await Promise.all([
        api.listConversations(),
        api.listResumes(),
      ]);
      setConversations(convs);
      setResumes(resList);
      await loadResumeLibrary();
    } catch {
      // Handled gracefully per view
    }
  }, [loadResumeLibrary]);

  useEffect(() => {
    api
      .me()
      .then((u) => {
        setUser(u);
        loadWorkspaceData();
      })
      .catch(() => setUser(null))
      .finally(() => setAuthLoading(false));
  }, [loadWorkspaceData]);

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    try {
      const res =
        authMode === "login"
          ? await api.login(email, password)
          : await api.register(email, password, fullName);
      setUser(res.user);
      await loadWorkspaceData();
      if (authMode === "register") {
        setShowOnboarding(true);
      }
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Authentication failed");
    }
  };

  const handleLogout = async () => {
    await api.logout();
    setUser(null);
    setAuthMode("login");
    setAuthError(null);
    setShowOnboarding(false);
    setConversations([]);
    setMessages([]);
    setActiveConversationId(null);
    setActiveSection("chat");
  };

  const handleSelectConversation = async (id: string) => {
    setActiveSection("chat");
    setActiveConversationId(id);
    setChatError(null);
    const msgs = await api.getMessages(id);
    setMessages(msgs);
  };

  const handleNewChat = () => {
    setActiveSection("chat");
    setActiveConversationId(null);
    setMessages([]);
    setStreamingText("");
    setChatError(null);
  };

  const handleSendMessage = async (
    content: string,
    attachmentIds: string[] = [],
    options?: {
      selectedAction?: "resume_tailoring" | "company_research" | "ats_check" | "interview_prep" | null;
      selectedResumeId?: string | null;
    }
  ) => {
    setChatError(null);
    setIsGenerating(true);
    setStreamingText("");
    setToolStatus("Thinking...");

    try {
      let convId = activeConversationId;
      if (!convId) {
        const created = await api.createConversation(content.slice(0, 60));
        convId = created.id;
        setActiveConversationId(convId);
        setConversations((prev) => [created, ...prev]);
      }

      const optimisticUserMsg: ChatMessage = {
        id: `temp-${Date.now()}`,
        conversation_id: convId,
        role: "user",
        content_markdown: content,
        attachment_file_ids: attachmentIds,
        panel_payload: null,
        approval_gate: null,
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, optimisticUserMsg]);

      const csrfMatch = document.cookie.match(/(^| )csrf_token=([^;]+)/);
      const csrfToken = csrfMatch ? decodeURIComponent(csrfMatch[2]) : null;
      const response = await fetch(api.streamChatUrl(convId), {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {}),
        },
        body: JSON.stringify({
          content,
          attachment_file_ids: attachmentIds,
          ...(options?.selectedAction ? { selected_action: options.selectedAction } : {}),
          ...(options?.selectedResumeId ? { selected_resume_version_id: options.selectedResumeId } : {}),
        }),
      });

      if (!response.ok || !response.body) {
        throw new Error("Failed to stream response");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let currentEvent = "";
      let createdTailoredResume = false;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          if (line.startsWith("event: ")) {
            currentEvent = line.slice(7).trim();
          } else if (line.startsWith("data: ")) {
            const data = JSON.parse(line.slice(6));
            if (currentEvent === "tool_status") {
              setToolStatus(data.step);
            } else if (currentEvent === "panel_update") {
              if (typeof data.tailored_resume_version_id === "string") {
                setSelectedResumeId(data.tailored_resume_version_id);
                createdTailoredResume = true;
              }
            } else if (currentEvent === "token") {
              setStreamingText((prev) => prev + data.text);
            } else if (currentEvent === "error") {
              setChatError(data.detail || "Generation error");
            }
          }
        }
      }

      const refreshed = await api.getMessages(convId);
      setMessages(refreshed);
      if (createdTailoredResume) {
        await loadWorkspaceData();
      }
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Failed to send message");
    } finally {
      setIsGenerating(false);
      setStreamingText("");
      setToolStatus(null);
    }
  };

  const handleUploadAttachment = async (file: File): Promise<PendingAttachment | null> => {
    const res = await api.uploadAttachment(file);
    return { id: res.id, filename: res.filename, file_type: res.file_type };
  };

  const handleUploadResume = async (file: File, label?: string, documentId?: string) => {
    setResumeError(null);
    try {
      const version = await api.uploadResume(file, label, documentId);
      setResumes((prev) => [version, ...prev]);
      setSelectedResumeId(version.id);
      notify(`Uploaded "${version.display_name || file.name}"`, "success");
      await loadResumeLibrary();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Resume upload failed";
      setResumeError(msg);
      notify(msg, "error");
    }
  };

  const handleDeleteResume = async (versionId: string, cascadeTailored?: boolean) => {
    setResumeError(null);
    try {
      const res = await api.deleteResume(versionId, cascadeTailored);
      if (res.conflict) {
        setDeleteChoiceModal({ versionId, count: res.conflict });
        return;
      }
      setDeleteChoiceModal(null);
      notify("Resume updated successfully", "success");
      await loadWorkspaceData();
    } catch (err) {
      setResumeError(err instanceof Error ? err.message : "Failed to delete resume");
    }
  };

  if (authLoading) {
    return (
      <div className="flex h-screen items-center justify-center bg-white dark:bg-slate-950">
        <div className="flex flex-col items-center gap-3">
          <NexoraLogo size="lg" />
          <p className="text-xs font-medium text-slate-500">Loading NEXORA AI...</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <main className="relative flex min-h-screen items-center justify-center overflow-hidden bg-slate-50 px-4 py-10 dark:bg-slate-950">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_top,_var(--tw-gradient-stops))] from-indigo-100/60 via-transparent to-transparent dark:from-indigo-950/40" />
        <div className="relative z-10 grid w-full max-w-4xl items-center gap-8 lg:grid-cols-2">
          <div className="hidden space-y-6 lg:block">
            <div className="inline-flex items-center gap-2 rounded-full border border-indigo-200/80 bg-white/80 px-3 py-1 text-xs font-medium text-indigo-700 shadow-2xs dark:border-indigo-900 dark:bg-slate-900 dark:text-indigo-300">
              <Sparkles className="h-3.5 w-3.5" />
              One AI. One Career Journey.
            </div>
            <h2 className="text-3xl font-semibold tracking-tight text-slate-900 dark:text-slate-100">
              Your Personal AI Career Partner
            </h2>
            <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-400">
              Tailor resumes for specific roles, research companies with cited sources, analyze ATS
              readiness, and practice adaptive mock interviews — grounded in your verified profile.
            </p>
            <div className="space-y-3 text-xs text-slate-600 dark:text-slate-300">
              {[
                { icon: FileText, text: "Unlimited role-tailored resumes with PDF & DOCX export" },
                { icon: ShieldCheck, text: "Strict claim grounding — zero fabricated experience" },
                { icon: Briefcase, text: "Company research, study guides & adaptive mock interviews" },
              ].map(({ icon: Icon, text }) => (
                <div key={text} className="flex items-center gap-2.5">
                  <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-400">
                    <Icon className="h-3.5 w-3.5" />
                  </div>
                  <span>{text}</span>
                </div>
              ))}
            </div>
          </div>

          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.25 }}
            className="w-full rounded-2xl border border-slate-200/90 bg-white/95 p-8 shadow-xl shadow-slate-200/40 backdrop-blur-sm dark:border-slate-800 dark:bg-slate-900/95 dark:shadow-none"
          >
            <div className="mb-6 flex items-center gap-3">
              <NexoraLogo size="lg" />
              <div>
                <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
                  NEXORA AI
                </h1>
                <p className="text-xs text-slate-500">
                  Your Career. Your Partner. Your Next Move.
                </p>
              </div>
            </div>

          <form onSubmit={handleAuthSubmit} className="space-y-4">
            {authMode === "register" && (
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Full Name
                </label>
                <input
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                />
              </div>
            )}
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                Email
              </label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                Password
              </label>
              <input
                type="password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              />
            </div>

            {authError && (
              <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-950/60 dark:text-rose-300">
                {authError}
              </p>
            )}

            <button
              type="submit"
              className="w-full rounded-lg bg-indigo-600 py-2.5 text-sm font-medium text-white transition hover:bg-indigo-500"
            >
              {authMode === "login" ? "Sign In" : "Create Account"}
            </button>
          </form>

          <p className="mt-4 text-center text-xs text-slate-500">
            {authMode === "login" ? "New to NEXORA AI? " : "Already have an account? "}
            <button
              type="button"
              onClick={() => {
                setAuthMode(authMode === "login" ? "register" : "login");
                setAuthError(null);
              }}
              className="font-medium text-indigo-600 hover:underline dark:text-indigo-400"
            >
              {authMode === "login" ? "Create an account" : "Sign in"}
            </button>
          </p>
          </motion.div>
        </div>
      </main>
    );
  }

  const masterResumes = resumes.filter((r) => r.version_type !== "job_specific");
  const tailoredResumes = resumes.filter((r) => r.version_type === "job_specific");

  return (
    <div className="flex h-screen overflow-hidden bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {showOnboarding && (
        <OnboardingModal
          open={showOnboarding}
          onComplete={async (rv) => {
            setShowOnboarding(false);
            setSelectedResumeId(rv.id);
            await loadWorkspaceData();
          }}
        />
      )}

      {compareModal && (
        <div className="animate-fade-in fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="animate-fade-in-up flex max-h-[85vh] w-full max-w-5xl flex-col rounded-2xl border border-slate-200 bg-white shadow-xl dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
              <h3 className="text-sm font-semibold">Side-by-Side Resume Comparison</h3>
              <button
                type="button"
                onClick={() => setCompareModal(null)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="grid flex-1 gap-4 overflow-y-auto p-5 md:grid-cols-2">
              {compareModal.map((doc) => (
                <div key={doc.id} className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
                  <p className="mb-2 text-xs font-semibold text-indigo-600">
                    {doc.display_name || "Resume"} ({doc.company_name || "Master"})
                  </p>
                  <pre className="whitespace-pre-wrap font-sans text-[11px] leading-relaxed text-slate-700 dark:text-slate-300">
                    {doc.extracted_content?.raw_text || "No text available"}
                  </pre>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {previewResume && (
        <div className="animate-fade-in fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="animate-fade-in-up flex max-h-[85vh] w-full max-w-2xl flex-col rounded-2xl border border-slate-200 bg-white shadow-xl dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
              <h3 className="text-sm font-semibold">{previewResume.display_name || "Resume Preview"}</h3>
              <button
                type="button"
                aria-label="Close preview"
                onClick={() => setPreviewResume(null)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <pre className="flex-1 overflow-y-auto whitespace-pre-wrap p-5 font-sans text-xs leading-relaxed text-slate-700 dark:text-slate-300">
              {previewResume.extracted_content?.raw_text ||
                (() => {
                  const ec = previewResume.extracted_content as Record<string, unknown>;
                  const parts: string[] = [];
                  if (typeof ec.candidate_header === "string" && ec.candidate_header)
                    parts.push(ec.candidate_header);
                  if (typeof ec.summary === "string" && ec.summary)
                    parts.push(`SUMMARY\n${ec.summary}`);
                  if (Array.isArray(ec.skills) && ec.skills.length)
                    parts.push(`SKILLS\n${ec.skills.join(", ")}`);
                  if (Array.isArray(ec.experience_bullets) && ec.experience_bullets.length)
                    parts.push(
                      `EXPERIENCE\n${ec.experience_bullets
                        .map((b) =>
                          typeof b === "object" && b !== null && "claim_text" in b
                            ? `• ${String((b as { claim_text: unknown }).claim_text)}`
                            : `• ${String(b)}`
                        )
                        .join("\n")}`
                    );
                  if (Array.isArray(ec.project_bullets) && ec.project_bullets.length)
                    parts.push(
                      `PROJECTS\n${ec.project_bullets
                        .map((p) =>
                          typeof p === "object" && p !== null && "claim_text" in p
                            ? `• ${String((p as { claim_text: unknown }).claim_text)}`
                            : `• ${String(p)}`
                        )
                        .join("\n")}`
                    );
                  return parts.join("\n\n") || "Resume preview ready for PDF/DOCX export.";
                })()}
            </pre>
            <div className="flex justify-end gap-2 border-t border-slate-200 px-5 py-3 dark:border-slate-800">
              <a
                href={api.exportResumeUrl(previewResume.id, "pdf")}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
              >
                Download PDF
              </a>
              <a
                href={api.exportResumeUrl(previewResume.id, "docx")}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium dark:border-slate-700"
              >
                Download DOCX
              </a>
            </div>
          </div>
        </div>
      )}

      {deleteChoiceModal && (
        <div className="animate-fade-in fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="animate-fade-in-up w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900">
            <h3 className="text-base font-semibold">Delete Master Resume?</h3>
            <p className="mt-2 text-xs text-slate-600 dark:text-slate-300">
              This Master Resume has <strong>{deleteChoiceModal.count}</strong> associated tailored
              resume(s). How would you like to proceed?
            </p>
            <div className="mt-4 space-y-2">
              <button
                type="button"
                onClick={() => handleDeleteResume(deleteChoiceModal.versionId, false)}
                className="w-full rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2 text-left text-xs font-medium text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-200"
              >
                Delete Master Resume &amp; preserve tailored versions as archived
              </button>
              <button
                type="button"
                onClick={() => handleDeleteResume(deleteChoiceModal.versionId, true)}
                className="w-full rounded-lg bg-rose-600 px-3 py-2 text-left text-xs font-medium text-white hover:bg-rose-500"
              >
                Delete Master Resume AND all associated tailored versions
              </button>
              <button
                type="button"
                onClick={() => setDeleteChoiceModal(null)}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      <Sidebar
        user={user}
        activeSection={activeSection}
        onSelectSection={setActiveSection}
        conversations={conversations}
        activeConversationId={activeConversationId}
        onSelectConversation={handleSelectConversation}
        onSearchConversations={async (q) => {
          const list = await api.listConversations(q);
          setConversations(list);
        }}
        onRenameConversation={async (id, title) => {
          const updated = await api.renameConversation(id, title);
          setConversations((prev) => prev.map((c) => (c.id === id ? updated : c)));
        }}
        onDeleteConversation={async (id) => {
          await api.deleteConversation(id);
          setConversations((prev) => prev.filter((c) => c.id !== id));
          if (activeConversationId === id) {
            handleNewChat();
          }
        }}
        onNewChat={handleNewChat}
        onLogout={handleLogout}
        mobileOpen={mobileSidebarOpen}
        onCloseMobile={() => setMobileSidebarOpen(false)}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        theme={theme}
        onToggleTheme={toggleTheme}
      />

      <div className="flex flex-1 flex-col overflow-hidden">
        <header className="flex items-center justify-between border-b border-slate-200 px-4 py-2.5 dark:border-slate-800">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setMobileSidebarOpen(true)}
              className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 lg:hidden dark:hover:bg-slate-800"
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </button>
            <span className="text-sm font-medium capitalize text-slate-700 dark:text-slate-200">
              {activeSection === "chat" ? "NEXORA AI" : activeSection.replace(/_/g, " ")}
            </span>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden text-sm font-medium text-slate-600 md:inline dark:text-slate-300">
              {user.full_name || user.email}
            </span>
            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-sm font-medium text-slate-700 transition hover:border-rose-200 hover:bg-rose-50 hover:text-rose-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:border-rose-900 dark:hover:bg-rose-950/40 dark:hover:text-rose-400"
              title="Sign out"
            >
              Sign out
            </button>
          </div>
        </header>

        {activeSection === "chat" ? (
          <ChatWorkspace
            messages={messages}
            streamingText={streamingText}
            toolStatus={toolStatus}
            isGenerating={isGenerating}
            error={chatError}
            latestResume={resumes.find((r) => r.id === selectedResumeId) ?? resumes[0] ?? null}
            resumes={resumes}
            onSendMessage={handleSendMessage}
            onUploadAttachment={handleUploadAttachment}
            onPreviewResume={(versionId) => {
              const found = resumes.find((r) => r.id === versionId);
              if (found) {
                setPreviewResume(found);
              } else {
                api.listResumes().then((all) => {
                  setResumes(all);
                  const target = all.find((x) => x.id === versionId);
                  if (target) setPreviewResume(target);
                });
              }
            }}
            onOpenResumeLibrary={() => setActiveSection("resumes")}
          />
        ) : activeSection === "profile" ? (
          <CareerProfileView />
        ) : activeSection === "mock_interview" ? (
          <MockInterviewView resumes={resumes} />
        ) : activeSection === "ats_checker" ? (
          <AtsCheckerView
            resumes={resumes}
            onDiscussInChat={(prompt) => {
              handleNewChat();
              handleSendMessage(prompt);
            }}
          />
        ) : activeSection === "interview" ? (
          <InterviewPrepView
            resumes={resumes}
            onAskDoubt={(prompt) => {
              handleNewChat();
              handleSendMessage(prompt);
            }}
          />
        ) : (
          <div className="flex-1 overflow-y-auto p-6">
            <div className="animate-fade-in-up mx-auto max-w-4xl space-y-6">
              {activeSection === "resumes" && (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <h2 className="text-xl font-semibold">Resume Library</h2>
                      <p className="text-xs text-slate-500">
                        Maintain 1–4 Master Resumes linked to your unified Career Profile, plus
                        role-specific Tailored Resumes.
                      </p>
                    </div>
                    <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-medium text-white transition hover:bg-indigo-500">
                      <Upload className="h-3.5 w-3.5" />
                      Upload Master Resume ({masterResumes.length}/4)
                      <input
                        type="file"
                        accept=".pdf,.docx,.txt"
                        className="hidden"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) handleUploadResume(f);
                          e.target.value = "";
                        }}
                      />
                    </label>
                  </div>

                  {resumeError && (
                    <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-950/60 dark:text-rose-300">
                      {resumeError}
                    </p>
                  )}

                  <div className="space-y-3">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                      A. Master Resumes ({masterResumes.length}/4)
                    </h3>
                    {masterResumes.length === 0 ? (
                      <p className="text-sm text-slate-500">No Master Resumes uploaded yet.</p>
                    ) : (
                      masterResumes.map((r) => {
                        const resumeTitle = r.display_name || "Master Resume";
                        const isEditing = editingResumeId === r.id;
                        return (
                          <div
                            key={r.id}
                            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-4 dark:border-slate-800"
                          >
                            <div className="min-w-0 flex-1">
                              {isEditing ? (
                                <div className="flex items-center gap-2">
                                  <input
                                    type="text"
                                    value={editingResumeName}
                                    onChange={(e) => setEditingResumeName(e.target.value)}
                                    onKeyDown={(e) => {
                                      if (e.key === "Enter") handleSaveResumeName(r.id);
                                      if (e.key === "Escape") setEditingResumeId(null);
                                    }}
                                    aria-label="Resume name"
                                    className="w-full max-w-xs rounded-md border border-indigo-300 px-2.5 py-1 text-sm text-slate-900 dark:bg-slate-800 dark:text-slate-100"
                                    autoFocus
                                  />
                                  <button
                                    type="button"
                                    disabled={savingResumeName}
                                    onClick={() => handleSaveResumeName(r.id)}
                                    className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white"
                                  >
                                    <Check className="h-3.5 w-3.5" />
                                    Save
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => setEditingResumeId(null)}
                                    className="rounded-md border border-slate-200 p-1 text-slate-500"
                                  >
                                    <X className="h-3.5 w-3.5" />
                                  </button>
                                </div>
                              ) : (
                                <p className="text-sm font-medium">{resumeTitle}</p>
                              )}
                              <p className="mt-0.5 text-xs text-slate-500">
                                Master Resume · Saved {new Date(r.created_at).toLocaleDateString()}
                              </p>
                            </div>
                            <div className="flex flex-wrap items-center gap-1.5">
                              {!isEditing && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditingResumeId(r.id);
                                    setEditingResumeName(resumeTitle);
                                  }}
                                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700"
                                >
                                  <Pencil className="h-3 w-3" />
                                  Rename
                                </button>
                              )}
                              <label className="cursor-pointer rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700">
                                Replace
                                <input
                                  type="file"
                                  accept=".pdf,.docx,.txt"
                                  className="hidden"
                                  onChange={(e) => {
                                    const f = e.target.files?.[0];
                                    if (f) handleUploadResume(f, resumeTitle, r.document_id);
                                    e.target.value = "";
                                  }}
                                />
                              </label>
                              <a
                                href={api.exportResumeUrl(r.id, "pdf", true)}
                                target="_blank"
                                rel="noreferrer"
                                className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100"
                              >
                                PDF
                              </a>
                              <button
                                type="button"
                                onClick={() => setPreviewResume(r)}
                                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700"
                              >
                                Preview
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDeleteResume(r.id)}
                                className="rounded-lg border border-slate-200 p-1.5 text-slate-400 hover:text-rose-600 dark:border-slate-700"
                                title="Delete resume"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>

                  <div className="space-y-3 pt-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                        B. All Library Resumes — Scalable View ({libTotal} matching · {libMasterCount} Master · {libTailoredCount} Tailored)
                      </h3>
                      {compareIds.length === 2 && (
                        <button
                          type="button"
                          onClick={() => {
                            const a = resumes.find((x) => x.id === compareIds[0]);
                            const b = resumes.find((x) => x.id === compareIds[1]);
                            if (a && b) setCompareModal([a, b]);
                          }}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
                        >
                          <GitCompare className="h-3.5 w-3.5" />
                          Compare Selected (2)
                        </button>
                      )}
                    </div>

                    {/* Search, Filter, Sort Toolbar */}
                    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-900">
                      <div className="relative flex-1 min-w-[180px]">
                        <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
                        <input
                          type="text"
                          value={libQuery}
                          onChange={(e) => {
                            setLibQuery(e.target.value);
                            setLibOffset(0);
                          }}
                          placeholder="Search by name, company, or role..."
                          className="w-full rounded-lg border border-slate-200 bg-white py-1.5 pl-8 pr-2.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                        />
                      </div>
                      <select
                        value={libType}
                        onChange={(e) => {
                          setLibType(e.target.value as "all" | "master" | "tailored");
                          setLibOffset(0);
                        }}
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                      >
                        <option value="all">All Types</option>
                        <option value="tailored">Tailored Only</option>
                        <option value="master">Master Only</option>
                      </select>
                      <select
                        value={libArchived}
                        onChange={(e) => {
                          setLibArchived(e.target.value as "false" | "true" | "all");
                          setLibOffset(0);
                        }}
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                      >
                        <option value="false">Active</option>
                        <option value="true">Archived</option>
                        <option value="all">Active &amp; Archived</option>
                      </select>
                      <select
                        value={libSort}
                        onChange={(e) => {
                          setLibSort(e.target.value as "newest" | "oldest" | "company");
                          setLibOffset(0);
                        }}
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                      >
                        <option value="newest">Newest First</option>
                        <option value="oldest">Oldest First</option>
                        <option value="company">Company A–Z</option>
                      </select>
                    </div>

                    {libItems.length === 0 ? (
                      <p className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-400 dark:border-slate-800">
                        No resumes match your current filters.
                      </p>
                    ) : (
                      libItems.map((r) => {
                        const isChecked = compareIds.includes(r.id);
                        return (
                          <div
                            key={r.id}
                            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-4 dark:border-slate-800"
                          >
                            <div className="flex min-w-0 flex-1 items-start gap-3">
                              <input
                                type="checkbox"
                                checked={isChecked}
                                onChange={(e) => {
                                  if (e.target.checked) {
                                    setCompareIds((prev) => [...prev.slice(-1), r.id]);
                                  } else {
                                    setCompareIds((prev) => prev.filter((id) => id !== r.id));
                                  }
                                }}
                                title="Select up to 2 resumes to compare"
                                className="mt-1"
                              />
                              <div className="min-w-0 flex-1">
                                <p className="text-sm font-medium">{r.display_name || "Resume"}</p>
                                <p className="mt-0.5 text-xs text-slate-500">
                                  {r.version_type === "job_specific" ? "Tailored" : "Master"}
                                  {r.company_name ? ` · ${r.company_name}` : ""}
                                  {r.role_title ? ` · ${r.role_title}` : ""}
                                  {` · v${r.version_number} · ${new Date(r.created_at).toLocaleDateString()}`}
                                  {r.is_archived ? " · [Archived]" : ""}
                                </p>
                              </div>
                            </div>
                            <div className="flex items-center gap-1.5">
                              <a
                                href={api.exportResumeUrl(r.id, "pdf")}
                                className="rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
                              >
                                PDF
                              </a>
                              <a
                                href={api.exportResumeUrl(r.id, "docx")}
                                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700"
                              >
                                DOCX
                              </a>
                              <button
                                type="button"
                                onClick={() => setPreviewResume(r)}
                                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700"
                              >
                                Preview
                              </button>
                              <button
                                type="button"
                                onClick={async () => {
                                  await api.toggleArchiveResume(r.id, !r.is_archived);
                                  await loadResumeLibrary();
                                }}
                                className="rounded-lg border border-slate-200 p-1.5 text-slate-400 hover:text-indigo-600 dark:border-slate-700"
                                title={r.is_archived ? "Unarchive" : "Archive"}
                              >
                                <Archive className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDeleteResume(r.id)}
                                className="rounded-lg border border-slate-200 p-1.5 text-slate-400 hover:text-rose-600 dark:border-slate-700"
                                title="Delete resume"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>
                        );
                      })
                    )}

                    {/* Pagination Controls */}
                    {libTotal > 20 && (
                      <div className="flex items-center justify-between pt-2 text-xs text-slate-500">
                        <span>
                          Showing {libOffset + 1}–{Math.min(libOffset + 20, libTotal)} of {libTotal}
                        </span>
                        <div className="flex gap-2">
                          <button
                            type="button"
                            disabled={libOffset === 0}
                            onClick={() => setLibOffset((o) => Math.max(0, o - 20))}
                            className="rounded-lg border border-slate-200 px-3 py-1 disabled:opacity-40 dark:border-slate-700"
                          >
                            Previous
                          </button>
                          <button
                            type="button"
                            disabled={libOffset + 20 >= libTotal}
                            onClick={() => setLibOffset((o) => o + 20)}
                            className="rounded-lg border border-slate-200 px-3 py-1 disabled:opacity-40 dark:border-slate-700"
                          >
                            Next
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </>
              )}

              {activeSection === "settings" && (
                <div className="space-y-6">
                  <h2 className="text-xl font-semibold">Settings &amp; Privacy Control</h2>
                  <div className="space-y-4 rounded-xl border border-slate-200 p-5 dark:border-slate-800">
                    <div className="flex items-center justify-between">
                      <div>
                        <p className="text-sm font-medium">Appearance Theme</p>
                        <p className="text-xs text-slate-500">Switch between Light and Dark mode</p>
                      </div>
                      <button
                        type="button"
                        onClick={toggleTheme}
                        className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium dark:border-slate-700"
                      >
                        Current: {theme === "dark" ? "Dark" : "Light"}
                      </button>
                    </div>
                  </div>

                  <div className="rounded-xl border border-rose-200 bg-rose-50/40 p-5 dark:border-rose-900 dark:bg-rose-950/20">
                    <h3 className="text-sm font-semibold text-rose-700 dark:text-rose-300">
                      Danger Zone — Delete Account
                    </h3>
                    <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                      Permanently delete your NEXORA AI account, Career Profile, all Master &amp;
                      Tailored Resumes, Applications, Conversations, and private storage files.
                    </p>
                    <button
                      type="button"
                      onClick={async () => {
                        if (
                          window.confirm(
                            "Are you sure you want to permanently delete your account and all data? This cannot be undone."
                          )
                        ) {
                          await api.deleteAccount();
                          setUser(null);
                        }
                      }}
                      className="mt-3 rounded-lg bg-rose-600 px-4 py-2 text-xs font-medium text-white hover:bg-rose-500"
                    >
                      Permanently Delete My Account
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
