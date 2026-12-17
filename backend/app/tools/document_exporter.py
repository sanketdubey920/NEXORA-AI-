"""Deterministic ATS-clean DOCX and PDF exporter for resume versions."""

from copy import deepcopy
import io
import re
import textwrap
from typing import Any

import docx
import pymupdf
from docx.shared import Inches, Pt, RGBColor


def build_resume_filename_stem(company_name: str, role_title: str) -> str:
    """Build sanitized CompanyName_RoleName_Resume stem (e.g. Google_AI_Engineer_Resume)."""
    def _clean(part: str) -> str:
        s = re.sub(r"[^A-Za-z0-9]+", "_", (part or "").strip()).strip("_")
        s = re.sub(r"_+", "_", s)
        return s

    comp = _clean(company_name)
    role = _clean(role_title)
    if comp.lower() in {"", "unknown", "none"}:
        comp = ""
    if role.lower() in {"", "unknown", "none"}:
        role = ""

    parts = [p for p in (comp, role) if p]
    if not parts:
        return "Tailored_Resume"
    stem = "_".join(parts)
    if not stem.lower().endswith("_resume"):
        stem = f"{stem}_Resume"
    return stem[:110]


_SECTION_KEY_ALIASES: dict[str, tuple[str, ...]] = {
    "summary": ("summary", "professional summary", "profile", "objective", "career objective", "about"),
    "skills": ("skills", "technical skills", "core competencies", "technologies"),
    "experience": ("experience", "work experience", "employment", "professional experience"),
    "projects": ("projects", "key projects", "academic projects", "personal projects"),
    "education": ("education", "certifications", "education & certifications", "academic"),
}


def _classify_heading(text: str) -> str | None:
    norm = re.sub(r"[^a-z& ]+", " ", text.strip().lower()).strip()
    if not norm or len(norm) > 55:
        return None
    for key, aliases in _SECTION_KEY_ALIASES.items():
        if norm in aliases or any(norm.startswith(a) for a in aliases):
            return key
    return None


