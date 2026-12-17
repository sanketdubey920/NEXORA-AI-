# AI Career Agent — UI/UX Specification

**Document Status:** Product Design & Frontend Specification  
**Date:** 9 December 2026  
**Stack:** Next.js (App Router) + TypeScript + Tailwind CSS + shadcn/ui  

---

## 1. Design Philosophy & Branding

- **Primary Paradigm:** A **conversational-first career workspace** inspired by modern AI chat interfaces (ChatGPT / Claude Artifacts), where natural-language conversation drives complex multi-step workflows, while structured data and documents render cleanly in a **Contextual Split-Pane Panel**.
- **Original Branding:** Use a distinct product identity (e.g., **Vanguard Career** or **Meridian Career AI**—custom geometric compass/upward-path SVG mark, slate-indigo palette, crisp editorial typography). Do **not** copy ChatGPT's logo, proprietary assets, or exact visual styling.
- **Core UX Principle:** *Never trap the user in dead-end forms.* Every structured view (`My Applications`, `Resume Library`, `Interview Preparation`) can seamlessly launch or resume a scoped conversation, and every chat action can open a rich, editable Contextual Panel.

---

## 2. Application Shell & Layout Architecture

### 2.1 Desktop 3-Pane Workspace (`>= 1280px`)
```text
+--------------------+----------------------------------+-------------------------------+
| LEFT SIDEBAR       | MAIN CHAT AREA                   | CONTEXTUAL PANEL (Collapsible)|
| (260px, fixed)     | (flex-1, max-w-3xl centered)     | (420px - 540px, resizable)    |
|                    |                                  |                               |
| [+ New Chat]       | [Header: Active Context Pill]    | [Tabs / Header + Close]       |
|                    |                                  |                               |
| Navigation:        |  - Welcome Screen (if empty)     | - Resume Preview & Diff       |
| - Dashboard        |  - Message Stream (User / AI)    | - JD & Fit Analysis           |
| - My Applications  |  - Inline Tool Status Steps      | - ATS-Readiness Checklist     |
| - Resume Library   |  - Inline Approval Gate Cards    | - Company Research (Cited)    |
| - Interview Prep   |  - Context-Aware Action Chips    | - Interview Prep Pack         |
| - Career Progress  |                                  | - Application Summary         |
| - Settings         | +------------------------------+ |                               |
|                    | | Message Composer             | | [Download PDF/DOCX]         |
| Previous Chats:    | | [Attach] [Multiline] [Send]  | | [Approve & Save Version]    |
| - Stripe SWE Role  | +------------------------------+ |                               |
| - Master Resume v2 |                                  |                               |
| [User Profile Chip]|                                  |                               |
+--------------------+----------------------------------+-------------------------------+
```

---

## 3. Sidebar Navigation Specification

1. **Top Action:**
   - **`+ New Chat`** button (prominent primary/outline action; resets to a fresh conversation).
2. **Primary Workspace Views** *(clicking switches the main pane to the dedicated workspace view while keeping the sidebar persistent; each view has a "Discuss in Chat" CTA)*:
   - **`Dashboard`**: High-level summary cards (Applications by status, Recent applications, Master resume indicator, Upcoming interview prep tasks, Suggested next actions).
   - **`My Applications`**: Searchable, filterable table/cards of all `job_applications` with status badges (`Preparing`, `Ready to Apply`, `Applied`, `Interview`, `Offer`, etc.). Clicking an application opens its linked conversation + Contextual Panel.
   - **`Resume Library`**: Immutable version tree/timeline of `original`, `user_updated`, and `job_specific` resumes; shows which version is set as the **Master Default**, with Preview, Download (PDF/DOCX), Rename Label, and "Use for New Application" actions.
   - **`Interview Preparation`**: Question banks grouped by application, practiced/unpracticed filters, and launcher for **Text Mock Interviews**.
   - **`Career Progress`** *(Phase 2+)*: Cross-application skill gap trends, verified vs. missing-from-resume skills, learning roadmap milestones, and LinkedIn/GitHub suggestions.
   - **`Settings`**: Account security, Career Profile editor (verified facts & provenance), Privacy & Consent controls, Data Export, and Account Deletion.
3. **Scrollable History Section:**
   - **`Previous conversations`**: Grouped by *Today*, *Yesterday*, *Previous 7 Days*, *Older*, with hover menu for Rename and Archive/Delete.
4. **Bottom Footer:**
   - User avatar, name, and quick link to Career Profile / Sign Out.

---

## 4. Main Chat Area & Conversation Experience

### 4.1 Welcome Screen (New / Empty Chat)
- Clean centered greeting with user's name and current Master Resume status badge (e.g., *"Master Resume: Software_Engineer_v2.pdf"* or *"No master resume uploaded yet"*).
- **4 Quick-Start Action Cards:**
  1. *"Upload Master Resume"* (opens file picker / onboarding workflow)
  2. *"Analyze a Job Description"* (prompts paste or PDF/DOCX upload)
  3. *"Tailor Resume & Check ATS"*
  4. *"Start a Mock Interview"*

