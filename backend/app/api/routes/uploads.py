"""Universal chat file upload & document understanding route."""

from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.db.session import get_db
from app.models.career import UploadedFile
from app.models.user import User
from app.services.storage_service import ObjectStorageService
from app.tools.document_parser import (
    SUPPORTED_CHAT_FORMATS,
    DocumentValidationError,
    validate_and_parse_universal,
)

router = APIRouter(prefix="/uploads", tags=["uploads"])


@router.get("/supported-formats")
def get_supported_formats():
    """Return the explicit list of supported attachment formats."""
    return {
        "formats": list(SUPPORTED_CHAT_FORMATS),
        "max_size_bytes": get_settings().max_upload_size_bytes,
        "max_pdf_pages": get_settings().max_pdf_pages,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_chat_attachment(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(...)],
):
    """Validate, store privately, and extract text/OCR from a chat attachment."""
    max_bytes = get_settings().max_upload_size_bytes
    chunks: list[bytes] = []
    total_read = 0
    while chunk := await file.read(64 * 1024):
        total_read += len(chunk)
        if total_read > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"File exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
            )
        chunks.append(chunk)
    raw_bytes = b"".join(chunks)
    filename = file.filename or "attachment.txt"

    try:
        parsed = validate_and_parse_universal(raw_bytes, filename)
    except DocumentValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    object_key = f"users/{current_user.id}/attachments/{uuid4()}.{parsed.file_type}"
    ObjectStorageService().put_private_bytes(
        object_key, raw_bytes, file.content_type or "application/octet-stream"
    )

    rec = UploadedFile(
        user_id=current_user.id,
        original_filename=Path(filename).name[:255],
        mime_type=(file.content_type or "application/octet-stream")[:128],
        file_size_bytes=len(raw_bytes),
        sha256_hash=parsed.sha256_hash,
        object_storage_key=object_key,
        scan_status="clean",
        purpose="chat_attachment",
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)

    return {
        "id": str(rec.id),
        "filename": rec.original_filename,
        "file_type": parsed.file_type,
        "extracted_text": parsed.text[:12000],
        "warnings": parsed.warnings,
    }
