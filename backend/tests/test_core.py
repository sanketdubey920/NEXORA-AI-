"""Unit tests for Phase 0 core config, security, logging redaction, and health endpoints."""

from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import redact_sensitive_text
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_csrf_token,
    hash_password,
    verify_csrf_token,
    verify_password,
)
from app.main import app


def test_health_endpoints() -> None:
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"

    res_v1 = client.get("/api/v1/health")
    assert res_v1.status_code == 200
    assert res_v1.json() == {"status": "ok", "version": "v1"}


def test_argon2_password_hashing() -> None:
    hashed = hash_password("StrongPassword123!")
    assert hashed.startswith("$argon2id$")
    assert verify_password("StrongPassword123!", hashed) is True
    assert verify_password("WrongPassword", hashed) is False

    with pytest.raises(ValueError):
        hash_password("short")


def test_jwt_access_and_refresh_tokens() -> None:
    user_id = uuid4()
    access = create_access_token(user_id)
    decoded = decode_token(access, expected_type="access")
    assert decoded["sub"] == str(user_id)

    refresh, refresh_hash = create_refresh_token(user_id)
    assert len(refresh_hash) == 64
    decoded_refresh = decode_token(refresh, expected_type="refresh")
    assert decoded_refresh["sub"] == str(user_id)

    # Type confusion must fail
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(access, expected_type="refresh")


def test_csrf_double_submit() -> None:
    token = generate_csrf_token()
    assert verify_csrf_token(token, token) is True
    assert verify_csrf_token(token, "tampered") is False
    assert verify_csrf_token(None, token) is False


def test_log_redaction() -> None:
    import logging

    from app.core.logging import SensitiveDataFilter

    raw = (
        "Authorization: Bearer abc.def.ghi "
        "user=alice@example.com key=AIzaSyDummyKey123456789012345 "
        "aq=AQ.DummySecretKey12345678901234567890"
    )
    masked = redact_sensitive_text(raw)
    assert "abc.def.ghi" not in masked
    assert "alice@example.com" not in masked
    assert "AIzaSyDummyKey" not in masked
    assert "AQ.DummySecretKey" not in masked
    assert "[REDACTED]" in masked
    assert "[REDACTED_EMAIL]" in masked
    assert masked.count("[REDACTED_GEMINI_KEY]") == 2

    record = logging.LogRecord(
        name="career_agent",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Failed with key %s",
        args=("AQ.DummySecretKey12345678901234567890",),
        exc_info=None,
    )
    assert SensitiveDataFilter().filter(record) is True
    assert "AQ.DummySecretKey" not in record.getMessage()


def test_production_rejects_default_secret() -> None:
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(environment="production")


def test_provider_factory_requires_api_key() -> None:
    from app.ai.providers import get_chat_model, get_embeddings_model

    empty_settings = Settings(llm_provider="google_genai", gemini_api_key="")
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        get_chat_model(settings=empty_settings)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        get_embeddings_model(settings=empty_settings)

    empty_openai = Settings(llm_provider="openai", openai_api_key="")
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        get_chat_model(settings=empty_openai)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        get_embeddings_model(settings=empty_openai)


def test_openai_provider_factory_and_error_classification() -> None:
    from app.ai.providers import (
        classify_llm_error,
        extract_text_from_message,
        get_chat_model,
        get_embeddings_model,
        has_active_llm_key,
    )

    cfg = Settings(
        llm_provider="openai",
        openai_api_key="sk-test-dummy-key-1234567890",
        llm_fast_model="gpt-4o-mini",
        llm_reasoning_model="gpt-4o",
        embedding_model="text-embedding-3-small",
    )
    assert has_active_llm_key(cfg) is True
    llm = get_chat_model(tier="fast", settings=cfg)
    assert getattr(llm, "model_name", None) == "gpt-4o-mini"
    emb = get_embeddings_model(settings=cfg)
    assert getattr(emb, "dimensions", None) == 768

    assert extract_text_from_message("hello") == "hello"
    assert extract_text_from_message([{"type": "text", "text": "hi "}]) == "hi "

    code_429, msg_429 = classify_llm_error(
        RuntimeError("Error code: 429 - You have no credits remaining"),
        provider="openai",
    )
    assert code_429 == 429
    assert "OpenAI" in msg_429

    code_422, msg_422 = classify_llm_error(
        ValueError("Bad key sk-proj-supersecretkey1234567890"),
        provider="openai",
    )
    assert code_422 == 422
    assert "sk-proj-supersecretkey1234567890" not in msg_422
    assert "[REDACTED]" in msg_422


