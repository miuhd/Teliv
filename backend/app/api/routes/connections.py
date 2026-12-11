# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import asyncio
import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, has_any_project_permission, require_project_access
from app.connectors.registry import CONNECTOR_BY_TYPE, CONNECTOR_CATALOG, SECRET_FIELD_KEYS
from app.connectors.tester import (
    PathSecurityError,
    check_path_confinement,
    discover_columns,
    discover_schemas,
    discover_tables,
    ensure_upload_root,
    run_connection_test,
    verify_alm_ticket,
)
from app.core.config import settings
from app.core.security import decrypt_secret, encrypt_secret, scrub_secrets
from app.db.session import get_db
from app.models.connection import Connection, ProjectConnection
from app.models.user import User
from app.schemas import (
    ChunkUploadChunkResponse,
    ChunkUploadCompleteRequest,
    ChunkUploadCompleteResponse,
    ChunkUploadInitRequest,
    ChunkUploadInitResponse,
    ConnectionColumnsResponse,
    ConnectionCreate,
    ConnectionRead,
    ConnectionTestRequest,
    ConnectionTestResponse,
    ConnectionUpdate,
    LocalFileItem,
    TicketVerifyRequest,
    TicketVerifyResponse,
)
from app.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1/connections", tags=["connections"])

_MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB legacy single-shot cap
_CHUNK_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB client chunk size
_STREAM_BUF_BYTES = 1024 * 1024  # 1 MB disk streaming buffer
_UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _normalize_category(category: str) -> str:
    lowered = (category or "").strip().lower()
    if lowered in ("file", "files"):
        return "files"
    return lowered


async def _derive_unique_file_name(
    db: AsyncSession, config: dict[str, Any], connector_type: str
) -> str:
    raw_fp = str((config or {}).get("file_path") or "").replace("\\", "/").strip()
    base = raw_fp.split("/")[-1] if raw_fp else ""
    # Strip the upload endpoint's 12-hex UUID prefix so user sees e.g. 'orders_2026.csv'
    clean_base = re.sub(r"^[0-9a-f]{12}_", "", base).strip()
    if len(clean_base) < 2:
        clean_base = f"{connector_type}_file"
    clean_base = clean_base[:140]

    candidate = clean_base
    suffix = 2
    while await db.scalar(select(Connection.id).where(Connection.name == candidate)):
        candidate = f"{clean_base}_{suffix}"[:150]
        suffix += 1
    return candidate


def _split_config_and_secrets(
    config: dict[str, Any], secrets: dict[str, str]
) -> tuple[dict[str, Any], dict[str, str]]:
    clean_config: dict[str, Any] = {}
    clean_secrets: dict[str, str] = {}
    for k, v in (config or {}).items():
        if k in SECRET_FIELD_KEYS:
            if isinstance(v, str) and v.strip():
                clean_secrets[k] = v
        else:
            clean_config[k] = v
    for k, v in (secrets or {}).items():
        if isinstance(v, str) and v.strip():
            clean_secrets[k] = v
    return clean_config, clean_secrets


def _serialize_connection(conn: Connection) -> ConnectionRead:
    safe_config = {k: v for k, v in (conn.config or {}).items() if k not in SECRET_FIELD_KEYS}
    return ConnectionRead(
        id=conn.id,
        name=conn.name,
        category=conn.category,
        connector_type=conn.connector_type,
        is_stub=conn.is_stub,
        config=safe_config,
        secret_fields_set=list(conn.secret_fields_set or []),
        project_ids=[m.project_id for m in (conn.project_mappings or [])],
        last_tested_at=conn.last_tested_at,
        last_test_status=conn.last_test_status,
        last_test_message=scrub_secrets(conn.last_test_message),
        created_at=conn.created_at,
        updated_at=conn.updated_at,
    )


def _decrypt_secrets_map(conn: Connection) -> dict[str, str]:
    if not conn.encrypted_secrets:
        return {}
    return json.loads(decrypt_secret(conn.encrypted_secrets))


