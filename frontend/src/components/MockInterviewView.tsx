"use client";

import React, { useEffect, useState } from "react";
import { Loader2, Mic, MicOff, ShieldAlert, Trash2, Volume2 } from "lucide-react";
import {
  api,
  type MockInterviewEvaluation,
  type MockInterviewHistoryItem,
  type ResumeVersion,
} from "@/lib/api";

interface MockInterviewViewProps {
  resumes: ResumeVersion[];
}

export function MockInterviewView({ resumes }: MockInterviewViewProps) {
  const [mode, setMode] = useState<"text" | "voice">("text");
  const [roundType, setRoundType] = useState<
    "hr" | "technical" | "coding" | "project" | "resume" | "jd"
  >("technical");
  const [resumeId, setResumeId] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [roleTitle, setRoleTitle] = useState("");
  const [jdText, setJdText] = useState("");
  const [voiceConsent, setVoiceConsent] = useState(false);

  const [sessionId, setSessionId] = useState<string | null>(null);
  const [currentQuestion, setCurrentQuestion] = useState<string | null>(null);
  const [questionNum, setQuestionNum] = useState(1);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [answer, setAnswer] = useState("");
  const [evaluation, setEvaluation] = useState<MockInterviewEvaluation | null>(null);
  const [summary, setSummary] = useState<{
    questions_answered?: number;
    dimension_averages?: Record<string, number>;
  } | null>(null);
  const [starting, setStarting] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [isListening, setIsListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<MockInterviewHistoryItem[]>([]);

  const loadHistory = async () => {
    try {
      const rows = await api.listMockInterviewHistory();
      setHistory(rows);
    } catch {
      // Ignore if unauthenticated
    }
  };

  useEffect(() => {
    loadHistory();
  }, []);

  useEffect(() => {
    if (!currentQuestion) return;
    const timer = setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [currentQuestion]);

  const speak = (text: string) => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
    }
  };

  const handleStart = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSummary(null);
    setEvaluation(null);
    if (mode === "voice" && !voiceConsent) {
      setError("Explicit microphone & audio consent is required before starting Voice Interview.");
      return;
    }
    setStarting(true);
    try {
      if (mode === "voice") {
        await api.recordVoiceConsent(true);
      }
      const res = await api.startStandaloneMockInterview({
        mode,
        round_type: roundType,
        resume_version_id: resumeId || undefined,
        company_name: companyName.trim() || undefined,
        role_title: roleTitle.trim() || undefined,
        jd_text: jdText.trim() || undefined,
      });
      setSessionId(res.session_id);
      setQuestionNum(1);
      setElapsedSec(0);
      setCurrentQuestion(res.current_question);
      if (mode === "voice") speak(res.current_question);
      await loadHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start mock interview");
    } finally {
      setStarting(false);
    }
  };

  const handleSubmitAnswer = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sessionId || !answer.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.submitMockAnswer(sessionId, answer.trim());
      setEvaluation(res.evaluation);
      setAnswer("");
      if (res.completed) {
        setCurrentQuestion(null);
        setSummary(res.overall_summary ?? {});
        await loadHistory();
      } else {
        setQuestionNum((n) => n + 1);
        setCurrentQuestion(res.next_question);
        if (mode === "voice" && res.next_question) speak(res.next_question);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit answer");
    } finally {
      setSubmitting(false);
    }
  };

  const handleMic = async () => {
    setError(null);
    const SpeechRec =
      (
        window as unknown as {
          SpeechRecognition?: new () => unknown;
          webkitSpeechRecognition?: new () => unknown;
        }
      ).SpeechRecognition ||
      (window as unknown as { webkitSpeechRecognition?: new () => unknown }).webkitSpeechRecognition;

    if (!SpeechRec) {
      setError("Browser Speech-to-Text is unavailable here; please type your answer.");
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
      rec.lang = "en-US";
      rec.interimResults = false;
      rec.onresult = (ev) => {
        const transcript = ev.results[0]?.[0]?.transcript ?? "";
        if (transcript) setAnswer((prev) => (prev ? `${prev} ${transcript}` : transcript));
      };
      rec.onerror = () => setIsListening(false);
      rec.onend = () => setIsListening(false);
      setIsListening(true);
      rec.start();
    } catch {
      setError("Microphone permission denied.");
      setIsListening(false);
    }
  };

  return (
    <div className="flex-1 overflow-y-auto p-6">
      <div className="animate-fade-in-up mx-auto max-w-4xl space-y-6">
        <div className="flex items-center gap-3">
          <Mic className="h-6 w-6 text-indigo-600" />
          <div>
            <h2 className="text-[28px] font-semibold text-slate-900 dark:text-slate-100">
              AI Mock Interviews
            </h2>
            <p className="text-sm text-slate-500">
              Realistic adaptive interviews (HR, Technical, Coding, Project, Resume, or JD) in Text
              or Voice mode.
            </p>
          </div>
        </div>

        {!currentQuestion && (
          <form
            onSubmit={handleStart}
            className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900"
          >
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                  Mode
                </label>
                <div className="flex rounded-lg border border-slate-200 p-1 dark:border-slate-700">
                  {(["text", "voice"] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setMode(m)}
                      className={`flex-1 rounded-md py-1.5 text-[16px] font-medium capitalize ${
                        mode === m
                          ? "bg-indigo-600 text-white"
                          : "text-slate-600 dark:text-slate-300"
                      }`}
                    >
                      {m}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                  Interview Round
                </label>
                <select
                  value={roundType}
                  onChange={(e) => setRoundType(e.target.value as typeof roundType)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                >
                  <option value="technical">Technical Round</option>
                  <option value="hr">HR / Behavioral Round</option>
                  <option value="coding">Coding / System Design</option>
                  <option value="project">Project Deep-Dive</option>
                  <option value="resume">Resume-Based</option>
                  <option value="jd">JD-Based</option>
                </select>
              </div>

              <div>
                <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                  Resume Context
                </label>
                <select
                  value={resumeId}
                  onChange={(e) => setResumeId(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                >
                  <option value="">Latest Master Resume</option>
                  {resumes.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.display_name || "Resume"}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {roundType === "jd" && (
              <>
                <div className="grid gap-3 sm:grid-cols-2">
                  <input
                    type="text"
                    placeholder="Company (optional, e.g., Microsoft)"
                    value={companyName}
                    onChange={(e) => setCompanyName(e.target.value)}
                    className="rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  />
                  <input
                    type="text"
                    placeholder="Role (optional, e.g., AI Engineer)"
                    value={roleTitle}
                    onChange={(e) => setRoleTitle(e.target.value)}
                    className="rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  />
                </div>
                <textarea
                  rows={3}
                  required
                  placeholder="Paste the target Job Description for your JD-based mock interview..."
                  value={jdText}
                  onChange={(e) => setJdText(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                />
              </>
            )}

            {mode === "voice" && (
              <label className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[16px] text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
                <input
                  type="checkbox"
                  checked={voiceConsent}
                  onChange={(e) => setVoiceConsent(e.target.checked)}
                  className="mt-0.5"
                />
                <span>
                  I consent to browser microphone transcription for this mock interview. Only text
                  transcripts and rubric scores are stored (you can delete any session anytime).
                  Voice analysis does not claim to measure emotions or hiring outcomes.
                </span>
              </label>
            )}

            {error && (
              <p className="rounded-lg bg-rose-50 px-3 py-2 text-[16px] text-rose-700 dark:bg-rose-950/60 dark:text-rose-300">
                {error}
              </p>
            )}

            <button
              type="submit"
              disabled={starting}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
            >
              {starting && <Loader2 className="h-4 w-4 animate-spin" />}
              {starting ? "Starting Interview..." : "Start Mock Interview"}
            </button>
          </form>
        )}

        {currentQuestion && (
          <div className="animate-fade-in-up space-y-4 rounded-xl border border-indigo-200 bg-white p-5 dark:border-indigo-900 dark:bg-slate-900">
            <div className="flex items-center justify-between text-[16px] text-slate-500">
              <span>Question {questionNum} of 5</span>
              <span className="font-mono">
                {String(Math.floor(elapsedSec / 60)).padStart(2, "0")}:
                {String(elapsedSec % 60).padStart(2, "0")}
              </span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
              <div
                className="h-full rounded-full bg-indigo-600 transition-all duration-300"
                style={{ width: `${Math.min(100, (questionNum / 5) * 100)}%` }}
              />
            </div>
            <div className="flex items-start justify-between gap-3">
              <div>
                <span className="inline-block rounded-full bg-indigo-50 px-2.5 py-0.5 text-[16px] font-medium uppercase text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                  {roundType} · {mode}
                </span>
                <p className="mt-2 text-base font-medium text-slate-900 dark:text-slate-100">
                  {currentQuestion}
                </p>
              </div>
              <button
                type="button"
                onClick={() => speak(currentQuestion)}
                className="rounded-lg border border-slate-200 p-2 text-slate-500 hover:bg-slate-100 dark:border-slate-700"
                title="Read question aloud"
              >
                <Volume2 className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleSubmitAnswer} className="space-y-3">
              <textarea
                rows={4}
                value={answer}
                onChange={(e) => setAnswer(e.target.value)}
                placeholder="Type or speak your answer..."
                className="w-full rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              />
              <div className="flex items-center gap-2">
                {mode === "voice" && (
                  <button
                    type="button"
                    onClick={handleMic}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-[16px] font-medium ${
                      isListening
                        ? "border-rose-300 bg-rose-50 text-rose-700"
                        : "border-slate-200 text-slate-700 dark:border-slate-700 dark:text-slate-300"
                    }`}
                  >
                    {isListening ? (
                      <MicOff className="h-3.5 w-3.5" />
                    ) : (
                      <Mic className="h-3.5 w-3.5" />
                    )}
                    {isListening ? "Listening..." : "Speak Answer"}
                  </button>
                )}
                <button
                  type="submit"
                  disabled={!answer.trim() || submitting}
                  className="ml-auto inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
                >
                  {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                  {submitting ? "Evaluating..." : "Submit Answer"}
                </button>
              </div>
            </form>
          </div>
        )}

        {evaluation && (
          <div className="rounded-xl border border-slate-200 bg-white p-4 text-[16px] dark:border-slate-800 dark:bg-slate-900">
            <h3 className="mb-2 text-[18px] font-semibold text-slate-900 dark:text-slate-100">
              Latest Answer Evaluation
            </h3>
            <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
              {[
                ["Technical", evaluation.technical_correctness],
                ["Relevance", evaluation.relevance],
                ["Clarity", evaluation.structure_clarity],
                ["Evidence", evaluation.evidence_examples],
                ["Conciseness", evaluation.conciseness],
              ].map(([lbl, val]) => (
                <div
                  key={String(lbl)}
                  className="rounded-lg bg-slate-50 p-2 text-center dark:bg-slate-800"
                >
                  <span className="block text-[16px] text-slate-500">{lbl}</span>
                  <span className="text-sm font-bold text-indigo-600">{val}/5</span>
                </div>
              ))}
            </div>
            <p className="text-emerald-700 dark:text-emerald-400">
              <strong>Strengths:</strong> {evaluation.strengths.join("; ")}
            </p>
            <p className="mt-1 text-amber-700 dark:text-amber-400">
              <strong>Improvements:</strong> {evaluation.improvements.join("; ")}
            </p>
          </div>
        )}

        {summary && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-5 dark:border-emerald-900 dark:bg-emerald-950/20">
            <h3 className="text-[19px] font-semibold text-emerald-900 dark:text-emerald-200">
              Mock Interview Completed ({summary.questions_answered ?? 0} questions)
            </h3>
            <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
              {Object.entries(summary.dimension_averages ?? {}).map(([dim, avg]) => (
                <div
                  key={dim}
                  className="rounded-lg bg-white p-2.5 text-center shadow-xs dark:bg-slate-900"
                >
                  <span className="block text-[16px] capitalize text-slate-500">
                    {dim.replace(/_/g, " ")}
                  </span>
                  <span className="text-base font-bold text-emerald-600">{avg}/5</span>
                </div>
              ))}
            </div>
            <p className="mt-3 flex items-center gap-1.5 text-[16px] text-slate-500">
              <ShieldAlert className="h-3.5 w-3.5" />
              Practice evaluation only — not a prediction of actual hiring outcomes.
            </p>
          </div>
        )}

        <div className="space-y-2">
          <h3 className="text-[18px] font-semibold text-slate-700 dark:text-slate-300">
            Interview History ({history.length})
          </h3>
          {history.length === 0 ? (
            <p className="text-[16px] text-slate-400">No mock interview sessions recorded yet.</p>
          ) : (
            <div className="space-y-2">
              {history.map((s) => (
                <div
                  key={s.id}
                  className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3 text-[16px] dark:border-slate-800 dark:bg-slate-900"
                >
                  <div>
                    <p className="font-medium capitalize text-slate-800 dark:text-slate-200">
                      {s.category} Round ({s.mode}) · {s.status}
                    </p>
                    <p className="text-[16px] text-slate-400">
                      {new Date(s.created_at).toLocaleString()}
                      {s.overall_summary?.questions_answered
                        ? ` · ${s.overall_summary.questions_answered} answers`
                        : ""}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={async () => {
                      await api.deleteMockInterview(s.id);
                      await loadHistory();
                    }}
                    className="rounded p-1.5 text-slate-400 hover:text-rose-600"
                    title="Delete session"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
