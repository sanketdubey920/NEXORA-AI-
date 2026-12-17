const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1";

export interface User {
  id: string;
  email: string;
  full_name: string;
  account_status: string;
}

export interface Conversation {
  id: string;
  title: string;
  application_id: string | null;
  is_archived: boolean;
  active_inspector_payload?: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface ProfileFact {
  id: string;
  profile_id: string;
  category: string;
  structured_value: Record<string, unknown>;
  source_type: string;
  source_resume_version_id: string | null;
  evidence_reference: string | null;
  verification_status: string;
  created_at: string;
}

export interface CareerProfile {
  id: string;
  profile_name: string;
  display_name: string;
  contact_info: Record<string, string>;
  summary: string;
  preferences: {
    pending_conflicts?: {
      id: string;
      category: string;
      existing_fact_id: string;
      existing_value: string;
      incoming_value: string;
      source_resume_id: string;
      source_resume_name: string;
      status: string;
    }[];
    archived_resumes?: string[];
    [key: string]: unknown;
  };
  default_resume_version_id: string | null;
  facts: ProfileFact[];
}

export interface ATSCheckResponse {
  source_name: string;
  has_jd: boolean;
  estimated_ats_score: number;
  category_scores: {
    structure_and_formatting: number;
    readability: number;
    keyword_alignment: number;
    experience_relevance?: number;
    education_relevance?: number;
  };
  word_count: number;
  keyword_coverage_pct: number;
  matched_keywords: string[];
  missing_keywords: string[];
  checks: { check_name: string; status: string; detail: string; recommendation: string }[];
  disclaimer: string;
}

export interface InterviewQuestionItem {
  id: string;
  application_id: string | null;
  topic: string;
  category: string;
  difficulty: string;
  priority: number;
  question_text: string;
  answer_framework: {
    definition?: string;
    one_line_answer?: string;
    interview_ready_response?: string;
    detailed_explanation?: string;
    technical_points?: string[];
    example?: string;
    follow_up_questions?: string[];
    key_concepts?: string[];
    answer_framework?: string;
    last_user_answer?: string;
    last_evaluation?: {
      score_pct: number;
      strengths: string[];
      improvements: string[];
      weak_areas: string[];
      suggested_answer_upgrade: string;
    };
  };
  is_practiced: boolean;
  is_saved: boolean;
  user_notes: string;
}

export interface InterviewPrepSessionItem {
  id: string;
  resume_version_id: string | null;
  resume_reference: string;
  source_type: string;
  study_focus: string[];
  question_count: number;
  has_pdf: boolean;
  created_at: string;
}

export interface PaginatedResumesResponse {
  items: (ResumeVersion & { is_archived?: boolean })[];
  total: number;
  limit: number;
  offset: number;
  master_count: number;
  tailored_count: number;
}

export interface MockInterviewHistoryItem {
  id: string;
  application_id: string | null;
  mode: string;
  category: string;
  status: string;
  overall_summary: {
    questions_answered?: number;
    dimension_averages?: Record<string, number>;
  };
  created_at: string;
  completed_at: string | null;
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "system_event";
  content_markdown: string;
  attachment_file_ids: string[];
  panel_payload: Record<string, unknown> | null;
  approval_gate: Record<string, unknown> | null;
  created_at: string;
}

export interface ResumeVersion {
  id: string;
  document_id: string;
  version_number: number;
  version_type: string;
  company_name: string | null;
  role_title: string | null;
  display_name?: string;
  extracted_content: {
    raw_text?: string;
    file_type?: string;
    page_count?: number;
    warnings?: string[];
  };
  content_hash: string;
  created_at: string;
}

export interface JobApplication {
  id: string;
  company_name: string;
  role_title: string;
  location: string | null;
  status: string;
  selected_resume_version_id: string | null;
  approved_resume_version_id: string | null;
  notes: string;
}

export interface CompanyResearchReport {
  company_overview: string;
  products_and_services: string[];
  technology_and_engineering: string[];
  ai_ml_focus: string[];
  culture_and_public_info: string;
  role_specific_insights: string[];
  interview_prep_insights: string[];
  relevant_skills_from_jd: string[];
  verified_sources: {
    title: string;
    url: string;
    published_date: string | null;
    retrieved_at: string;
  }[];
  ai_analysis_notes: string;
  unavailable_information: string[];
}

export interface CareerProgressResponse {
  metrics: {
    verified_skills: string[];
    self_reported_skills: string[];
    suggested_skills: string[];
    skills_requiring_improvement: string[];
    recurring_jd_skills: { skill: string; count: number }[];
    resume_version_count: number;
    application_count: number;
    interview_practice_count: number;
    interview_avg_score: number | null;
  };
  learning_plans: {
    plan_id: string;
    title: string;
    status: string;
    progress_pct: number;
    items: {
      id: string;
      target_skill: string;
      is_completed: boolean;
      milestones: {
        priority?: string;
        recommended_project?: string;
        steps?: string[];
      };
    }[];
  }[];
}

export interface MockInterviewEvaluation {
  technical_correctness: number;
  relevance: number;
  structure_clarity: number;
  evidence_examples: number;
  conciseness: number;
  strengths: string[];
  improvements: string[];
}

export interface ApplicationAnalysisResult {
  thread_id: string;
  status: string;
  jd_analysis: Record<string, unknown>;
  fit_analysis: Record<string, unknown>;
  tailored_draft: Record<string, unknown>;
  grounding_result: { is_valid: boolean; ungrounded_claims: string[] };
  ats_report: {
    before_keyword_coverage_pct?: number;
    keyword_coverage_pct: number;
    matched_keywords: string[];
    missing_keywords: string[];
    disclaimer: string;
  };
}

function getCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(^| )${name}=([^;]+)`));
  return match ? decodeURIComponent(match[2]) : null;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const csrf = getCookie("csrf_token");
  const res = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(csrf ? { "X-CSRF-Token": csrf } : {}),
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(typeof err.detail === "string" ? err.detail : "Request failed");
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  me: () => apiFetch<User>("/auth/me"),
  login: (email: string, password: string) =>
    apiFetch<{ user: User; csrf_token: string }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  register: (email: string, password: string, full_name: string) =>
    apiFetch<{ user: User; csrf_token: string }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password, full_name }),
    }),
  logout: () => apiFetch<void>("/auth/logout", { method: "POST" }),
  deleteAccount: () => apiFetch<void>("/auth/account", { method: "DELETE" }),
  getProfile: () => apiFetch<CareerProfile>("/profile"),
  updateProfile: (payload: {
    display_name?: string;
    contact_info?: Record<string, string>;
    summary?: string;
    preferences?: Record<string, unknown>;
    default_resume_version_id?: string | null;
  }) =>
    apiFetch<CareerProfile>("/profile", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  addProfileFact: (payload: {
    category: string;
    structured_value: Record<string, unknown>;
    evidence_reference?: string;
    verification_status?: string;
  }) =>
    apiFetch<ProfileFact>("/profile/facts", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateProfileFact: (
    factId: string,
    payload: {
      structured_value?: Record<string, unknown>;
      verification_status?: string;
    }
  ) =>
    apiFetch<ProfileFact>(`/profile/facts/${factId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteProfileFact: (factId: string) =>
    apiFetch<void>(`/profile/facts/${factId}`, { method: "DELETE" }),
  resolveConflict: (conflictId: string, resolution: "keep_existing" | "use_incoming" | "dismiss") =>
    apiFetch<{ resolved: boolean; remaining_conflicts: number }>("/profile/conflicts/resolve", {
      method: "POST",
      body: JSON.stringify({ conflict_id: conflictId, resolution }),
    }),
  listConversations: (q?: string) =>
    apiFetch<Conversation[]>(q ? `/conversations?q=${encodeURIComponent(q)}` : "/conversations"),
  createConversation: (title = "New Chat") =>
    apiFetch<Conversation>("/conversations", {
      method: "POST",
      body: JSON.stringify({ title }),
    }),
  renameConversation: (conversationId: string, title: string) =>
    apiFetch<Conversation>(`/conversations/${conversationId}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  deleteConversation: (conversationId: string) =>
    apiFetch<void>(`/conversations/${conversationId}`, { method: "DELETE" }),
  getMessages: (conversationId: string) =>
    apiFetch<ChatMessage[]>(`/conversations/${conversationId}/messages`),
  listResumes: () => apiFetch<ResumeVersion[]>("/resumes"),
  listResumesPaginated: (params?: {
    q?: string;
    version_type?: "all" | "master" | "tailored";
    archived?: "false" | "true" | "all";
    sort?: "newest" | "oldest" | "company";
    limit?: number;
    offset?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.q) qs.set("q", params.q);
    if (params?.version_type) qs.set("version_type", params.version_type);
    if (params?.archived) qs.set("archived", params.archived);
    if (params?.sort) qs.set("sort", params.sort);
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    if (params?.offset !== undefined) qs.set("offset", String(params.offset));
    return apiFetch<PaginatedResumesResponse>(`/resumes/paginated?${qs.toString()}`);
  },
  toggleArchiveResume: (versionId: string, archived: boolean) =>
    apiFetch<{ id: string; is_archived: boolean }>(
      `/resumes/${versionId}/archive?archived=${String(archived)}`,
      { method: "POST" }
    ),
  renameResume: (versionId: string, displayName: string) =>
    apiFetch<ResumeVersion>(`/resumes/${versionId}`, {
      method: "PATCH",
      body: JSON.stringify({ display_name: displayName }),
    }),
  deleteResume: async (
    versionId: string,
    cascadeTailored?: boolean
  ): Promise<{ deleted_count: number; archived_count: number; conflict?: number }> => {
    const csrf = getCookie("csrf_token");
    const qs =
      cascadeTailored === undefined ? "" : `?cascade_tailored=${String(cascadeTailored)}`;
    const res = await fetch(`${API_BASE}/resumes/${versionId}${qs}`, {
      method: "DELETE",
      credentials: "include",
      headers: csrf ? { "X-CSRF-Token": csrf } : undefined,
    });
    if (res.status === 409) {
      const data = await res.json();
      return {
        deleted_count: 0,
        archived_count: 0,
        conflict: data.detail?.associated_tailored_count ?? 1,
      };
    }
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(typeof err.detail === "string" ? err.detail : "Failed to delete resume");
    }
    return res.json();
  },
  atsCheck: async (params: {
    file?: File;
    resume_version_id?: string;
    jd_text?: string;
  }): Promise<ATSCheckResponse> => {
    const formData = new FormData();
    if (params.file) formData.append("file", params.file);
    if (params.resume_version_id) formData.append("resume_version_id", params.resume_version_id);
    if (params.jd_text) formData.append("jd_text", params.jd_text);
    const csrf = getCookie("csrf_token");
    const res = await fetch(`${API_BASE}/resumes/ats-check`, {
      method: "POST",
      credentials: "include",
      headers: csrf ? { "X-CSRF-Token": csrf } : undefined,
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "ATS check failed");
    }
    return res.json();
  },
  exportResumeUrl: (versionId: string, format: "pdf" | "docx", inline = false) =>
    `${API_BASE}/resumes/${versionId}/export?format=${format}${inline ? "&inline=true" : ""}`,
  listApplications: () => apiFetch<JobApplication[]>("/applications"),
  createApplication: (payload: {
    company_name: string;
    role_title: string;
    jd_text: string;
    selected_resume_version_id?: string;
  }) =>
    apiFetch<JobApplication>("/applications", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateApplication: (applicationId: string, payload: { status?: string; notes?: string }) =>
    apiFetch<JobApplication>(`/applications/${applicationId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteApplication: (applicationId: string) =>
    apiFetch<void>(`/applications/${applicationId}`, { method: "DELETE" }),
  getApplicationDetails: (applicationId: string) =>
    apiFetch<{
      application: JobApplication;
      jd_analysis: Record<string, unknown>;
      analyses: { id: string; type: string; result: Record<string, unknown> }[];
      artifacts: { id: string; type: string; approval_status: string; content: Record<string, unknown> }[];
    }>(`/applications/${applicationId}/details`),
  analyzeApplication: (applicationId: string) =>
    apiFetch<ApplicationAnalysisResult>(`/applications/${applicationId}/analyze`, {
      method: "POST",
    }),
  researchCompany: (applicationId: string, companyUrl?: string) =>
    apiFetch<CompanyResearchReport>(`/applications/${applicationId}/research`, {
      method: "POST",
      body: JSON.stringify(companyUrl ? { company_url: companyUrl } : {}),
    }),
  getCareerProgress: () => apiFetch<CareerProgressResponse>("/career/progress"),
  createLearningPlan: () =>
    apiFetch<{ plan_id: string }>("/career/learning-plans", { method: "POST" }),
  toggleLearningItem: (itemId: string, is_completed: boolean) =>
    apiFetch<{ id: string; is_completed: boolean; plan_progress_pct: number }>(
      `/career/learning-items/${itemId}`,
      {
        method: "PATCH",
        body: JSON.stringify({ is_completed }),
      }
    ),
  recordVoiceConsent: (granted: boolean) =>
    apiFetch<{ id: string; granted: boolean }>("/auth/consent", {
      method: "POST",
      body: JSON.stringify({ consent_type: "voice_recording", granted, policy_version: "1.0" }),
    }),
  startStandaloneMockInterview: (payload: {
    mode: "text" | "voice";
    round_type: "hr" | "technical" | "coding" | "project" | "resume" | "jd";
    resume_version_id?: string;
    company_name?: string;
    role_title?: string;
    jd_text?: string;
  }) =>
    apiFetch<{
      session_id: string;
      status: string;
      round_type: string;
      current_question: string;
      question_index: number;
    }>("/mock-interviews/standalone", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  submitMockAnswer: (sessionId: string, answer: string) =>
    apiFetch<{
      evaluation: MockInterviewEvaluation;
      next_question: string | null;
      completed: boolean;
      overall_summary?: {
        questions_answered: number;
        dimension_averages: Record<string, number>;
      } | null;
    }>(`/mock-interviews/${sessionId}/answer`, {
      method: "POST",
      body: JSON.stringify({ answer }),
    }),
  listMockInterviewHistory: () => apiFetch<MockInterviewHistoryItem[]>("/mock-interviews/history"),
  deleteMockInterview: (sessionId: string) =>
    apiFetch<void>(`/mock-interviews/${sessionId}`, { method: "DELETE" }),
  listInterviewPrepSessions: () =>
    apiFetch<InterviewPrepSessionItem[]>("/interview-prep/sessions"),
  getInterviewPrepSession: (sessionId: string) =>
    apiFetch<{
      session: InterviewPrepSessionItem;
      questions: InterviewQuestionItem[];
      study_focus: string[];
    }>(`/interview-prep/sessions/${sessionId}`),
  deleteInterviewPrepSession: (sessionId: string) =>
    apiFetch<void>(`/interview-prep/sessions/${sessionId}`, { method: "DELETE" }),
  interviewPrepSessionPdfUrl: (sessionId: string) =>
    `${API_BASE}/interview-prep/sessions/${sessionId}/pdf`,
  previewExternalResumeForPrep: async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    const csrf = getCookie("csrf_token");
    const res = await fetch(`${API_BASE}/interview-prep/preview-resume`, {
      method: "POST",
      credentials: "include",
      headers: csrf ? { "X-CSRF-Token": csrf } : {},
      body: form,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "Failed to preview resume");
    }
    return res.json() as Promise<{
      filename: string;
      file_type: string;
      page_count: number;
      text_preview: string;
      warnings: string[];
    }>;
  },
  generateResumeInterviewPrep: async (payload: {
    resumeVersionId?: string;
    file?: File | null;
    maxQuestions?: number;
  }) => {
    const form = new FormData();
    if (payload.resumeVersionId) form.append("resume_version_id", payload.resumeVersionId);
    if (payload.maxQuestions) form.append("max_questions", String(payload.maxQuestions));
    if (payload.file) form.append("file", payload.file);
    const csrf = getCookie("csrf_token");
    const res = await fetch(`${API_BASE}/interview-prep/generate`, {
      method: "POST",
      credentials: "include",
      headers: csrf ? { "X-CSRF-Token": csrf } : {},
      body: form,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "Failed to generate interview preparation");
    }
    return res.json() as Promise<{
      session: InterviewPrepSessionItem;
      questions: InterviewQuestionItem[];
      study_focus: string[];
      resume_preview: string;
    }>;
  },
  generateStandaloneInterviewPrep: (payload: {
    resume_version_id?: string;
    application_id?: string;
    company_name?: string;
    role_title?: string;
    jd_text?: string;
  }) =>
    apiFetch<{ questions: InterviewQuestionItem[]; study_focus: string[] }>(
      "/interview-prep/standalone",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  listInterviewQuestions: (applicationId?: string) =>
    apiFetch<InterviewQuestionItem[]>(
      applicationId
        ? `/interview-questions?application_id=${encodeURIComponent(applicationId)}`
        : "/interview-questions"
    ),
  updateInterviewQuestion: (
    questionId: string,
    payload: { is_practiced?: boolean; is_saved?: boolean; user_notes?: string }
  ) =>
    apiFetch<{ id: string; is_practiced: boolean; is_saved: boolean; user_notes: string }>(
      `/interview-questions/${questionId}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    ),
  evaluateInterviewPrepAnswer: (questionId: string, answer: string) =>
    apiFetch<{
      question_id: string;
      is_practiced: boolean;
      evaluation: {
        score_pct: number;
        strengths: string[];
        improvements: string[];
        weak_areas: string[];
        suggested_answer_upgrade: string;
      };
    }>(`/interview-prep/questions/${questionId}/evaluate`, {
      method: "POST",
      body: JSON.stringify({ answer }),
    }),
  exportInterviewPrepUrl: (format: "pdf" | "docx", applicationId?: string) =>
    `${API_BASE}/interview-prep/export?format=${format}${
      applicationId ? `&application_id=${encodeURIComponent(applicationId)}` : ""
    }`,
  uploadAttachment: async (
    file: File
  ): Promise<{
    id: string;
    filename: string;
    file_type: string;
    extracted_text: string;
    warnings: string[];
  }> => {
    const formData = new FormData();
    formData.append("file", file);
    const csrf = getCookie("csrf_token");
    const res = await fetch(`${API_BASE}/uploads`, {
      method: "POST",
      credentials: "include",
      headers: csrf ? { "X-CSRF-Token": csrf } : undefined,
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "File upload failed");
    }
    return res.json();
  },
  uploadResume: async (
    file: File,
    label?: string,
    documentId?: string
  ): Promise<ResumeVersion> => {
    const formData = new FormData();
    formData.append("file", file);
    if (label) formData.append("label", label);
    if (documentId) formData.append("document_id", documentId);
    const csrf = getCookie("csrf_token");
    const res = await fetch(`${API_BASE}/resumes`, {
      method: "POST",
      credentials: "include",
      headers: csrf ? { "X-CSRF-Token": csrf } : undefined,
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "Resume upload failed");
    }
    return res.json() as Promise<ResumeVersion>;
  },
  streamChatUrl: (conversationId: string) =>
    `${API_BASE}/conversations/${conversationId}/messages`,
};
