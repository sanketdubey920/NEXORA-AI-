"use client";

import React, { useState } from "react";
import { CheckCircle2, FileText, Loader2, Upload } from "lucide-react";
import { api, type CareerProfile, type ResumeVersion } from "@/lib/api";
import { NexoraLogo } from "./NexoraLogo";

interface OnboardingModalProps {
  open: boolean;
  onComplete: (resume: ResumeVersion, profile: CareerProfile) => void;
}

export function OnboardingModal({ open, onComplete }: OnboardingModalProps) {
  const [step, setStep] = useState<1 | 2>(1);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resumeLabel, setResumeLabel] = useState("Master Resume");
  const [uploadedResume, setUploadedResume] = useState<ResumeVersion | null>(null);
  const [profile, setProfile] = useState<CareerProfile | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [summary, setSummary] = useState("");
  const [emailContact, setEmailContact] = useState("");

  if (!open) return null;

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    setUploading(true);
    try {
      const rv = await api.uploadResume(file, resumeLabel.trim() || "Master Resume");
      const prof = await api.getProfile();
      setUploadedResume(rv);
      setProfile(prof);
      setDisplayName(prof.display_name || "");
      setSummary(prof.summary || "");
      setEmailContact(prof.contact_info?.email || "");
      setStep(2);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload resume");
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  };

  const handleConfirm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!uploadedResume) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateProfile({
        display_name: displayName.trim() || undefined,
        summary: summary.trim(),
        contact_info: { ...(profile?.contact_info ?? {}), email: emailContact.trim() },
      });
      onComplete(uploadedResume, updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="animate-fade-in fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs">
      <div className="animate-fade-in-up w-full max-w-xl card-interactive rounded-2xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-5 flex items-center gap-3">
          <NexoraLogo size="md" />
          <div>
            <h2 className="text-[22px] font-semibold text-slate-900 dark:text-slate-100">
              Welcome to NEXORA AI
            </h2>
            <p className="text-[16px] text-slate-500">
              {step === 1
                ? "Step 1 of 2: Upload your first Master Resume to build your Career Profile"
                : "Step 2 of 2: Review and confirm your extracted Career Profile"}
            </p>
          </div>
        </div>

        {error && (
          <p className="mb-4 rounded-lg bg-rose-50 px-3 py-2 text-[16px] text-rose-700 dark:bg-rose-950/60 dark:text-rose-300">
            {error}
          </p>
        )}

        {step === 1 ? (
          <div className="space-y-4">
            <div>
              <label className="mb-1 block text-[16px] font-medium text-slate-700 dark:text-slate-300">
                Master Resume Name
              </label>
              <input
                type="text"
                value={resumeLabel}
                onChange={(e) => setResumeLabel(e.target.value)}
                placeholder="e.g., Software Engineer Resume"
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              />
            </div>

            <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 px-6 py-10 text-center transition hover:border-indigo-400 hover:bg-indigo-50/40 dark:border-slate-700 dark:bg-slate-800/50">
              {uploading ? (
                <Loader2 className="mb-2 h-8 w-8 animate-spin text-indigo-600" />
              ) : (
                <Upload className="mb-2 h-8 w-8 text-indigo-600" />
              )}
              <span className="text-sm font-medium text-slate-800 dark:text-slate-200">
                {uploading ? "Extracting your career profile..." : "Click to upload PDF, DOCX, or TXT"}
              </span>
              <span className="mt-1 text-[16px] text-slate-500">
                You can maintain up to 4 Master Resumes linked to one Career Profile.
              </span>
              <input
                type="file"
                accept=".pdf,.docx,.txt"
                disabled={uploading}
                onChange={handleUpload}
                className="hidden"
              />
            </label>
          </div>
        ) : (
          <form onSubmit={handleConfirm} className="space-y-4">
            <div className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-[16px] text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>
                Uploaded <strong>{uploadedResume?.display_name}</strong> and extracted{" "}
                {profile?.facts.length ?? 0} career facts.
              </span>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-[16px] font-medium text-slate-700 dark:text-slate-300">
                  Display Name
                </label>
                <input
                  type="text"
                  required
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[16px] font-medium text-slate-700 dark:text-slate-300">
                  Contact Email
                </label>
                <input
                  type="email"
                  value={emailContact}
                  onChange={(e) => setEmailContact(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-[16px] font-medium text-slate-700 dark:text-slate-300">
                Professional Summary
              </label>
              <textarea
                rows={3}
                value={summary}
                onChange={(e) => setSummary(e.target.value)}
                placeholder="Brief summary of your background and career goals..."
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              />
            </div>

            {profile && profile.facts.length > 0 && (
              <div>
                <p className="mb-1.5 text-[16px] font-medium text-slate-700 dark:text-slate-300">
                  Extracted Skills &amp; Highlights
                </p>
                <div className="flex max-h-28 flex-wrap gap-1.5 overflow-y-auto rounded-lg border border-slate-200 p-2.5 dark:border-slate-700">
                  {profile.facts.slice(0, 20).map((f) => (
                    <span
                      key={f.id}
                      className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-0.5 text-[16px] text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                    >
                      <FileText className="h-3 w-3 text-indigo-500" />
                      {String(f.structured_value.name || f.structured_value.text || f.category).slice(0, 40)}
                    </span>
                  ))}
                </div>
              </div>
            )}

            <button
              type="submit"
              disabled={saving}
              className="w-full rounded-lg bg-indigo-600 py-2.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
            >
              {saving ? "Saving Career Profile..." : "Confirm & Open NEXORA AI Chat"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