def extract_master_format_profile(raw_bytes: bytes, file_type: str) -> dict[str, Any]:
    """Extract layout, margins, typography, colors, and section order from the Master Resume."""
    profile: dict[str, Any] = {
        "source_file_type": file_type.lower(),
        "page_width": 612.0,
        "page_height": 792.0,
        "margin_top": 48.0,
        "margin_bottom": 48.0,
        "margin_left": 50.0,
        "margin_right": 50.0,
        "font_name": "Calibri",
        "body_size": 10.0,
        "heading_size": 11.0,
        "title_size": 14.0,
        "heading_color": [0.12, 0.16, 0.24],
        "section_order": ["summary", "skills", "experience", "projects", "education"],
    }
    try:
        if file_type.lower() == "docx":
            doc = docx.Document(io.BytesIO(raw_bytes))
            if doc.sections:
                sec = doc.sections[0]
                if sec.page_width:
                    profile["page_width"] = float(sec.page_width.pt)
                if sec.page_height:
                    profile["page_height"] = float(sec.page_height.pt)
                if sec.top_margin:
                    profile["margin_top"] = float(sec.top_margin.pt)
                if sec.bottom_margin:
                    profile["margin_bottom"] = float(sec.bottom_margin.pt)
                if sec.left_margin:
                    profile["margin_left"] = float(sec.left_margin.pt)
                if sec.right_margin:
                    profile["margin_right"] = float(sec.right_margin.pt)
            normal = doc.styles["Normal"] if "Normal" in doc.styles else None
            if normal and normal.font.name:
                profile["font_name"] = normal.font.name
            if normal and normal.font.size:
                profile["body_size"] = float(normal.font.size.pt)

            order: list[str] = []
            for p in doc.paragraphs:
                sec_key = _classify_heading(p.text)
                if sec_key and sec_key not in order:
                    is_heading = (p.style and "Heading" in (p.style.name or "")) or any(
                        r.bold for r in p.runs
                    )
                    if is_heading or p.text.strip().isupper():
                        order.append(sec_key)
                        for r in p.runs:
                            if r.font.size:
                                profile["heading_size"] = float(r.font.size.pt)
                            if r.font.color and r.font.color.rgb:
                                rgb = r.font.color.rgb
                                profile["heading_color"] = [
                                    round(rgb[0] / 255.0, 3),
                                    round(rgb[1] / 255.0, 3),
                                    round(rgb[2] / 255.0, 3),
                                ]
                            break
            if order:
                for default_k in ["summary", "skills", "experience", "projects", "education"]:
                    if default_k not in order:
                        order.append(default_k)
                profile["section_order"] = order
        elif file_type.lower() == "pdf":
            pdf = pymupdf.open(stream=raw_bytes, filetype="pdf")
            if pdf.page_count > 0:
                page = pdf[0]
                profile["page_width"] = float(page.rect.width)
                profile["page_height"] = float(page.rect.height)
                text_dict = page.get_text("dict")
                x0s: list[float] = []
                x1s: list[float] = []
                y0s: list[float] = []
                sizes: list[float] = []
                order: list[str] = []
                for block in text_dict.get("blocks", []):
                    if block.get("type") != 0:
                        continue
                    bbox = block.get("bbox", [50, 48, 562, 744])
                    x0s.append(float(bbox[0]))
                    x1s.append(float(bbox[2]))
                    y0s.append(float(bbox[1]))
                    block_text = " ".join(
                        "".join(span.get("text", "") for span in line.get("spans", []))
                        for line in block.get("lines", [])
                    ).strip()
                    sec_key = _classify_heading(block_text)
                    if sec_key and sec_key not in order:
                        order.append(sec_key)
                    for line in block.get("lines", []):
                        for span in line.get("spans", []):
                            sz = float(span.get("size", 10.0))
                            if 6.0 <= sz <= 28.0:
                                sizes.append(sz)
                            if sec_key and span.get("color") is not None:
                                c_int = int(span["color"])
                                r_c = ((c_int >> 16) & 0xFF) / 255.0
                                g_c = ((c_int >> 8) & 0xFF) / 255.0
                                b_c = (c_int & 0xFF) / 255.0
                                if (r_c, g_c, b_c) != (0.0, 0.0, 0.0):
                                    profile["heading_color"] = [
                                        round(r_c, 3),
                                        round(g_c, 3),
                                        round(b_c, 3),
                                    ]
                                profile["heading_size"] = round(sz, 1)
                if x0s:
                    profile["margin_left"] = max(24.0, min(90.0, min(x0s)))
                if x1s:
                    profile["margin_right"] = max(24.0, min(90.0, profile["page_width"] - max(x1s)))
                if y0s:
                    profile["margin_top"] = max(24.0, min(90.0, min(y0s)))
                if sizes:
                    sorted_sizes = sorted(sizes)
                    profile["body_size"] = round(sorted_sizes[len(sorted_sizes) // 2], 1)
                    profile["title_size"] = round(max(12.0, min(22.0, max(sizes))), 1)
                if order:
                    for default_k in ["summary", "skills", "experience", "projects", "education"]:
                        if default_k not in order:
                            order.append(default_k)
                    profile["section_order"] = order
            pdf.close()
    except Exception:
        pass
    return profile


def _replace_paragraph_text_preserving_style(paragraph: Any, new_text: str) -> None:
    """Replace text inside a python-docx paragraph while preserving its run formatting."""
    if paragraph.runs:
        first_run = paragraph.runs[0]
        first_run.text = new_text
        for run in paragraph.runs[1:]:
            run.text = ""
    else:
        paragraph.text = new_text


def _clone_paragraph_after(ref_paragraph: Any, new_text: str) -> Any:
    """Clone a paragraph's XML formatting right after ref_paragraph with new_text."""
    new_p_el = deepcopy(ref_paragraph._p)
    ref_paragraph._p.addnext(new_p_el)
    new_p = docx.text.paragraph.Paragraph(new_p_el, ref_paragraph._parent)
    _replace_paragraph_text_preserving_style(new_p, new_text)
    return new_p


def preserve_docx_formatting(
    source_docx_bytes: bytes,
    summary: str,
    skills: list[str],
    experience_bullets: list[str],
    project_bullets: list[str],
    skill_categories: dict[str, list[str]] | None = None,
) -> bytes:
    """Modify the original Master Resume DOCX in place, preserving all layout, fonts, styles, and margins."""
    doc = docx.Document(io.BytesIO(source_docx_bytes))
    paragraphs = list(doc.paragraphs)

    # Locate section ranges by heading paragraphs
    section_starts: list[tuple[int, str]] = []
    for idx, p in enumerate(paragraphs):
        sec_key = _classify_heading(p.text)
        if not sec_key:
            continue
        is_heading = (p.style and "Heading" in (p.style.name or "")) or any(
            r.bold for r in p.runs
        ) or p.text.strip().isupper()
        if is_heading:
            section_starts.append((idx, sec_key))

    if not section_starts:
        # Original DOCX has no recognizable headings; return preserved copy untouched
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    skills_lines: list[str] = []
    if skill_categories and any(skill_categories.values()):
        for cat, items in skill_categories.items():
            if items:
                skills_lines.append(f"{cat}: {', '.join(items)}")
    elif skills:
        skills_lines.append(", ".join(skills))

    replacement_map: dict[str, list[str]] = {
        "summary": [summary.strip()] if summary.strip() else [],
        "skills": skills_lines,
        "experience": [b.strip() for b in experience_bullets if b.strip()],
        "projects": [p.strip() for p in project_bullets if p.strip()],
    }

    for pos, (start_idx, sec_key) in enumerate(section_starts):
        if sec_key not in replacement_map:
            continue
        new_lines = replacement_map[sec_key]
        end_idx = section_starts[pos + 1][0] if pos + 1 < len(section_starts) else len(paragraphs)
        heading_p = paragraphs[start_idx]
        body_paras = [p for p in paragraphs[start_idx + 1 : end_idx] if p.text.strip()]

        # If Career Objective was replaced with a Professional Summary, update heading preserving style
        if sec_key == "summary" and "objective" in heading_p.text.lower() and new_lines:
            replacement_heading = (
                "PROFESSIONAL SUMMARY" if heading_p.text.strip().isupper() else "Professional Summary"
            )
            _replace_paragraph_text_preserving_style(heading_p, replacement_heading)

        # If the AI intentionally removed all items in this section (e.g. irrelevant projects), remove section cleanly
        if not new_lines:
            for p_to_del in paragraphs[start_idx:end_idx]:
                p_el = p_to_del._p
                parent = p_el.getparent()
                if parent is not None:
                    parent.remove(p_el)
            continue

        if not body_paras:
            continue

        # Update existing paragraphs in-place preserving their exact run & paragraph formatting
        for i, line in enumerate(new_lines):
            if i < len(body_paras):
                _replace_paragraph_text_preserving_style(body_paras[i], line)
            else:
                last_ref = body_paras[-1]
                cloned = _clone_paragraph_after(last_ref, line)
                body_paras.append(cloned)

        # Remove extra old paragraphs from this section if tailored version is shorter
        for extra_p in body_paras[len(new_lines) :]:
            p_el = extra_p._p
            parent = p_el.getparent()
            if parent is not None:
                parent.remove(p_el)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_resume_to_docx(
    title: str,
    summary: str,
    skills: list[str],
    experience_bullets: list[str],
    project_bullets: list[str],
    candidate_header: str = "",
    skill_categories: dict[str, list[str]] | None = None,
    education_certifications: list[str] | None = None,
    format_profile: dict[str, Any] | None = None,
) -> bytes:
    """Render a clean, single-column, ATS-readable DOCX resume matching Master Resume formatting."""
    fp = format_profile or {}
    doc = docx.Document()
    for section in doc.sections:
        if fp.get("page_width"):
            section.page_width = Pt(float(fp["page_width"]))
        if fp.get("page_height"):
            section.page_height = Pt(float(fp["page_height"]))
        section.top_margin = Pt(float(fp.get("margin_top", 43.2)))
        section.bottom_margin = Pt(float(fp.get("margin_bottom", 43.2)))
        section.left_margin = Pt(float(fp.get("margin_left", 50.4)))
        section.right_margin = Pt(float(fp.get("margin_right", 50.4)))

    normal_style = doc.styles["Normal"]
    normal_style.font.name = str(fp.get("font_name", "Calibri"))
    normal_style.font.size = Pt(float(fp.get("body_size", 10.5)))

    hc = fp.get("heading_color", [0.12, 0.16, 0.24])
    heading_rgb = RGBColor(
        int(max(0, min(255, round(float(hc[0]) * 255)))),
        int(max(0, min(255, round(float(hc[1]) * 255)))),
        int(max(0, min(255, round(float(hc[2]) * 255)))),
    )

    heading = doc.add_heading(title, level=1)
    heading.paragraph_format.space_after = Pt(2)
    if candidate_header.strip():
        hdr_p = doc.add_paragraph(candidate_header.strip())
        hdr_p.paragraph_format.space_after = Pt(8)

    def _add_section_heading(text: str) -> None:
        h = doc.add_heading(text, level=2)
        h.paragraph_format.space_before = Pt(8)
        h.paragraph_format.space_after = Pt(3)
        for run in h.runs:
            run.font.color.rgb = heading_rgb
            if fp.get("heading_size"):
                run.font.size = Pt(float(fp["heading_size"]))

    def _render_summary() -> None:
        if summary.strip():
            _add_section_heading("Professional Summary")
            p = doc.add_paragraph(summary.strip())
            p.paragraph_format.space_after = Pt(4)

    def _render_skills() -> None:
        if skill_categories and any(skill_categories.values()):
            _add_section_heading("Technical Skills")
            for category, items in skill_categories.items():
                if items:
                    p = doc.add_paragraph()
                    p.paragraph_format.space_after = Pt(2)
                    cat_run = p.add_run(f"{category}: ")
                    cat_run.bold = True
                    p.add_run(", ".join(items))
        elif skills:
            _add_section_heading("Technical Skills")
            p = doc.add_paragraph(", ".join(skills))
            p.paragraph_format.space_after = Pt(4)

    def _render_experience() -> None:
        if experience_bullets:
            _add_section_heading("Experience")
            for bullet in experience_bullets:
                p = doc.add_paragraph(bullet, style="List Bullet")
                p.paragraph_format.space_after = Pt(2)

    def _render_projects() -> None:
        if project_bullets:
            _add_section_heading("Projects")
            for bullet in project_bullets:
                p = doc.add_paragraph(bullet, style="List Bullet")
                p.paragraph_format.space_after = Pt(2)

    def _render_education() -> None:
        if education_certifications:
            _add_section_heading("Education & Certifications")
            for item in education_certifications:
                p = doc.add_paragraph(item, style="List Bullet")
                p.paragraph_format.space_after = Pt(2)

    section_renderers = {
        "summary": _render_summary,
        "skills": _render_skills,
        "experience": _render_experience,
        "projects": _render_projects,
        "education": _render_education,
    }
    order = fp.get("section_order") or ["summary", "skills", "experience", "projects", "education"]
    for sec in order:
        fn = section_renderers.get(sec)
        if fn:
            fn()

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_resume_to_pdf(
    title: str,
    summary: str,
    skills: list[str],
    experience_bullets: list[str],
    project_bullets: list[str],
    candidate_header: str = "",
    skill_categories: dict[str, list[str]] | None = None,
    education_certifications: list[str] | None = None,
    format_profile: dict[str, Any] | None = None,
) -> bytes:
    """Render a clean, text-selectable, ATS-readable PDF resume matching Master Resume formatting."""
    fp = format_profile or {}
    pdf = pymupdf.open()
    page_w = float(fp.get("page_width", 612.0))
    page_h = float(fp.get("page_height", 792.0))
    margin_x = float(fp.get("margin_left", 50.0))
    margin_top = float(fp.get("margin_top", 50.0))
    margin_bottom = float(fp.get("margin_bottom", 50.0))
    max_y = page_h - margin_bottom
    usable_w = max(250.0, page_w - margin_x - float(fp.get("margin_right", margin_x)))
    body_size = float(fp.get("body_size", 10.0))
    heading_size = float(fp.get("heading_size", 11.0))
    title_size = float(fp.get("title_size", 14.0))
    hc = fp.get("heading_color", [0.12, 0.16, 0.24])
    heading_color = (float(hc[0]), float(hc[1]), float(hc[2]))
    wrap_width = max(55, int(usable_w / max(4.8, body_size * 0.52)))

    blocks: list[tuple[str, str]] = [("title", title)]
    if candidate_header.strip():
        blocks.append(("header", candidate_header.strip()))
    blocks.append(("gap", ""))

    def _add_summary_blocks() -> None:
        if summary.strip():
            blocks.append(("heading", "PROFESSIONAL SUMMARY"))
            blocks.append(("body", summary.strip()))
            blocks.append(("gap", ""))

    def _add_skills_blocks() -> None:
        if skill_categories and any(skill_categories.values()):
            blocks.append(("heading", "TECHNICAL SKILLS"))
            for category, items in skill_categories.items():
                if items:
                    blocks.append(("body", f"{category}: {', '.join(items)}"))
            blocks.append(("gap", ""))
        elif skills:
            blocks.append(("heading", "TECHNICAL SKILLS"))
            blocks.append(("body", ", ".join(skills)))
            blocks.append(("gap", ""))

    def _add_experience_blocks() -> None:
        if experience_bullets:
            blocks.append(("heading", "EXPERIENCE"))
            for b in experience_bullets:
                blocks.append(("bullet", b))
            blocks.append(("gap", ""))

    def _add_projects_blocks() -> None:
        if project_bullets:
            blocks.append(("heading", "PROJECTS"))
            for p in project_bullets:
                blocks.append(("bullet", p))
            blocks.append(("gap", ""))

    def _add_education_blocks() -> None:
        if education_certifications:
            blocks.append(("heading", "EDUCATION & CERTIFICATIONS"))
            for item in education_certifications:
                blocks.append(("bullet", item))

    block_builders = {
        "summary": _add_summary_blocks,
        "skills": _add_skills_blocks,
        "experience": _add_experience_blocks,
        "projects": _add_projects_blocks,
        "education": _add_education_blocks,
    }
    order = fp.get("section_order") or ["summary", "skills", "experience", "projects", "education"]
    for sec in order:
        fn = block_builders.get(sec)
        if fn:
            fn()

    page = pdf.new_page(width=page_w, height=page_h)
    y = margin_top

    def _ensure_space(needed: float) -> None:
        nonlocal page, y
        if y + needed > max_y:
            page = pdf.new_page(width=page_w, height=page_h)
            y = margin_top

    for kind, text in blocks:
        if kind == "gap":
            y += 6
            continue

        if kind == "title":
            wrapped = textwrap.wrap(text, width=62) or [text]
            for ln in wrapped:
                _ensure_space(title_size + 5)
                page.insert_text(
                    (margin_x, y + title_size - 2),
                    ln,
                    fontsize=title_size,
                    fontname="helv",
                    color=(0.08, 0.12, 0.2),
                )
                y += title_size + 4
        elif kind == "header":
            wrapped = textwrap.wrap(text, width=92) or [text]
            for ln in wrapped:
                _ensure_space(13)
                page.insert_text(
                    (margin_x, y + 10), ln, fontsize=max(8.5, body_size - 0.5), fontname="helv", color=(0.3, 0.35, 0.42)
                )
                y += 13
        elif kind == "heading":
            _ensure_space(heading_size + 9)
            y += 4
            page.insert_text(
                (margin_x, y + heading_size),
                text,
                fontsize=heading_size,
                fontname="hebo",
                color=heading_color,
            )
            y += heading_size + 3
            page.draw_line((margin_x, y), (page_w - margin_x, y), color=(0.8, 0.84, 0.9), width=0.7)
            y += 6
        elif kind == "body":
            for para in text.splitlines():
                wrapped = textwrap.wrap(para, width=wrap_width) or [""]
                for ln in wrapped:
                    _ensure_space(body_size + 3)
                    page.insert_text(
                        (margin_x, y + body_size), ln, fontsize=body_size, fontname="helv", color=(0.1, 0.1, 0.1)
                    )
                    y += body_size + 3
        elif kind == "bullet":
            wrapped = textwrap.wrap(text, width=max(40, wrap_width - 4)) or [text]
            for idx, ln in enumerate(wrapped):
                _ensure_space(body_size + 3)
                prefix = "• " if idx == 0 else "  "
                page.insert_text(
                    (margin_x + 6, y + body_size),
                    f"{prefix}{ln}",
                    fontsize=body_size,
                    fontname="helv",
                    color=(0.1, 0.1, 0.1),
                )
                y += body_size + 3

    pdf_bytes = pdf.tobytes()
    pdf.close()
    return pdf_bytes


def extract_export_fields(
    extracted_content: dict[str, Any],
) -> tuple[str, list[str], list[str], list[str]]:
    """Normalize either structured tailored draft or raw uploaded resume text for export."""
    if "summary" in extracted_content and "experience_bullets" in extracted_content:
        summary = str(extracted_content.get("summary", ""))
        skills = [str(s) for s in extracted_content.get("skills", [])]
        exp = [
            str(b.get("claim_text", b)) if isinstance(b, dict) else str(b)
            for b in extracted_content.get("experience_bullets", [])
        ]
        proj = [
            str(p.get("claim_text", p)) if isinstance(p, dict) else str(p)
            for p in extracted_content.get("project_bullets", [])
        ]
        return summary, skills, exp, proj

    raw_text = str(extracted_content.get("raw_text", ""))
    return raw_text, [], [], []


def extract_full_export_sections(extracted_content: dict[str, Any]) -> dict[str, Any]:
    """Extract all structured ATS export sections including categorized skills & education."""
    summary, skills, exp, proj = extract_export_fields(extracted_content)
    raw_cats = extracted_content.get("skill_categories") or {}
    skill_categories: dict[str, list[str]] = {
        str(k): [str(v) for v in vals] for k, vals in raw_cats.items() if isinstance(vals, list)
    }
    education_certifications = [
        str(item) for item in extracted_content.get("education_certifications", [])
    ]
    return {
        "candidate_header": str(extracted_content.get("candidate_header", "")),
        "summary": summary,
        "skills": skills,
        "skill_categories": skill_categories,
        "experience_bullets": exp,
        "project_bullets": proj,
        "education_certifications": education_certifications,
        "section_order": [
            str(s) for s in extracted_content.get("section_order", []) if str(s).strip()
        ],
    }


def export_interview_prep_to_docx(
    title: str,
    questions: list[dict[str, Any]],
) -> bytes:
    """Export topic-wise Interview Preparation Study Material to editable DOCX."""
    doc = docx.Document()
    doc.add_heading(title, level=0)
    doc.add_paragraph("Generated by NEXORA AI — Your Personal AI Career Partner")

    # Group by topic
    topics: dict[str, list[dict[str, Any]]] = {}
    for q in questions:
        topic = str(q.get("topic") or q.get("category") or "General")
        topics.setdefault(topic, []).append(q)

    doc.add_heading("Table of Contents", level=1)
    for idx, topic in enumerate(topics.keys(), start=1):
        doc.add_paragraph(f"{idx}. {topic} ({len(topics[topic])} questions)")

    for topic, items in topics.items():
        doc.add_heading(topic, level=1)
        for q in sorted(items, key=lambda x: int(x.get("priority", 2))):
            prio = q.get("priority", 2)
            diff = q.get("difficulty", "medium")
            doc.add_heading(f"[Priority {prio} | {diff}] {q.get('question_text', '')}", level=2)
            fw = q.get("answer_framework") or {}
            if fw.get("definition"):
                doc.add_paragraph(f"Definition: {fw['definition']}")
            if fw.get("one_line_answer"):
                doc.add_paragraph(f"One-Line Answer: {fw['one_line_answer']}")
            if fw.get("detailed_explanation"):
                doc.add_paragraph(f"Detailed Explanation:\n{fw['detailed_explanation']}")
            if fw.get("technical_points"):
                doc.add_paragraph("Key Technical Points:")
                for pt in fw["technical_points"]:
                    doc.add_paragraph(f"• {pt}")
            if fw.get("example"):
                doc.add_paragraph(f"Example: {fw['example']}")
            concepts = fw.get("key_concepts") or []
            if concepts:
                doc.add_paragraph(f"Key Concepts: {', '.join(str(c) for c in concepts)}")
            ans = fw.get("answer_framework") or ""
            if ans and ans != fw.get("detailed_explanation"):
                doc.add_paragraph(f"Answer Framework:\n{ans}")
            if fw.get("follow_up_questions"):
                doc.add_paragraph("Follow-up Questions:")
                for fq in fw["follow_up_questions"]:
                    doc.add_paragraph(f"• {fq}")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_interview_prep_to_pdf(
    title: str,
    questions: list[dict[str, Any]],
) -> bytes:
    """Export topic-wise Interview Preparation Study Material to paginated PDF with TOC."""
    pdf = pymupdf.open()
    margin_x = 50
    max_y = 740
    page_num = 0

    def _new_page():
        nonlocal page_num
        page_num += 1
        p = pdf.new_page(width=612, height=792)
        p.insert_text(
            (margin_x, 772),
            f"NEXORA AI — Interview Study Guide | Page {page_num}",
            fontsize=8,
            color=(0.45, 0.48, 0.55),
        )
        return p, 56

    page, y = _new_page()

    def _write_wrapped(text: str, fontsize: int = 10, bold: bool = False, indent: int = 0) -> None:
        nonlocal page, y
        fontname = "helv" if not bold else "hebo"
        wrap_width = max(40, int((512 - indent) / (fontsize * 0.52)))
        for raw_line in text.splitlines() or [""]:
            wrapped = textwrap.wrap(raw_line, width=wrap_width) or [""]
            for line in wrapped:
                if y > max_y:
                    page, y = _new_page()
                page.insert_text(
                    (margin_x + indent, y),
                    line,
                    fontsize=fontsize,
                    fontname=fontname,
                    color=(0.08, 0.1, 0.15),
                )
                y += fontsize + 4

    _write_wrapped(title, fontsize=15, bold=True)
    _write_wrapped("Your Career. Your Partner. Your Next Move.", fontsize=9)
    y += 10

    topics: dict[str, list[dict[str, Any]]] = {}
    for q in questions:
        topic = str(q.get("topic") or q.get("category") or "General")
        topics.setdefault(topic, []).append(q)

    _write_wrapped("Table of Contents", fontsize=12, bold=True)
    for idx, topic in enumerate(topics.keys(), start=1):
        _write_wrapped(f"{idx}. {topic} ({len(topics[topic])} questions)", fontsize=10, indent=10)
    y += 12

    for topic, items in topics.items():
        _write_wrapped(topic, fontsize=13, bold=True)
        y += 4
        for q in sorted(items, key=lambda x: int(x.get("priority", 2))):
            prio = q.get("priority", 2)
            diff = q.get("difficulty", "medium")
            _write_wrapped(
                f"[Priority {prio} | {diff}] {q.get('question_text', '')}",
                fontsize=10,
                bold=True,
                indent=6,
            )
            fw = q.get("answer_framework") or {}
            if fw.get("definition"):
                _write_wrapped(f"Definition: {fw['definition']}", fontsize=9, indent=12)
            if fw.get("one_line_answer"):
                _write_wrapped(f"One-Line Answer: {fw['one_line_answer']}", fontsize=9, indent=12)
            if fw.get("interview_ready_response"):
                _write_wrapped(
                    f"Interview-Ready Response: {fw['interview_ready_response']}",
                    fontsize=9,
                    indent=12,
                )
            if fw.get("detailed_explanation"):
                _write_wrapped(f"Explanation: {fw['detailed_explanation']}", fontsize=9, indent=12)
            if fw.get("technical_points"):
                _write_wrapped(
                    "Technical Points: " + "; ".join(str(p) for p in fw["technical_points"]),
                    fontsize=9,
                    indent=12,
                )
            if fw.get("example"):
                _write_wrapped(f"Example: {fw['example']}", fontsize=9, indent=12)
            concepts = fw.get("key_concepts") or []
            if concepts:
                _write_wrapped(
                    f"Key Concepts: {', '.join(str(c) for c in concepts)}",
                    fontsize=9,
                    indent=12,
                )
            ans = str(fw.get("answer_framework") or "")
            if ans and ans != fw.get("detailed_explanation"):
                _write_wrapped(ans, fontsize=9, indent=12)
            if fw.get("follow_up_questions"):
                _write_wrapped(
                    "Follow-ups: " + " | ".join(str(f) for f in fw["follow_up_questions"]),
                    fontsize=9,
                    indent=12,
                )
            y += 6

    return pdf.tobytes()
