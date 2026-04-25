"""Upload handling — persist to disk + extract text/hints."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import List
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlmodel import Session

from ..config import get_settings
from ..database import get_session
from ..models import Upload
from ..schemas import UploadRead
from ..services import multimodal_service

router = APIRouter(prefix="/api", tags=["uploads"])


@dataclass
class StoredUpload:
    id: int
    filename: str
    kind: str
    extracted_text: str
    stored_path: str = ""
    mime_type: str | None = None


async def handle_upload(
    session: Session, *, upload: UploadFile, trip_id: int | None
) -> StoredUpload:
    settings = get_settings()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(upload.filename or "file").suffix
    stored_name = f"{uuid4().hex}{suffix}"
    target = settings.upload_dir / stored_name
    size = 0
    with target.open("wb") as out:
        while True:
            chunk = await upload.read(65_536)
            if not chunk:
                break
            size += len(chunk)
            out.write(chunk)
    await upload.close()

    extracted = multimodal_service.extract(
        target, mime=upload.content_type, original_filename=upload.filename or stored_name
    )

    record = Upload(
        trip_id=trip_id,
        filename=upload.filename or stored_name,
        stored_path=str(target),
        mime_type=upload.content_type,
        size_bytes=size,
        extracted_json=json.dumps({"text": extracted.text, "hints": extracted.hints}),
    )
    session.add(record)
    session.flush()
    return StoredUpload(
        id=record.id,  # type: ignore[arg-type]
        filename=record.filename,
        kind=str(extracted.hints.get("kind", "unknown")),
        extracted_text=extracted.text,
        stored_path=str(target),
        mime_type=upload.content_type,
    )


@router.post("/uploads", response_model=UploadRead, status_code=201)
async def create_upload(
    file: UploadFile = File(...),
    trip_id: int | None = None,
    session: Session = Depends(get_session),
) -> UploadRead:
    stored = await handle_upload(session, upload=file, trip_id=trip_id)
    session.commit()
    record = session.get(Upload, stored.id)
    if not record:  # pragma: no cover
        raise HTTPException(status_code=500, detail="upload vanished after commit")
    return UploadRead.model_validate(record)