### 4.2 Message Stream & Rich Rendering
- **User Bubbles:** Right-aligned or clean tinted container showing text + attached file pills (filename, size, type icon).
- **AI Bubbles:** Left-aligned, full-width readable column (`65ch`–`72ch` max width) with:
  - **Streaming text** with smooth token rendering and a stop-generation control.
  - **Safe Markdown rendering** (`react-markdown` + `remark-gfm` + `rehype-sanitize`) supporting headings, tables, checklists, and syntax-highlighted code blocks (with Copy button) for technical/DSA prep.
  - **Tool / Workflow Progress Indicator:** Collapsible step indicator during multi-step LangGraph runs (e.g., `✓ Parsed JD` → `✓ Matched 12/15 requirements` → `⟳ Checking ATS readiness...`).
  - **Inline Human-in-the-Loop (HITL) Approval Cards:** Structured interactive cards inside the stream when the workflow pauses (e.g., *"Confirm Extracted Role & Company"*, *"Verify 2 Ambiguous Resume Facts"*, *"Approve Tailored Resume v3"*).
  - **Downloadable Document Cards:** Inline cards for generated PDF/DOCX resumes, cover letters, and recruiter emails with `Preview in Panel` and `Download` buttons.
  - **Context-Aware Suggested Actions:** 2–4 clickable chips below the latest AI message (e.g., *"Run Company Research"*, *"Generate Cover Letter"*, *"Practice Interview Questions"*).

### 4.3 Message Composer
- Sticky bottom container with subtle elevation:
  - **Multiline auto-expanding textarea** (`Enter` sends, `Shift+Enter` inserts newline).
  - **Attachment button (`+` / Paperclip)** + **Drag-and-drop** onto the chat area supporting PDF & DOCX (up to 10 MB) for Resumes or Job Descriptions, with upload progress and removable attachment chips before sending.
  - **Send / Stop button** with clear loading/streaming states.
  - **Inline Error Banner** with retry action for network, rate-limit, or unsupported-file errors.

---

## 5. Contextual Panels (Right-Hand Inspector)

When an AI response produces or updates a structured artifact, the right-hand **Contextual Panel** opens automatically (or via a `View Panel` pill in the message). A top tab bar lets the user switch between artifacts in the current application:

1. **JD Analysis:** Extracted company, role, location, seniority, required vs. preferred skills, responsibilities, and flagged ambiguities (editable if unconfirmed).
2. **Fit & Gap Analysis:** Requirement-by-requirement table with status pills (`Evidenced`, `Partially Evidenced`, `Not Evidenced`, `Unclear`), clickable evidence citations linking back to `profile_facts`, and an explicitly labeled *"Estimated Match Indicator"* with methodology disclaimer.
3. **Generated Resume Preview:** Clean rendered resume preview + **Before/After Diff Toggle** + **Claims-to-Evidence Inspector** (hovering any bullet highlights the supporting profile fact) + `Export PDF`, `Export DOCX`, and `Approve & Save Version` buttons.
4. **ATS-Readiness Report:** Deterministic checklist (parseability, standard headings, dates, contact info, keyword coverage) with pass/warn/fail badges and concrete fix instructions.
5. **Company Research:** Structured briefing (Overview, Products, Recent News, Role Context) with clickable, dated source citations and an *"Unavailable / Unverified"* section for transparency.
6. **Interview Preparation:** Categorized accordion of questions (Technical, DSA, Project Deep-Dive, Behavioral) with difficulty/priority tags, answer frameworks, and `Mark Practiced` / `Start Mock Interview` actions.
7. **Application Information:** Editable status selector, target resume version badge, notes, and chronological activity timeline.

---

## 6. Responsive Layouts

- **Desktop (`>= 1280px`):** 3-pane layout (Sidebar + Chat + Contextual Panel).
- **Tablet (`768px – 1279px`):** Collapsible Sidebar drawer + Chat; Contextual Panel opens as a slide-over right sheet (`480px`) with backdrop.
- **Mobile (`< 768px`):** Single-column Chat with top header (hamburger for Sidebar, panel icon for Contextual Panel). Contextual Panel opens as a full-screen modal sheet. Touch-friendly `>= 44px` tap targets.

---

## 7. Design System Recommendations

- **Typography:** `Inter` or `Plus Jakarta Sans` for UI/prose; `JetBrains Mono` for code/DSA blocks and technical diffs.
- **Color Tokens (Light & Dark Mode via CSS Variables):**
  - *Light:* `#FFFFFF` canvas, `#F8FAFC` sidebar/panel surface, `#0F172A` primary text, `#4F46E5` (Indigo-600) primary accent.
  - *Dark:* `#0B0F19` canvas, `#111827` sidebar/panel surface, `#F8FAFC` primary text, `#6366F1` (Indigo-500) primary accent.
  - *Semantic Status:* Emerald (Evidenced/Pass), Amber (Partial/Needs Review), Rose (Gap/Error), Slate (Neutral/Draft).
- **Accessibility (WCAG 2.1 AA):** Full keyboard navigation (`Cmd/Ctrl+K` quick switcher, `Esc` closes panel), visible focus rings, `aria-live="polite"` for streaming updates, and `>= 4.5:1` text contrast.
