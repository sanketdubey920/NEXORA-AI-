"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  Bookmark,
  CheckCircle2,
  Download,
  Eye,
  FileText,
  History,
  Loader2,
  MessageSquare,
  Search,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import {
  api,
  type InterviewPrepSessionItem,
  type InterviewQuestionItem,
  type ResumeVersion,
} from "@/lib/api";

interface InterviewPrepViewProps {
  resumes: ResumeVersion[];
  onAskDoubt?: (prompt: string) => void;
}

const CATEGORY_LABELS: Record<string, string> = {
  resume_based: "Resume-Based",
  technical_skills: "Technical Skills",
  programming_languages: "Programming Languages",
  dsa: "Data Structures & Algorithms",
  dbms_sql: "DBMS & SQL",
  operating_systems: "Operating Systems",
  oop: "Object-Oriented Programming",
  ai_ml: "AI & Machine Learning",
  project_based: "Project-Based",
  problem_solving: "Problem-Solving",
  hr: "HR Interview",
  behavioral: "Behavioral",
};

export function InterviewPrepView({ resumes, onAskDoubt }: InterviewPrepViewProps) {
  const defaultResumeId = useMemo(() => {
    const master = resumes.find(
      (r) => r.version_type === "original" || r.version_type === "user_updated"
    );
    return master?.id || resumes[0]?.id || "";
  }, [resumes]);

  const [sourceMode, setSourceMode] = useState<"existing" | "upload">("existing");
  const [resumeId, setResumeId] = useState(defaultResumeId);
  const [externalFile, setExternalFile] = useState<File | null>(null);
  const [previewInfo, setPreviewInfo] = useState<{
    filename: string;
    file_type: string;
    page_count: number;
    text_preview: string;
    warnings: string[];
  } | null>(null);
  const [showPreview, setShowPreview] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);

  const [sessions, setSessions] = useState<InterviewPrepSessionItem[]>([]);
  const [activeSession, setActiveSession] = useState<InterviewPrepSessionItem | null>(null);
  const [questions, setQuestions] = useState<InterviewQuestionItem[]>([]);
  const [studyFocus, setStudyFocus] = useState<string[]>([]);

  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [topicFilter, setTopicFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [onlySaved, setOnlySaved] = useState(false);

  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [practiceDrafts, setPracticeDrafts] = useState<Record<string, string>>({});
  const [evaluatingId, setEvaluatingId] = useState<string | null>(null);

  useEffect(() => {
    if (!resumeId && defaultResumeId) {
      setResumeId(defaultResumeId);
    }
  }, [defaultResumeId, resumeId]);

  const loadSessions = async () => {
    try {
      const list = await api.listInterviewPrepSessions();
      setSessions(list);
      if (list.length > 0 && !activeSession) {
        const detail = await api.getInterviewPrepSession(list[0].id);
        setActiveSession(detail.session);
        setQuestions(detail.questions);
        setStudyFocus(detail.study_focus || []);
      }
    } catch {
      // Ignore if unauthenticated
    }
  };

  useEffect(() => {
    loadSessions();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] || null;
    setExternalFile(file);
    setPreviewInfo(null);
    setShowPreview(false);
    setError(null);
    if (!file) return;

    setPreviewLoading(true);
    try {
      const info = await api.previewExternalResumeForPrep(file);
      setPreviewInfo(info);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to parse uploaded resume");
      setExternalFile(null);
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (sourceMode === "upload" && !externalFile) {
      setError("Please upload a PDF or DOCX resume first.");
      return;
    }
    if (sourceMode === "existing" && !resumeId) {
      setError("Please select an existing resume or upload an external resume.");
      return;
    }
    setGenerating(true);
    try {
      const res = await api.generateResumeInterviewPrep({
        resumeVersionId: sourceMode === "existing" ? resumeId : undefined,
        file: sourceMode === "upload" ? externalFile : null,
        maxQuestions: 10,
      });
      setActiveSession(res.session);
      setQuestions(res.questions);
      setStudyFocus(res.study_focus || []);
      setExpandedId(res.questions[0]?.id ?? null);
      setCategoryFilter("all");
      setTopicFilter("all");
      const updatedList = await api.listInterviewPrepSessions();
      setSessions(updatedList);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate interview preparation");
    } finally {
      setGenerating(false);
    }
  };

  const handleSelectSession = async (sessionId: string) => {
    setError(null);
    try {
      const detail = await api.getInterviewPrepSession(sessionId);
      setActiveSession(detail.session);
      setQuestions(detail.questions);
      setStudyFocus(detail.study_focus || []);
      setExpandedId(detail.questions[0]?.id ?? null);
      setCategoryFilter("all");
      setTopicFilter("all");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load preparation session");
    }
  };

  const handleDeleteSession = async (sessionId: string) => {
    try {
      await api.deleteInterviewPrepSession(sessionId);
      const remaining = sessions.filter((s) => s.id !== sessionId);
      setSessions(remaining);
      if (activeSession?.id === sessionId) {
        if (remaining.length > 0) {
          await handleSelectSession(remaining[0].id);
        } else {
          setActiveSession(null);
          setQuestions([]);
          setStudyFocus([]);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete session");
    }
  };

  const togglePracticed = async (q: InterviewQuestionItem) => {
    const updated = await api.updateInterviewQuestion(q.id, { is_practiced: !q.is_practiced });
    setQuestions((prev) =>
      prev.map((item) => (item.id === q.id ? { ...item, is_practiced: updated.is_practiced } : item))
    );
  };

  const toggleSaved = async (q: InterviewQuestionItem) => {
    const updated = await api.updateInterviewQuestion(q.id, { is_saved: !q.is_saved });
    setQuestions((prev) =>
      prev.map((item) => (item.id === q.id ? { ...item, is_saved: updated.is_saved } : item))
    );
  };

  const handleEvaluatePractice = async (q: InterviewQuestionItem) => {
    const answerText = (practiceDrafts[q.id] ?? q.answer_framework?.last_user_answer ?? "").trim();
    if (answerText.length < 5) {
      setError("Please write at least a short answer (5+ characters) before evaluating.");
      return;
    }
    setError(null);
    setEvaluatingId(q.id);
    try {
      const res = await api.evaluateInterviewPrepAnswer(q.id, answerText);
      setQuestions((prev) =>
        prev.map((item) =>
          item.id === q.id
            ? {
                ...item,
                is_practiced: res.is_practiced,
                answer_framework: {
                  ...item.answer_framework,
                  last_user_answer: answerText,
                  last_evaluation: res.evaluation,
                },
              }
            : item
        )
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to evaluate practice answer");
    } finally {
      setEvaluatingId(null);
    }
  };

  const topics = Array.from(new Set(questions.map((q) => q.topic || "General")));
  const categories = Array.from(new Set(questions.map((q) => q.category || "resume_based")));
  const practicedCount = questions.filter((q) => q.is_practiced).length;

  const filtered = questions.filter((q) => {
    if (topicFilter !== "all" && (q.topic || "General") !== topicFilter) return false;
    if (categoryFilter !== "all" && (q.category || "resume_based") !== categoryFilter) return false;
    if (onlySaved && !q.is_saved) return false;
    if (searchQuery.trim()) {
      const needle = searchQuery.trim().toLowerCase();
      if (
        !q.question_text.toLowerCase().includes(needle) &&
        !(q.topic || "").toLowerCase().includes(needle) &&
        !(q.category || "").toLowerCase().includes(needle)
      ) {
        return false;
      }
    }
    return true;
  });

  const masterResumes = resumes.filter(
    (r) => r.version_type === "original" || r.version_type === "user_updated"
  );
  const tailoredResumes = resumes.filter((r) => r.version_type === "job_specific");

  return (
    <div className="flex-1 overflow-y-auto p-6">
      <div className="animate-fade-in-up mx-auto max-w-5xl space-y-6">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Sparkles className="h-7 w-7 text-indigo-600" />
            <div>
              <h2 className="text-[28px] font-semibold tracking-tight text-slate-900 dark:text-slate-100">
                Interview Preparation Center
              </h2>
              <p className="mt-0.5 text-[16px] leading-relaxed text-slate-500">
                Select your resume or upload a PDF/DOCX to generate personalized interview questions,
                complete answers, and an automatic downloadable PDF guide.
              </p>
            </div>
          </div>

          {activeSession && activeSession.has_pdf && (
            <a
              href={api.interviewPrepSessionPdfUrl(activeSession.id)}
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-[16px] font-medium text-white shadow-sm hover:bg-indigo-500"
            >
              <Download className="h-4 w-4" />
              Download Session PDF
            </a>
          )}
        </div>

        {/* Source Selector Form (NO JD / Target Company / Target Role) */}
        <form
          onSubmit={handleGenerate}
          className="space-y-5 card-interactive rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900"
        >
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setSourceMode("existing")}
              className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-[16px] font-medium transition ${
                sourceMode === "existing"
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
              }`}
            >
              <FileText className="h-4 w-4" />
              Option A: Existing Resume
            </button>
            <button
              type="button"
              onClick={() => setSourceMode("upload")}
              className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-[16px] font-medium transition ${
                sourceMode === "upload"
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
              }`}
            >
              <Upload className="h-4 w-4" />
              Option B: Upload External Resume (PDF / DOCX)
            </button>
          </div>

          {sourceMode === "existing" ? (
            <div>
              <label className="mb-1.5 block text-[16px] font-medium text-slate-700 dark:text-slate-300">
                Select Master Resume or Resume Library Version
              </label>
              <select
                value={resumeId}
                onChange={(e) => setResumeId(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-[16px] text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              >
                {resumes.length === 0 && <option value="">No saved resumes found</option>}
                {masterResumes.length > 0 && (
                  <optgroup label="Master Resumes">
                    {masterResumes.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.display_name} (v{r.version_number})
                      </option>
                    ))}
                  </optgroup>
                )}
                {tailoredResumes.length > 0 && (
                  <optgroup label="Tailored Resumes (Resume Library)">
                    {tailoredResumes.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.display_name} (v{r.version_number})
                      </option>
                    ))}
                  </optgroup>
                )}
              </select>
            </div>
          ) : (
            <div className="space-y-3">
              <label className="block text-[16px] font-medium text-slate-700 dark:text-slate-300">
                Upload PDF or DOCX Resume (Used only for this preparation; does not overwrite your Master Resume)
              </label>
              <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-slate-300 bg-slate-50/70 px-4 py-6 text-center transition hover:border-indigo-400 dark:border-slate-700 dark:bg-slate-800/50">
                <Upload className="h-6 w-6 text-indigo-600" />
                <span className="text-[16px] font-medium text-slate-700 dark:text-slate-200">
                  {externalFile ? externalFile.name : "Click to select a PDF or DOCX resume"}
                </span>
                <input
                  type="file"
                  accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                  onChange={handleFileChange}
                  className="hidden"
                />
              </label>

              {previewLoading && (
                <p className="flex items-center gap-2 text-[16px] text-slate-500">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Extracting and validating resume...
                </p>
              )}

              {previewInfo && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 dark:border-slate-700 dark:bg-slate-800/60">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[16px] font-medium text-slate-800 dark:text-slate-200">
                      Ready: {previewInfo.filename} ({previewInfo.file_type.toUpperCase()},{" "}
                      {previewInfo.page_count} page{previewInfo.page_count === 1 ? "" : "s"})
                    </span>
                    <button
                      type="button"
                      onClick={() => setShowPreview((v) => !v)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1 text-[16px] font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200"
                    >
                      <Eye className="h-3.5 w-3.5" />
                      {showPreview ? "Hide Preview" : "Preview Extracted Text"}
                    </button>
                  </div>
                  {showPreview && (
                    <pre className="mt-3 max-h-56 overflow-y-auto whitespace-pre-wrap rounded-lg bg-white p-3 text-[13.5px] leading-relaxed text-slate-700 dark:bg-slate-900 dark:text-slate-300">
                      {previewInfo.text_preview}
                    </pre>
                  )}
                </div>
              )}
            </div>
          )}

          {error && (
            <p className="rounded-xl bg-rose-50 px-4 py-2.5 text-[16px] text-rose-700 dark:bg-rose-950/60 dark:text-rose-300">
              {error}
            </p>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3">
            <button
              type="submit"
              disabled={generating || previewLoading}
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-[16px] font-semibold text-white shadow-sm hover:bg-indigo-500 disabled:opacity-50"
            >
              {generating && <Loader2 className="h-4 w-4 animate-spin" />}
              {generating ? "Analyzing Resume & Building PDF..." : "Generate Interview Preparation"}
            </button>
            {activeSession && (
              <span className="text-[16px] text-slate-500">
                Active session: <strong className="text-slate-700 dark:text-slate-300">{activeSession.resume_reference}</strong>
              </span>
            )}
          </div>
        </form>

        {/* Preparation History */}
        {sessions.length > 0 && (
          <div className="card-interactive rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex items-center gap-2">
              <History className="h-4 w-4 text-indigo-600" />
              <h3 className="text-[18px] font-semibold text-slate-900 dark:text-slate-100">
                Interview Preparation History ({sessions.length})
              </h3>
            </div>
            <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
              {sessions.map((s) => {
                const isSelected = activeSession?.id === s.id;
                return (
                  <div
                    key={s.id}
                    className={`flex items-center justify-between gap-2 rounded-xl border p-3 transition ${
                      isSelected
                        ? "border-indigo-500 bg-indigo-50/70 dark:bg-indigo-950/30"
                        : "border-slate-200 hover:border-slate-300 dark:border-slate-700"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => handleSelectSession(s.id)}
                      className="min-w-0 flex-1 text-left"
                    >
                      <p className="truncate text-[16px] font-semibold text-slate-900 dark:text-slate-100">
                        {s.resume_reference}
                      </p>
                      <p className="text-[16px] text-slate-500">
                        {new Date(s.created_at).toLocaleDateString()} · {s.question_count} Q&As
                      </p>
                    </button>
                    <div className="flex shrink-0 items-center gap-1">
                      {s.has_pdf && (
                        <a
                          href={api.interviewPrepSessionPdfUrl(s.id)}
                          title="Download session PDF"
                          className="rounded-lg p-1.5 text-indigo-600 hover:bg-indigo-100 dark:hover:bg-indigo-900/40"
                        >
                          <Download className="h-4 w-4" />
                        </a>
                      )}
                      <button
                        type="button"
                        onClick={() => handleDeleteSession(s.id)}
                        title="Delete session"
                        className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 dark:hover:bg-rose-950/40"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {studyFocus.length > 0 && (
          <div className="rounded-xl border border-indigo-200 bg-indigo-50/60 p-4 text-[16px] text-indigo-900 dark:border-indigo-900/40 dark:bg-indigo-950/20 dark:text-indigo-200">
            <strong>Key Preparation Focus:</strong> {studyFocus.join(" · ")}
          </div>
        )}

        {/* Filter Bar */}
        {questions.length > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[16px] dark:border-slate-800 dark:bg-slate-900">
            <span className="font-medium text-slate-700 dark:text-slate-300">
              Progress: {practicedCount} / {questions.length} practiced
            </span>
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search questions..."
                  className="rounded-lg border border-slate-200 py-1.5 pl-8 pr-3 text-[16px] dark:border-slate-700 dark:bg-slate-800"
                />
              </div>
              <select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-[16px] dark:border-slate-700 dark:bg-slate-800"
              >
                <option value="all">All Categories</option>
                {categories.map((c) => (
                  <option key={c} value={c}>
                    {CATEGORY_LABELS[c] || c.replace(/_/g, " ").toUpperCase()}
                  </option>
                ))}
              </select>
              <select
                value={topicFilter}
                onChange={(e) => setTopicFilter(e.target.value)}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-[16px] dark:border-slate-700 dark:bg-slate-800"
              >
                <option value="all">All Topics</option>
                {topics.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => setOnlySaved(!onlySaved)}
                className={`rounded-lg border px-3 py-1.5 font-medium ${
                  onlySaved
                    ? "border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300"
                    : "border-slate-200 text-slate-600 dark:border-slate-700 dark:text-slate-300"
                }`}
              >
                Saved Only
              </button>
            </div>
          </div>
        )}

        {/* Question & Answer Cards */}
        <div className="space-y-3.5">
          {filtered.map((q) => {
            const expanded = expandedId === q.id;
            return (
              <div
                key={q.id}
                className="card-interactive rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-start justify-between gap-3">
                  <button
                    type="button"
                    onClick={() => setExpandedId(expanded ? null : q.id)}
                    className="flex-1 text-left"
                  >
                    <div className="mb-2 flex flex-wrap items-center gap-2 text-[16px]">
                      <span className="rounded-md bg-indigo-50 px-2.5 py-0.5 font-medium text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                        Priority {q.priority}
                      </span>
                      <span className="rounded-md bg-slate-100 px-2.5 py-0.5 font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        {CATEGORY_LABELS[q.category] || q.category.replace(/_/g, " ")}
                      </span>
                      <span className="rounded-md bg-slate-100 px-2.5 py-0.5 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                        {q.topic || "General"}
                      </span>
                      <span className="rounded-md bg-slate-100 px-2.5 py-0.5 capitalize text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                        {q.difficulty}
                      </span>
                    </div>
                    <p className="text-[17px] font-semibold leading-snug text-slate-900 dark:text-slate-100">
                      {q.question_text}
                    </p>
                  </button>

                  <div className="flex shrink-0 items-center gap-1">
                    <button
                      type="button"
                      onClick={() => togglePracticed(q)}
                      title="Mark practiced"
                      className={`rounded-lg p-2 ${
                        q.is_practiced
                          ? "bg-emerald-50 text-emerald-600 dark:bg-emerald-950/40"
                          : "text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                      }`}
                    >
                      <CheckCircle2 className="h-4 w-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleSaved(q)}
                      title="Bookmark question"
                      className={`rounded-lg p-2 ${
                        q.is_saved
                          ? "bg-amber-50 text-amber-600 dark:bg-amber-950/40"
                          : "text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                      }`}
                    >
                      <Bookmark className="h-4 w-4" />
                    </button>
                  </div>
                </div>

                {expanded && (
                  <div className="mt-4 space-y-3 border-t border-slate-100 pt-4 text-[16.5px] leading-relaxed text-slate-700 dark:border-slate-800 dark:text-slate-300">
                    {q.answer_framework?.interview_ready_response && (
                      <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/60 p-3.5 text-emerald-950 dark:border-emerald-900/50 dark:bg-emerald-950/25 dark:text-emerald-100">
                        <strong className="block text-[16px] uppercase tracking-wide text-emerald-700 dark:text-emerald-300">
                          Interview-Ready Answer
                        </strong>
                        <p className="mt-1 whitespace-pre-wrap">
                          {q.answer_framework.interview_ready_response}
                        </p>
                      </div>
                    )}
                    {q.answer_framework?.one_line_answer && (
                      <p className="rounded-xl bg-indigo-50/70 p-3 text-indigo-950 dark:bg-indigo-950/30 dark:text-indigo-200">
                        <strong>Quick Summary:</strong> {q.answer_framework.one_line_answer}
                      </p>
                    )}
                    {q.answer_framework?.definition && (
                      <p>
                        <strong>Definition:</strong> {q.answer_framework.definition}
                      </p>
                    )}
                    {q.answer_framework?.detailed_explanation && (
                      <p className="whitespace-pre-wrap">
                        <strong>Detailed Explanation:</strong>
                        {"\n"}
                        {q.answer_framework.detailed_explanation}
                      </p>
                    )}
                    {q.answer_framework?.technical_points &&
                      q.answer_framework.technical_points.length > 0 && (
                        <div>
                          <strong>Key Technical Points:</strong>
                          <ul className="mt-1 list-disc space-y-1 pl-5">
                            {q.answer_framework.technical_points.map((pt, idx) => (
                              <li key={idx}>{pt}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                    {q.answer_framework?.example && (
                      <p>
                        <strong>Example:</strong> {q.answer_framework.example}
                      </p>
                    )}
                    {q.answer_framework?.key_concepts &&
                      q.answer_framework.key_concepts.length > 0 && (
                        <p>
                          <strong>Key Terminology:</strong>{" "}
                          {q.answer_framework.key_concepts.join(", ")}
                        </p>
                      )}
                    {q.answer_framework?.follow_up_questions &&
                      q.answer_framework.follow_up_questions.length > 0 && (
                        <div>
                          <strong>Likely Follow-up Questions:</strong>
                          <ul className="mt-1 list-disc space-y-1 pl-5">
                            {q.answer_framework.follow_up_questions.map((fq, idx) => (
                              <li key={idx}>{fq}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                    {/* Practice & AI Answer Evaluation */}
                    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-700 dark:bg-slate-800/50">
                      <label className="mb-1.5 block text-[16px] font-semibold text-slate-800 dark:text-slate-200">
                        Practice Your Answer & Get AI Feedback
                      </label>
                      <textarea
                        rows={3}
                        value={practiceDrafts[q.id] ?? q.answer_framework?.last_user_answer ?? ""}
                        onChange={(e) =>
                          setPracticeDrafts((prev) => ({ ...prev, [q.id]: e.target.value }))
                        }
                        placeholder="Type how you would answer this question in a real interview..."
                        className="w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-[16px] leading-relaxed text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                      />
                      <div className="mt-3 flex flex-wrap items-center gap-2.5">
                        <button
                          type="button"
                          disabled={evaluatingId === q.id}
                          onClick={() => handleEvaluatePractice(q)}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-[16px] font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                        >
                          {evaluatingId === q.id && <Loader2 className="h-4 w-4 animate-spin" />}
                          Evaluate My Answer with AI
                        </button>
                        {onAskDoubt && (
                          <button
                            type="button"
                            onClick={() =>
                              onAskDoubt(
                                `I'm studying "${q.question_text}" (${q.topic || q.category}). Can you clarify or walk me through a deeper example?`
                              )
                            }
                            className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-white px-4 py-2 text-[16px] font-medium text-indigo-700 hover:bg-indigo-50 dark:border-indigo-800 dark:bg-slate-900 dark:text-indigo-300"
                          >
                            <MessageSquare className="h-4 w-4" />
                            Ask Follow-up Doubt in Chat
                          </button>
                        )}
                      </div>

                      {q.answer_framework?.last_evaluation && (
                        <div className="mt-3 space-y-2 rounded-xl border border-indigo-200/70 bg-white p-3.5 text-[16px] dark:border-indigo-900/60 dark:bg-slate-900">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold text-indigo-700 dark:text-indigo-300">
                              AI Evaluation Score: {q.answer_framework.last_evaluation.score_pct}/100
                            </span>
                            {q.answer_framework.last_evaluation.weak_areas.length > 0 && (
                              <span className="text-[16px] text-amber-700 dark:text-amber-300">
                                Focus areas: {q.answer_framework.last_evaluation.weak_areas.join(", ")}
                              </span>
                            )}
                          </div>
                          {q.answer_framework.last_evaluation.strengths.length > 0 && (
                            <p>
                              <strong className="text-emerald-700 dark:text-emerald-400">Strengths:</strong>{" "}
                              {q.answer_framework.last_evaluation.strengths.join("; ")}
                            </p>
                          )}
                          {q.answer_framework.last_evaluation.improvements.length > 0 && (
                            <p>
                              <strong className="text-amber-700 dark:text-amber-400">Improvements:</strong>{" "}
                              {q.answer_framework.last_evaluation.improvements.join("; ")}
                            </p>
                          )}
                          {q.answer_framework.last_evaluation.suggested_answer_upgrade && (
                            <p className="rounded-lg bg-slate-50 p-2.5 text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                              <strong>Suggested Upgrade:</strong>{" "}
                              {q.answer_framework.last_evaluation.suggested_answer_upgrade}
                            </p>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