@router.get("/catalog")
async def get_connector_catalog(current_user: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    """Return all supported Phase 1 live and stubbed connectors."""
    return CONNECTOR_CATALOG


@router.post("/upload")
async def upload_connection_file(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Upload a local data file into the sandboxed Teliv uploads directory."""
    can_upload = (
        current_user.is_superadmin
        or has_any_project_permission(current_user, "connections.manage")
        or has_any_project_permission(current_user, "connections.map")
    )
    if not can_upload:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing connection permissions")

    raw_name = file.filename or "upload.dat"
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", raw_name.split("/")[-1].split("\\")[-1])
    if not safe_name or safe_name.startswith("."):
        safe_name = "dataset.dat"

    content = await file.read(_MAX_UPLOAD_BYTES + 1)
    if len(content) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="File exceeds 50 MB limit")

    root = ensure_upload_root()
    stored_name = f"{uuid.uuid4().hex[:12]}_{safe_name}"
    dest = (root / stored_name).resolve()
    if not dest.is_relative_to(root):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file path")

    dest.write_bytes(content)
    return {"file_path": stored_name, "original_name": safe_name, "size_bytes": len(content)}


def _sanitize_upload_filename(raw_name: str | None) -> str:
    clean = re.sub(r"[^a-zA-Z0-9._-]", "_", (raw_name or "dataset.dat").split("/")[-1].split("\\")[-1])
    if not clean or clean.startswith("."):
        return "dataset.dat"
    return clean[:180]


def _format_size_human(size_bytes: int) -> str:
    if size_bytes >= 1024**3:
        return f"{size_bytes / (1024**3):.2f} GB"
    if size_bytes >= 1024**2:
        return f"{size_bytes / (1024**2):.1f} MB"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes} B"


def _resolve_upload_session_dir(upload_id: str) -> tuple[Path, dict[str, Any]]:
    if not _UPLOAD_ID_RE.match(upload_id or ""):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid upload_id format")
    root = ensure_upload_root().resolve()
    tmp_dir = (root / ".tmp" / upload_id).resolve()
    if not tmp_dir.is_relative_to(root) or not tmp_dir.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload session not found")
    meta_file = tmp_dir / "meta.json"
    if not meta_file.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload session metadata missing")
    return tmp_dir, json.loads(meta_file.read_text(encoding="utf-8"))


async def _ensure_upload_actor_access(meta: dict[str, Any], current_user: User) -> None:
    project_id = uuid.UUID(str(meta["project_id"]))
    await require_project_access(project_id, current_user)
    if not current_user.is_superadmin and str(meta.get("user_id")) != str(current_user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Upload session belongs to another user")


@router.post("/upload/init", response_model=ChunkUploadInitResponse)
async def init_chunked_upload(
    payload: ChunkUploadInitRequest,
    current_user: User = Depends(get_current_user),
) -> ChunkUploadInitResponse:
    """Initialize a streaming 50GB-capable chunked upload session scoped to a project."""
    await require_project_access(payload.project_id, current_user)
    if not (
        current_user.is_superadmin
        or has_any_project_permission(current_user, "connections.manage")
        or has_any_project_permission(current_user, "connections.map")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing connection permissions")

    if payload.total_size_bytes > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File exceeds {settings.teliv_max_upload_gb} GB upload limit",
        )

    safe_name = _sanitize_upload_filename(payload.filename)
    upload_id = uuid.uuid4().hex
    root = ensure_upload_root().resolve()
    tmp_dir = (root / ".tmp" / upload_id).resolve()
    if not tmp_dir.is_relative_to(root):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid upload path")
    tmp_dir.mkdir(parents=True, exist_ok=True)

    meta = {
        "upload_id": upload_id,
        "project_id": str(payload.project_id),
        "user_id": str(current_user.id),
        "filename": safe_name,
        "total_size_bytes": int(payload.total_size_bytes),
        "total_chunks": int(payload.total_chunks),
        "chunk_size_bytes": _CHUNK_SIZE_BYTES,
    }
    (tmp_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return ChunkUploadInitResponse(
        upload_id=upload_id,
        filename=safe_name,
        chunk_size_bytes=_CHUNK_SIZE_BYTES,
    )


@router.post("/upload/chunk", response_model=ChunkUploadChunkResponse)
async def upload_file_chunk(
    upload_id: str = Form(...),
    chunk_index: int = Form(...),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
) -> ChunkUploadChunkResponse:
    """Stream a single binary chunk directly to disk in 1MB buffers without holding files in RAM."""
    tmp_dir, meta = _resolve_upload_session_dir(upload_id)
    await _ensure_upload_actor_access(meta, current_user)

    total_chunks = int(meta["total_chunks"])
    if chunk_index < 0 or chunk_index >= total_chunks:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="chunk_index out of range")

    chunk_path = (tmp_dir / f"chunk_{chunk_index:06d}.part").resolve()
    if not chunk_path.is_relative_to(tmp_dir):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid chunk path")

    max_bytes = settings.max_upload_bytes
    existing_other_bytes = sum(
        p.stat().st_size for p in tmp_dir.glob("chunk_*.part") if p.resolve() != chunk_path
    )
    bytes_written = 0
    with chunk_path.open("wb") as out_f:
        while True:
            buf = await file.read(_STREAM_BUF_BYTES)
            if not buf:
                break
            bytes_written += len(buf)
            if bytes_written > _CHUNK_SIZE_BYTES * 2 or (existing_other_bytes + bytes_written) > max_bytes:
                out_f.close()
                shutil.rmtree(tmp_dir, ignore_errors=True)
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="Uploaded bytes exceed allowed maximum upload limit",
                )
            out_f.write(buf)

    return ChunkUploadChunkResponse(
        upload_id=upload_id,
        chunk_index=chunk_index,
        bytes_written=bytes_written,
    )


def _assemble_chunks_sync(tmp_dir: Path, final_dest: Path, total_chunks: int) -> int:
    staging = (tmp_dir / "assembled.part").resolve()
    total_written = 0
    with staging.open("wb") as out_f:
        for idx in range(total_chunks):
            c_path = tmp_dir / f"chunk_{idx:06d}.part"
            if not c_path.exists():
                raise ValueError(f"Missing chunk {idx}")
            with c_path.open("rb") as in_f:
                shutil.copyfileobj(in_f, out_f, length=_STREAM_BUF_BYTES)
            total_written += c_path.stat().st_size
            c_path.unlink(missing_ok=True)
    final_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(staging), str(final_dest))
    shutil.rmtree(tmp_dir, ignore_errors=True)
    return total_written


@router.post("/upload/complete", response_model=ChunkUploadCompleteResponse)
async def complete_chunked_upload(
    payload: ChunkUploadCompleteRequest,
    current_user: User = Depends(get_current_user),
) -> ChunkUploadCompleteResponse:
    """Verify all chunks arrived, stream-assemble atomically, clean .tmp staging, and return final path."""
    tmp_dir, meta = _resolve_upload_session_dir(payload.upload_id)
    await _ensure_upload_actor_access(meta, current_user)

    total_chunks = int(meta["total_chunks"])
    missing = [idx for idx in range(total_chunks) if not (tmp_dir / f"chunk_{idx:06d}.part").exists()]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Upload incomplete: missing chunk(s) {missing[:5]}",
        )

    root = ensure_upload_root().resolve()
    project_id_str = str(meta["project_id"])
    safe_name = str(meta["filename"])
    stored_name = f"{payload.upload_id[:12]}_{safe_name}"
    final_dest = (root / project_id_str / stored_name).resolve()
    if not final_dest.is_relative_to(root):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid assembled destination path")

    size_bytes = await asyncio.to_thread(_assemble_chunks_sync, tmp_dir, final_dest, total_chunks)
    if size_bytes > settings.max_upload_bytes:
        final_dest.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Assembled file exceeds {settings.teliv_max_upload_gb} GB limit",
        )

    rel_path = f"{project_id_str}/{stored_name}"
    return ChunkUploadCompleteResponse(
        file_path=rel_path,
        filename=safe_name,
        size_bytes=size_bytes,
    )


@router.delete("/upload/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_chunked_upload(
    upload_id: str,
    current_user: User = Depends(get_current_user),
) -> None:
    """Clean up temporary staging chunks for a cancelled upload session."""
    tmp_dir, meta = _resolve_upload_session_dir(upload_id)
    await _ensure_upload_actor_access(meta, current_user)
    shutil.rmtree(tmp_dir, ignore_errors=True)


@router.get("/local-files", response_model=list[LocalFileItem])
async def list_allowed_local_files(
    project_id: uuid.UUID = Query(...),
    current_user: User = Depends(get_current_user),
) -> list[LocalFileItem]:
    """List readable dataset files inside TELIV_ALLOWED_DATA_DIRS and UPLOAD_ROOT for zero-copy selection."""
    await require_project_access(project_id, current_user)
    upload_root = ensure_upload_root().resolve()
    candidate_roots = list(dict.fromkeys([*(p.resolve() for p in settings.get_allowed_data_dirs()), upload_root]))
    excluded_dir_names = {".tmp", "duckdb_temp", "parquet", ".git", "__pycache__"}

    found: dict[Path, LocalFileItem] = {}
    for root in candidate_roots:
        if not root.exists() or not root.is_dir():
            continue
        for item in root.rglob("*"):
            if len(found) >= 500:
                break
            try:
                resolved = item.resolve()
                if not resolved.is_relative_to(root) or not resolved.is_file():
                    continue
                rel_parts = resolved.relative_to(root).parts[:-1]
                if any(part in excluded_dir_names or part.startswith(".") for part in rel_parts):
                    continue
                if resolved.suffix.lower() in (".db", ".sqlite", ".wal", ".lock", ".part"):
                    continue
                if resolved in found:
                    continue
                st = resolved.stat()
                found[resolved] = LocalFileItem(
                    file_path=str(resolved),
                    name=resolved.name,
                    size_bytes=st.st_size,
                    size_human=_format_size_human(st.st_size),
                    directory=str(resolved.parent),
                )
            except OSError:
                continue

    return sorted(found.values(), key=lambda f: (f.name.lower(), f.file_path))


@router.get("", response_model=list[ConnectionRead])
async def list_connections(
    project_id: uuid.UUID | None = Query(default=None),
    category: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ConnectionRead]:
    """List connections strictly scoped to project_id (or caller's projects)."""
    stmt = (
        select(Connection)
        .options(selectinload(Connection.project_mappings))
        .order_by(Connection.created_at.desc())
    )
    if category:
        stmt = stmt.where(Connection.category == category)

    if project_id is not None:
        await require_project_access(project_id, current_user)
        stmt = stmt.join(ProjectConnection, ProjectConnection.connection_id == Connection.id).where(
            ProjectConnection.project_id == project_id
        )
    elif not current_user.is_superadmin:
        if not (
            has_any_project_permission(current_user, "connections.manage")
            or has_any_project_permission(current_user, "connections.map")
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        caller_pids = [m.project_id for m in current_user.memberships]
        if not caller_pids:
            return []
        stmt = (
            stmt.join(ProjectConnection, ProjectConnection.connection_id == Connection.id)
            .where(ProjectConnection.project_id.in_(caller_pids))
            .distinct()
        )

    rows = (await db.scalars(stmt)).all()
    return [_serialize_connection(c) for c in rows]


@router.post("", response_model=ConnectionRead, status_code=status.HTTP_201_CREATED)
async def create_connection(
    payload: ConnectionCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConnectionRead:
    """Create a connection with AES-256-GCM encrypted credentials and optional project mappings."""
    if not current_user.is_superadmin and not has_any_project_permission(current_user, "connections.manage"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing connections.manage permission")

    meta = CONNECTOR_BY_TYPE.get(payload.connector_type)
    norm_category = _normalize_category(payload.category)
    if not meta or meta["category"] != norm_category:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported connector type or category")

    for pid in payload.project_ids:
        await require_project_access(pid, current_user)

    raw_name = (payload.name or "").strip()
    if norm_category == "files" and not raw_name:
        resolved_name = await _derive_unique_file_name(db, payload.config, payload.connector_type)
    else:
        if len(raw_name) < 2:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Connection name must be at least 2 characters",
            )
        dup = await db.scalar(select(Connection).where(Connection.name == raw_name))
        if dup:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Connection name already exists")
        resolved_name = raw_name

    clean_config, clean_secrets = _split_config_and_secrets(payload.config, payload.secrets)
    if norm_category == "files" and str(clean_config.get("file_path") or "").strip():
        try:
            check_path_confinement(str(clean_config["file_path"]))
        except PathSecurityError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    encrypted = encrypt_secret(json.dumps(clean_secrets)) if clean_secrets else ""

    conn = Connection(
        name=resolved_name,
        category=norm_category,
        connector_type=payload.connector_type,
        is_stub=bool(meta["is_stub"]),
        config=clean_config,
        encrypted_secrets=encrypted,
        secret_fields_set=sorted(clean_secrets.keys()),
        created_by=current_user.id,
    )
    db.add(conn)
    await db.flush()

    for pid in set(payload.project_ids):
        db.add(ProjectConnection(project_id=pid, connection_id=conn.id))

    await record_audit_event(
        db,
        action="CONNECTION_CREATED",
        resource_type="connection",
        resource_id=str(conn.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=payload.project_ids[0] if payload.project_ids else None,
        details={"name": conn.name, "connector_type": conn.connector_type, "category": conn.category},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()

    reloaded = await db.scalar(
        select(Connection).options(selectinload(Connection.project_mappings)).where(Connection.id == conn.id)
    )
    return _serialize_connection(reloaded)


@router.patch("/{connection_id}", response_model=ConnectionRead)
async def update_connection(
    connection_id: uuid.UUID,
    payload: ConnectionUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConnectionRead:
    """Update connection config, secrets (preserving existing when omitted), or project mappings."""
    if not current_user.is_superadmin and not has_any_project_permission(current_user, "connections.manage"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing connections.manage permission")

    conn = await db.scalar(
        select(Connection).options(selectinload(Connection.project_mappings)).where(Connection.id == connection_id)
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found")

    if not current_user.is_superadmin:
        caller_pids = {m.project_id for m in current_user.memberships}
        conn_pids = {m.project_id for m in conn.project_mappings}
        if not (caller_pids & conn_pids):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Connection is outside your project scope")

    if payload.name is not None:
        trimmed = payload.name.strip()
        if trimmed:
            conn.name = trimmed
        elif conn.category == "files" and payload.config is not None:
            conn.name = await _derive_unique_file_name(db, payload.config, conn.connector_type)

    merged_config, new_secrets = _split_config_and_secrets(
        payload.config if payload.config is not None else conn.config,
        payload.secrets or {},
    )
    if conn.category == "files" and payload.config is not None and str(merged_config.get("file_path") or "").strip():
        try:
            check_path_confinement(str(merged_config["file_path"]))
        except PathSecurityError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    if payload.config is not None:
        conn.config = merged_config

    if new_secrets:
        existing_secrets = _decrypt_secrets_map(conn)
        existing_secrets.update(new_secrets)
        conn.encrypted_secrets = encrypt_secret(json.dumps(existing_secrets))
        conn.secret_fields_set = sorted(existing_secrets.keys())

    if payload.project_ids is not None:
        for pid in payload.project_ids:
            await require_project_access(pid, current_user)
        await db.execute(delete(ProjectConnection).where(ProjectConnection.connection_id == conn.id))
        for pid in set(payload.project_ids):
            db.add(ProjectConnection(project_id=pid, connection_id=conn.id))

    await record_audit_event(
        db,
        action="CONNECTION_UPDATED",
        resource_type="connection",
        resource_id=str(conn.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=conn.project_mappings[0].project_id if conn.project_mappings else None,
        details={"name": conn.name, "connector_type": conn.connector_type},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()

    reloaded = await db.scalar(
        select(Connection).options(selectinload(Connection.project_mappings)).where(Connection.id == conn.id)
    )
    return _serialize_connection(reloaded)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(
    connection_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a connection."""
    if not current_user.is_superadmin and not has_any_project_permission(current_user, "connections.manage"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing connections.manage permission")

    conn = await db.scalar(
        select(Connection).options(selectinload(Connection.project_mappings)).where(Connection.id == connection_id)
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found")

    if not current_user.is_superadmin:
        caller_pids = {m.project_id for m in current_user.memberships}
        conn_pids = {m.project_id for m in conn.project_mappings}
        if not (caller_pids & conn_pids):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Connection is outside your project scope")

    first_pid = conn.project_mappings[0].project_id if conn.project_mappings else None
    await db.delete(conn)
    await record_audit_event(
        db,
        action="CONNECTION_DELETED",
        resource_type="connection",
        resource_id=str(connection_id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=first_pid,
        details={"name": conn.name, "connector_type": conn.connector_type},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()


@router.post("/test", response_model=ConnectionTestResponse)
async def test_unsaved_connection(
    payload: ConnectionTestRequest,
    current_user: User = Depends(get_current_user),
) -> ConnectionTestResponse:
    """Test an unsaved connection payload without persisting secrets."""
    clean_config, clean_secrets = _split_config_and_secrets(payload.config, payload.secrets)
    result = await run_connection_test(
        _normalize_category(payload.category), payload.connector_type, clean_config, clean_secrets
    )
    return ConnectionTestResponse(**result)


@router.post("/{connection_id}/test", response_model=ConnectionTestResponse)
async def test_saved_connection(
    connection_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConnectionTestResponse:
    """Decrypt stored credentials in-memory, run connectivity test, and record scrubbed result."""
    conn = await db.scalar(
        select(Connection).options(selectinload(Connection.project_mappings)).where(Connection.id == connection_id)
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found")

    if not current_user.is_superadmin:
        caller_pids = {m.project_id for m in current_user.memberships}
        conn_pids = {m.project_id for m in conn.project_mappings}
        if not (caller_pids & conn_pids):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Connection is outside your project scope")

    secrets = _decrypt_secrets_map(conn)
    result = await run_connection_test(conn.category, conn.connector_type, conn.config or {}, secrets)

    conn.last_tested_at = datetime.now(timezone.utc)
    conn.last_test_status = "stub" if result.get("is_stub") else ("passed" if result["success"] else "failed")
    conn.last_test_message = scrub_secrets(str(result.get("message", "")))[:450]

    await record_audit_event(
        db,
        action="CONNECTION_TESTED",
        resource_type="connection",
        resource_id=str(conn.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=conn.project_mappings[0].project_id if conn.project_mappings else None,
        details={"name": conn.name, "status": conn.last_test_status},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    return ConnectionTestResponse(**result)


@router.get("/{connection_id}/inspect", response_model=ConnectionTestResponse)
async def inspect_connection_schema(
    connection_id: uuid.UUID,
    project_id: uuid.UUID = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConnectionTestResponse:
    """Introspect schemas, tables/sheets, and columns for a connection mapped to project_id."""
    await require_project_access(project_id, current_user)
    conn = await db.scalar(
        select(Connection).options(selectinload(Connection.project_mappings)).where(Connection.id == connection_id)
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found")

    mapped_pids = {m.project_id for m in conn.project_mappings}
    if project_id not in mapped_pids and not current_user.is_superadmin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Connection is not mapped to this project")

    secrets = _decrypt_secrets_map(conn)
    try:
        result = await run_connection_test(conn.category, conn.connector_type, conn.config or {}, secrets)
    except PathSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return ConnectionTestResponse(**result)


async def _get_project_mapped_connection(
    db: AsyncSession,
    connection_id: uuid.UUID,
    project_id: uuid.UUID,
    current_user: User,
) -> Connection:
    await require_project_access(project_id, current_user)
    conn = await db.scalar(
        select(Connection).options(selectinload(Connection.project_mappings)).where(Connection.id == connection_id)
    )
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found")
    mapped_pids = {m.project_id for m in conn.project_mappings}
    if project_id not in mapped_pids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Connection is not mapped to this project")
    return conn


@router.get("/{connection_id}/schemas", response_model=list[str])
async def list_connection_schemas(
    connection_id: uuid.UUID,
    project_id: uuid.UUID = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[str]:
    conn = await _get_project_mapped_connection(db, connection_id, project_id, current_user)
    secrets = _decrypt_secrets_map(conn)
    try:
        return discover_schemas(conn.category, conn.connector_type, conn.config or {}, secrets)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/{connection_id}/tables", response_model=list[str])
async def list_connection_tables(
    connection_id: uuid.UUID,
    project_id: uuid.UUID = Query(...),
    schema: str = Query(default=""),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[str]:
    conn = await _get_project_mapped_connection(db, connection_id, project_id, current_user)
    secrets = _decrypt_secrets_map(conn)
    try:
        return discover_tables(conn.category, conn.connector_type, conn.config or {}, secrets, schema=schema)
    except PathSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/{connection_id}/columns", response_model=ConnectionColumnsResponse)
async def list_connection_columns(
    connection_id: uuid.UUID,
    project_id: uuid.UUID = Query(...),
    schema: str = Query(default=""),
    table: str = Query(default=""),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConnectionColumnsResponse:
    conn = await _get_project_mapped_connection(db, connection_id, project_id, current_user)
    secrets = _decrypt_secrets_map(conn)
    try:
        result = discover_columns(conn.category, conn.connector_type, conn.config or {}, secrets, schema=schema, table=table)
        return ConnectionColumnsResponse(**result)
    except PathSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/{connection_id}/verify-ticket", response_model=TicketVerifyResponse)
async def verify_connection_ticket(
    connection_id: uuid.UUID,
    payload: TicketVerifyRequest,
    project_id: uuid.UUID = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TicketVerifyResponse:
    conn = await _get_project_mapped_connection(db, connection_id, project_id, current_user)
    secrets = _decrypt_secrets_map(conn)
    try:
        result = await verify_alm_ticket(conn.connector_type, conn.config or {}, secrets, payload.ticket_id)
        return TicketVerifyResponse(**result)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