def test_master_docx_formatting_preservation() -> None:
    import io
    import docx
    from docx.shared import Inches, Pt, RGBColor
    from app.tools.document_exporter import (
        extract_master_format_profile,
        preserve_docx_formatting,
    )

    doc = docx.Document()
    sec = doc.sections[0]
    sec.left_margin = Inches(0.55)
    sec.right_margin = Inches(0.55)
    doc.styles["Normal"].font.name = "Georgia"
    doc.styles["Normal"].font.size = Pt(11)

    h1 = doc.add_heading("PROFESSIONAL SUMMARY", level=2)
    for r in h1.runs:
        r.font.color.rgb = RGBColor(0x10, 0x40, 0x80)
    doc.add_paragraph("Original summary text.")

    doc.add_heading("EXPERIENCE", level=2)
    doc.add_paragraph("Original bullet one.", style="List Bullet")

    buf = io.BytesIO()
    doc.save(buf)
    master_bytes = buf.getvalue()

    fp = extract_master_format_profile(master_bytes, "docx")
    assert fp["font_name"] == "Georgia"
    assert abs(fp["body_size"] - 11.0) < 0.5
    assert abs(fp["margin_left"] - 39.6) < 1.0

    tailored_bytes = preserve_docx_formatting(
        master_bytes,
        summary="Tailored AI Engineer summary.",
        skills=["Python", "FastAPI"],
        experience_bullets=["Architected RAG pipeline in FastAPI.", "Reduced latency by 30%."],
        project_bullets=[],
    )
    out_doc = docx.Document(io.BytesIO(tailored_bytes))
    assert out_doc.styles["Normal"].font.name == "Georgia"
    assert abs(out_doc.sections[0].left_margin.inches - 0.55) < 0.02
    all_text = "\n".join(p.text for p in out_doc.paragraphs)
    assert "Tailored AI Engineer summary." in all_text
    assert "Architected RAG pipeline in FastAPI." in all_text
    assert "Original summary text." not in all_text


def test_resume_filename_stem_and_objective_replacement() -> None:
    import io
    import docx
    from app.tools.document_exporter import (
        build_resume_filename_stem,
        preserve_docx_formatting,
    )

    assert build_resume_filename_stem("Google", "AI Engineer") == "Google_AI_Engineer_Resume"
    assert (
        build_resume_filename_stem("Microsoft", "Machine Learning Engineer")
        == "Microsoft_Machine_Learning_Engineer_Resume"
    )
    assert build_resume_filename_stem("TCS", "Python Developer!") == "TCS_Python_Developer_Resume"

    doc = docx.Document()
    doc.add_heading("CAREER OBJECTIVE", level=2)
    doc.add_paragraph("Seeking a challenging role.")
    doc.add_heading("PROJECTS", level=2)
    doc.add_paragraph("Old irrelevant project.", style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)

    out_bytes = preserve_docx_formatting(
        buf.getvalue(),
        summary="AI Engineer specializing in RAG and FastAPI.",
        skills=[],
        experience_bullets=[],
        project_bullets=[],  # Intentionally removed irrelevant projects
    )
    out_doc = docx.Document(io.BytesIO(out_bytes))
    all_text = "\n".join(p.text for p in out_doc.paragraphs)
    assert "PROFESSIONAL SUMMARY" in all_text
    assert "CAREER OBJECTIVE" not in all_text
    assert "PROJECTS" not in all_text
    assert "Old irrelevant project." not in all_text
