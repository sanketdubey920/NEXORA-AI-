"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Plus, Trash2, TrendingUp, UserCircle2 } from "lucide-react";
import { api, type CareerProfile, type CareerProgressResponse } from "@/lib/api";

export function CareerProfileView() {
  const [activeTab, setActiveTab] = useState<"profile" | "progress">("profile");
  const [profile, setProfile] = useState<CareerProfile | null>(null);
  const [progress, setProgress] = useState<CareerProgressResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [displayName, setDisplayName] = useState("");
  const [summary, setSummary] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [linkedin, setLinkedin] = useState("");
  const [github, setGithub] = useState("");
  const [careerGoals, setCareerGoals] = useState("");
  const [newCategory, setNewCategory] = useState("skill");
  const [newFactText, setNewFactText] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      const [p, prog] = await Promise.all([
        api.getProfile(),
        api.getCareerProgress().catch(() => null),
      ]);
      setProfile(p);
      if (prog) setProgress(prog);
      setDisplayName(p.display_name || "");
      setSummary(p.summary || "");
      setEmail(p.contact_info?.email || "");
      setPhone(p.contact_info?.phone || "");
      setLinkedin(p.contact_info?.linkedin || "");
      setGithub(p.contact_info?.github || "");
      setCareerGoals(String(p.preferences?.career_goals || ""));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setStatusMsg(null);
    try {
      const updated = await api.updateProfile({
        display_name: displayName.trim(),
        summary: summary.trim(),
        contact_info: { email, phone, linkedin, github },
        preferences: { career_goals: careerGoals },
      });
      setProfile(updated);
      setStatusMsg("Career Profile saved.");
    } finally {
      setSaving(false);
    }
  };

  const handleAddFact = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newFactText.trim()) return;
    const val =
      newCategory === "skill" ? { name: newFactText.trim() } : { text: newFactText.trim() };
    await api.addProfileFact({
      category: newCategory,
      structured_value: val,
      evidence_reference: "User-entered in Career Profile",
      verification_status: "verified",
    });
    setNewFactText("");
    await load();
  };

  const handleResolveConflict = async (
    conflictId: string,
    resolution: "keep_existing" | "use_incoming" | "dismiss"
  ) => {
    await api.resolveConflict(conflictId, resolution);
    await load();
  };

  if (loading) {
    return <div className="p-8 text-sm text-slate-500">Loading Career Profile...</div>;
  }

  const pendingConflicts = profile?.preferences?.pending_conflicts ?? [];
  const categories = [
    "skill",
    "education",
    "experience",
    "project",
    "certification",
    "achievement",
    "link",
  ];

  return (
    <div className="flex-1 overflow-y-auto p-6">
      <div className="animate-fade-in-up mx-auto max-w-4xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <UserCircle2 className="h-6 w-6 text-indigo-600" />
            <div>
              <h2 className="text-[28px] font-semibold text-slate-900 dark:text-slate-100">
                Career Profile &amp; Progress
              </h2>
              <p className="text-sm text-slate-500">
                One shared Career Profile powering all your Master Resumes, tailoring, and roadmap.
              </p>
            </div>
          </div>
          <div className="flex rounded-lg border border-slate-200 p-1 dark:border-slate-700">
            <button
              type="button"
              onClick={() => setActiveTab("profile")}
              className={`rounded-md px-3 py-1 text-[16px] font-medium transition ${
                activeTab === "profile"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-600 dark:text-slate-300"
              }`}
            >
              Profile &amp; Facts
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("progress")}
              className={`inline-flex items-center gap-1 rounded-md px-3 py-1 text-[16px] font-medium transition ${
                activeTab === "progress"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-600 dark:text-slate-300"
              }`}
            >
              <TrendingUp className="h-3.5 w-3.5" />
              Progress &amp; Roadmap
            </button>
          </div>
        </div>

        {activeTab === "progress" && (
          <div className="animate-fade-in-up space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50/40 p-4 text-[16px] dark:border-indigo-900 dark:bg-indigo-950/20">
              <div className="max-w-xl space-y-1">
                <p className="font-semibold text-indigo-900 dark:text-indigo-200">
                  How Verified Skills &amp; Roadmaps Work
                </p>
                <p className="text-slate-600 dark:text-slate-300">
                  <strong>Verified Skills</strong> are skills you have confirmed or backed with
                  evidence in your Career Profile. <strong>Extracted / Unverified</strong> items
                  come from resumes awaiting your review, and <strong>AI Suggestions</strong> are
                  gaps never auto-marked as learned.
                </p>
              </div>
              <button
                type="button"
                onClick={async () => {
                  await api.createLearningPlan();
                  setProgress(await api.getCareerProgress());
                }}
                className="rounded-lg bg-indigo-600 px-3.5 py-2 text-[16px] font-medium text-white hover:bg-indigo-500"
              >
                Generate Learning Roadmap
              </button>
            </div>

            {progress && (
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                  <p className="text-[16px] font-semibold uppercase text-emerald-600">
                    Verified Skills ({progress.metrics.verified_skills.length})
                  </p>
                  <p className="mt-2 text-[16px] text-slate-600 dark:text-slate-300">
                    {progress.metrics.verified_skills.join(", ") || "Confirm extracted skills in Profile & Facts"}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                  <p className="text-[16px] font-semibold uppercase text-indigo-600">
                    Extracted / Unverified ({progress.metrics.self_reported_skills.length})
                  </p>
                  <p className="mt-2 text-[16px] text-slate-600 dark:text-slate-300">
                    {progress.metrics.self_reported_skills.join(", ") || "None pending"}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                  <p className="text-[16px] font-semibold uppercase text-amber-600">
                    Skill Gaps to Learn ({progress.metrics.suggested_skills.length})
                  </p>
                  <p className="mt-2 text-[16px] text-slate-600 dark:text-slate-300">
                    {progress.metrics.suggested_skills.join(", ") || "None detected yet"}
                  </p>
                </div>
              </div>
            )}

            {progress?.learning_plans.map((plan) => (
              <div
                key={plan.plan_id}
                className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-center justify-between">
                  <h3 className="text-[18px] font-semibold">{plan.title}</h3>
                  <span className="text-[16px] font-medium text-indigo-600">
                    {Math.round(plan.progress_pct)}% Complete
                  </span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                  <div
                    className="h-full rounded-full bg-indigo-600 transition-all duration-500"
                    style={{ width: `${Math.min(100, plan.progress_pct)}%` }}
                  />
                </div>
                {plan.items.map((item) => {
                  const m = item.milestones as {
                    phase?: string;
                    timeline?: string;
                    priority?: string;
                    recommended_project?: string;
                    steps?: string[];
                  };
                  return (
                    <label
                      key={item.id}
                      className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-100 p-3 text-[16px] transition hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50"
                    >
                      <input
                        type="checkbox"
                        checked={item.is_completed}
                        onChange={async (e) => {
                          await api.toggleLearningItem(item.id, e.target.checked);
                          setProgress(await api.getCareerProgress());
                        }}
                        className="mt-0.5"
                      />
                      <div className="flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          {m.phase && (
                            <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[16px] font-semibold text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                              {m.phase}
                            </span>
                          )}
                          <span className="font-semibold text-slate-900 dark:text-slate-100">
                            {item.target_skill}
                          </span>
                          {m.timeline && (
                            <span className="text-[16px] text-slate-400">· {m.timeline}</span>
                          )}
                        </div>
                        {m.recommended_project && (
                          <p className="text-slate-600 dark:text-slate-300">
                            <strong>Project:</strong> {m.recommended_project}
                          </p>
                        )}
                        {Array.isArray(m.steps) && m.steps.length > 0 && (
                          <ul className="list-disc pl-4 text-[16px] text-slate-500">
                            {m.steps.map((st, idx) => (
                              <li key={idx}>{st}</li>
                            ))}
                          </ul>
                        )}
                      </div>
                    </label>
                  );
                })}
              </div>
            ))}
          </div>
        )}

        {activeTab === "profile" && (
          <>
            {pendingConflicts.length > 0 && (
              <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-950/30">
                <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-amber-800 dark:text-amber-200">
                  <AlertTriangle className="h-4 w-4" />
                  Resume Conflict Detected ({pendingConflicts.length})
                </div>
                <p className="mb-3 text-[16px] text-amber-700 dark:text-amber-300">
                  Multiple Master Resumes contain differing details. Choose which fact should remain verified:
                </p>
                <div className="space-y-3">
                  {pendingConflicts.map((c) => (
                    <div
                      key={c.id}
                      className="rounded-lg border border-amber-200 bg-white p-3 text-[16px] dark:border-amber-900 dark:bg-slate-900"
                    >
                      <p className="font-medium capitalize text-slate-700 dark:text-slate-200">
                        {c.category} (from {c.source_resume_name})
                      </p>
                      <div className="mt-2 grid gap-2 sm:grid-cols-2">
                        <div className="rounded bg-slate-50 p-2 dark:bg-slate-800">
                          <span className="font-semibold text-slate-500">Existing:</span>{" "}
                          {c.existing_value}
                        </div>
                        <div className="rounded bg-indigo-50 p-2 dark:bg-indigo-950/40">
                          <span className="font-semibold text-indigo-600">Incoming:</span>{" "}
                          {c.incoming_value}
                        </div>
                      </div>
                      <div className="mt-2 flex gap-2">
                        <button
                          type="button"
                          onClick={() => handleResolveConflict(c.id, "keep_existing")}
                          className="rounded border border-slate-200 px-2.5 py-1 font-medium hover:bg-slate-100 dark:border-slate-700"
                        >
                          Keep Existing
                        </button>
                        <button
                          type="button"
                          onClick={() => handleResolveConflict(c.id, "use_incoming")}
                          className="rounded bg-indigo-600 px-2.5 py-1 font-medium text-white hover:bg-indigo-500"
                        >
                          Use Incoming
                        </button>
                        <button
                          type="button"
                          onClick={() => handleResolveConflict(c.id, "dismiss")}
                          className="rounded px-2.5 py-1 text-slate-500 hover:underline"
                        >
                          Dismiss
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <form
              onSubmit={handleSaveProfile}
              className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900"
            >
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                    Full Name
                  </label>
                  <input
                    type="text"
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                    Email
                  </label>
                  <input
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                    Phone
                  </label>
                  <input
                    type="text"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                    LinkedIn URL
                  </label>
                  <input
                    type="text"
                    value={linkedin}
                    onChange={(e) => setLinkedin(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                    GitHub URL
                  </label>
                  <input
                    type="text"
                    value={github}
                    onChange={(e) => setGithub(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                    Career Goals &amp; Target Roles
                  </label>
                  <input
                    type="text"
                    value={careerGoals}
                    onChange={(e) => setCareerGoals(e.target.value)}
                    placeholder="e.g., Senior AI/ML Engineer, Backend Systems"
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  />
                </div>
              </div>
              <div>
                <label className="mb-1 block text-[16px] font-medium text-slate-600 dark:text-slate-400">
                  Professional Summary
                </label>
                <textarea
                  rows={3}
                  value={summary}
                  onChange={(e) => setSummary(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                />
              </div>
              <div className="flex items-center justify-between">
                {statusMsg && (
                  <span className="inline-flex items-center gap-1 text-[16px] text-emerald-600">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    {statusMsg}
                  </span>
                )}
                <button
                  type="submit"
                  disabled={saving}
                  className="ml-auto rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
                >
                  {saving ? "Saving..." : "Save Profile"}
                </button>
              </div>
            </form>

            <form
              onSubmit={handleAddFact}
              className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
            >
              <select
                value={newCategory}
                onChange={(e) => setNewCategory(e.target.value)}
                className="rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              >
                {categories.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat.charAt(0).toUpperCase() + cat.slice(1)}
                  </option>
                ))}
              </select>
              <input
                type="text"
                value={newFactText}
                onChange={(e) => setNewFactText(e.target.value)}
                placeholder="Add a verified skill, project, certification, or experience..."
                className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              />
              <button
                type="submit"
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-slate-700 dark:bg-indigo-600"
              >
                <Plus className="h-4 w-4" />
                Add Fact
              </button>
            </form>

            <div className="grid gap-4 md:grid-cols-2">
              {categories.map((cat) => {
                const items = (profile?.facts ?? []).filter((f) => f.category === cat);
                if (items.length === 0) return null;
                return (
                  <div
                    key={cat}
                    className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
                  >
                    <h3 className="mb-2 text-[16px] font-semibold uppercase tracking-wider text-slate-500">
                      {cat}s ({items.length})
                    </h3>
                    <ul className="space-y-1.5 text-sm">
                      {items.map((item) => (
                        <li
                          key={item.id}
                          className="flex items-start justify-between gap-2 rounded-lg bg-slate-50 px-2.5 py-1.5 dark:bg-slate-800"
                        >
                          <div className="min-w-0">
                            <p className="text-[16px] text-slate-800 dark:text-slate-200">
                              {String(
                                item.structured_value.name ||
                                  item.structured_value.text ||
                                  JSON.stringify(item.structured_value)
                              )}
                            </p>
                            <p className="text-[16px] text-slate-400">
                              {item.verification_status} · {item.source_type}
                            </p>
                          </div>
                          <div className="flex shrink-0 items-center gap-1">
                            {item.verification_status !== "verified" && (
                              <button
                                type="button"
                                onClick={async () => {
                                  await api.updateProfileFact(item.id, {
                                    verification_status: "verified",
                                  });
                                  await load();
                                }}
                                title="Confirm as verified"
                                className="rounded p-1 text-emerald-600 hover:bg-emerald-50"
                              >
                                <CheckCircle2 className="h-3.5 w-3.5" />
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={async () => {
                                await api.deleteProfileFact(item.id);
                                await load();
                              }}
                              title="Delete fact"
                              className="rounded p-1 text-slate-400 hover:text-rose-600"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </li>
                      ))}
                    </ul>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
