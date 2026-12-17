"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileCheck2,
  Loader2,
  MessageSquare,
  Upload,
} from "lucide-react";
import { api, type ATSCheckResponse, type ResumeVersion } from "@/lib/api";

interface AtsCheckerViewProps {
  resumes: ResumeVersion[];
  onDiscussInChat: (prompt: string) => void;
}

export function AtsCheckerView({ resumes, onDiscussInChat }: AtsCheckerViewProps) {
  const [selectedResumeId, setSelectedResumeId] = useState<string>("");
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);
  const [jdText, setJdText] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<ATSCheckResponse | null>(null);

  const handleRunCheck = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!uploadedFile && !selectedResumeId) {
      setError("Upload a resume file or select one from your Resume Library.");
      return;
    }
    setLoading(true);
    try {
      const res = await api.atsCheck({
        file: uploadedFile ?? undefined,
        resume_version_id: uploadedFile ? undefined : selectedResumeId,
        jd_text: jdText.trim() || undefined,
      });
      setReport(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "ATS check failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex-1 overflow-y-auto p-6">
      <div className="animate-fade-in-up mx-auto max-w-4xl space-y-6">
        <div className="flex items-center gap-3">
          <FileCheck2 className="h-6 w-6 text-indigo-600" />
          <div>
            <h2 className="text-[28px] font-semibold text-slate-900 dark:text-slate-100">
              ATS Resume Checker
            </h2>
            <p className="text-sm text-slate-500">
              Analyze any resume (PDF, DOCX, TXT) for structure, readability, formatting, and
              optional Job Description keyword alignment.
            </p>
          </div>
        </div>

        <form
          onSubmit={handleRunCheck}
          className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900"
        >
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                Upload Any Resume (PDF, DOCX, TXT)
              </label>
              <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-slate-300 bg-slate-50 px-3 py-3 text-[16px] text-slate-700 hover:border-indigo-400 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
                <Upload className="h-4 w-4 text-indigo-600" />
                <span className="truncate">
                  {uploadedFile ? uploadedFile.name : "Choose file from computer..."}
                </span>
                <input
                  type="file"
                  accept=".pdf,.docx,.txt"
                  onChange={(e) => {
                    const f = e.target.files?.[0] ?? null;
                    setUploadedFile(f);
                    if (f) setSelectedResumeId("");
                  }}
                  className="hidden"
                />
              </label>
            </div>

            <div>
              <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                Or Select Saved Resume
              </label>
              <select
                value={selectedResumeId}
                onChange={(e) => {
                  setSelectedResumeId(e.target.value);
                  if (e.target.value) setUploadedFile(null);
                }}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              >
                <option value="">-- Select from Resume Library --</option>
                {resumes.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.display_name || "Resume"}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
              Optional Job Description (leave blank for general ATS quality analysis)
            </label>
            <textarea
              rows={3}
              value={jdText}
              onChange={(e) => setJdText(e.target.value)}
              placeholder="Paste target job description here for JD-specific keyword analysis..."
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
            />
          </div>

          {error && (
            <p className="rounded-lg bg-rose-50 px-3 py-2 text-[16px] text-rose-700 dark:bg-rose-950/60 dark:text-rose-300">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
          >
            {loading && <Loader2 className="h-4 w-4 animate-spin" />}
            {loading ? "Analyzing Resume..." : "Run ATS Compatibility Check"}
          </button>
        </form>

        {report && (
          <div className="animate-fade-in-up space-y-5 rounded-xl border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-5 dark:border-slate-800">
              <div className="flex items-center gap-4">
                <div className="relative flex h-20 w-20 items-center justify-center">
                  <svg className="h-20 w-20 -rotate-90" viewBox="0 0 80 80">
                    <circle
                      cx="40"
                      cy="40"
                      r="34"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="7"
                      className="text-slate-200 dark:text-slate-800"
                    />
                    <circle
                      cx="40"
                      cy="40"
                      r="34"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="7"
                      strokeLinecap="round"
                      strokeDasharray={2 * Math.PI * 34}
                      strokeDashoffset={
                        2 * Math.PI * 34 * (1 - Math.min(100, report.estimated_ats_score) / 100)
                      }
                      className="text-indigo-600 transition-all duration-700"
                    />
                  </svg>
                  <span className="absolute text-lg font-bold text-slate-900 dark:text-slate-100">
                    {report.estimated_ats_score}%
                  </span>
                </div>
                <div>
                  <h3 className="text-[19px] font-semibold text-slate-900 dark:text-slate-100">
                    ATS Report: {report.source_name}
                  </h3>
                  <p className="text-[16px] text-slate-500">
                    {report.word_count} words ·{" "}
                    {report.has_jd ? "JD-specific evaluation" : "General resume quality evaluation"}
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    const md = [
                      `# NEXORA AI — ATS Report: ${report.source_name}`,
                      `Estimated Score: ${report.estimated_ats_score}%`,
                      `Word Count: ${report.word_count}`,
                      `\n## Category Breakdown`,
                      ...Object.entries(report.category_scores).map(
                        ([k, v]) => `- ${k.replace(/_/g, " ")}: ${v}%`
                      ),
                      `\n## Matched Keywords\n${report.matched_keywords.join(", ") || "None"}`,
                      `\n## Missing Keywords\n${report.missing_keywords.join(", ") || "None"}`,
                      `\n## Checks`,
                      ...report.checks.map(
                        (c) => `- [${c.status.toUpperCase()}] ${c.check_name}: ${c.detail} ${c.recommendation ? `(${c.recommendation})` : ""}`
                      ),
                      `\n_${report.disclaimer}_`,
                    ].join("\n");
                    const blob = new Blob([md], { type: "text/markdown" });
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement("a");
                    a.href = url;
                    a.download = `ATS_Report_${report.source_name.replace(/\W+/g, "_")}.md`;
                    a.click();
                    URL.revokeObjectURL(url);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[16px] font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                >
                  <Download className="h-3.5 w-3.5" />
                  Download Report
                </button>
                <button
                  type="button"
                  onClick={() =>
                    onDiscussInChat(
                      `I ran an ATS check on "${report.source_name}" (estimated score: ${report.estimated_ats_score}%). Missing keywords: ${
                        report.missing_keywords.join(", ") || "none"
                      }. Help me improve it truthfully.`
                    )
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-[16px] font-medium text-white hover:bg-indigo-500"
                >
                  <MessageSquare className="h-3.5 w-3.5" />
                  Discuss with NEXORA AI
                </button>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
              {[
                ["Structure & Formatting", report.category_scores.structure_and_formatting],
                ["Readability", report.category_scores.readability],
                ["Keyword Alignment", report.category_scores.keyword_alignment],
                ["Experience Relevance", report.category_scores.experience_relevance ?? 80],
                ["Education Relevance", report.category_scores.education_relevance ?? 80],
              ].map(([label, val]) => (
                <div key={String(label)} className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800">
                  <div className="flex items-center justify-between text-[16px]">
                    <span className="text-slate-500">{label}</span>
                    <span className="font-semibold text-slate-900 dark:text-slate-100">{val}%</span>
                  </div>
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
                    <div
                      className="h-full rounded-full bg-indigo-600 transition-all duration-500"
                      style={{ width: `${Number(val)}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>

            {report.has_jd && (
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3 text-[16px] dark:border-emerald-900 dark:bg-emerald-950/20">
                  <p className="mb-1 font-semibold text-emerald-700 dark:text-emerald-300">
                    Matched Keywords ({report.matched_keywords.length})
                  </p>
                  <p className="text-slate-700 dark:text-slate-300">
                    {report.matched_keywords.join(", ") || "None"}
                  </p>
                </div>
                <div className="rounded-lg border border-amber-200 bg-amber-50/50 p-3 text-[16px] dark:border-amber-900 dark:bg-amber-950/20">
                  <p className="mb-1 font-semibold text-amber-700 dark:text-amber-300">
                    Missing Keywords ({report.missing_keywords.length})
                  </p>
                  <p className="text-slate-700 dark:text-slate-300">
                    {report.missing_keywords.join(", ") || "None"}
                  </p>
                </div>
              </div>
            )}

            <div className="space-y-2">
              {report.checks.map((c, idx) => (
                <div
                  key={idx}
                  className="flex items-start gap-2.5 rounded-lg border border-slate-100 p-2.5 text-[16px] dark:border-slate-800"
                >
                  {c.status === "pass" ? (
                    <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                  ) : (
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  )}
                  <div>
                    <p className="font-medium text-slate-800 dark:text-slate-200">
                      {c.check_name}:{" "}
                      <span className="font-normal text-slate-600 dark:text-slate-400">
                        {c.detail}
                      </span>
                    </p>
                    {c.recommendation && (
                      <p className="mt-0.5 text-slate-500">Tip: {c.recommendation}</p>
                    )}
                  </div>
                </div>
              ))}
            </div>

            <p className="rounded-lg bg-slate-50 px-3 py-2 text-[16px] text-slate-500 dark:bg-slate-800">
              {report.disclaimer}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
