# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import scrub_secrets
from app.models.audit_log import AuditLog


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        return scrub_secrets(value)
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            lowered = k.lower()
            if any(tok in lowered for tok in ("password", "secret", "token", "private_key", "api_key")):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = _scrub_value(v)
        return sanitized
    if isinstance(value, list):
        return [_scrub_value(item) for item in value]
    return value


async def record_audit_event(
    db: AsyncSession,
    *,
    action: str,
    resource_type: str,
    resource_id: str = "",
    user_id: uuid.UUID | None = None,
    actor_email: str = "",
    project_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
    ip_address: str = "",
) -> AuditLog:
    """Persist a sanitized audit event into the metadata store."""
    safe_details = _scrub_value(details or {})
    entry = AuditLog(
        project_id=project_id,
        user_id=user_id,
        actor_email=actor_email,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        details=safe_details,
        ip_address=ip_address,
    )
    db.add(entry)
    await db.flush()
    return entry
