# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import asyncio
import html
import json
import logging
import re
import smtplib
import uuid
from email.message import EmailMessage
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.formatters import format_duration_ms
from app.core.security import decrypt_secret, scrub_secrets
from app.models.connection import Connection, ProjectConnection

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_MAIL_OUTBOX: list[dict[str, Any]] = []
_MAX_OUTBOX = 200


def sanitize_email_addresses(raw_emails: list[str] | None) -> tuple[list[str], list[str]]:
    """Validate recipient emails and reject header-injection attempts."""
    valid: list[str] = []
    rejected: list[str] = []
    seen: set[str] = set()

    for raw in raw_emails or []:
        candidate = str(raw).strip()
        if not candidate:
            continue
        if any(ch in candidate for ch in ("\r", "\n", "\x00", ",", ";")) or not _EMAIL_RE.match(candidate):
            rejected.append(candidate)
            continue
        lowered = candidate.lower()
        if lowered not in seen:
            seen.add(lowered)
            valid.append(candidate)
    return valid, rejected


def get_outbox() -> list[dict[str, Any]]:
    """Return captured mock outbox emails (used when SMTP_HOST is not configured or Mock Mode enabled)."""
    return list(_MAIL_OUTBOX)


def clear_outbox() -> None:
    """Clear the in-memory mock email outbox."""
    _MAIL_OUTBOX.clear()


def _validate_smtp_params(config: dict[str, Any]) -> tuple[str, int, str]:
    host = str(config.get("smtp_host") or "").strip()
    if not host or any(ch in host for ch in ("\r", "\n", " ", "\t")):
        raise ValueError("Invalid SMTP Host")
    try:
        port = int(config.get("smtp_port") or 587)
    except (TypeError, ValueError) as exc:
        raise ValueError("SMTP Port must be an integer") from exc
    if port < 1 or port > 65535:
        raise ValueError("SMTP Port must be between 1 and 65535")

    raw_from = str(config.get("smtp_from") or settings.smtp_from or "teliv@localhost")
    valid_from, rejected_from = sanitize_email_addresses([raw_from])
    if rejected_from or not valid_from:
        raise ValueError("Invalid From Email address")
    return host, port, valid_from[0]


def _smtp_connect_and_optionally_send(
    *,
    host: str,
    port: int,
    user: str,
    password: str,
    use_tls: bool,
    msg: EmailMessage | None = None,
) -> None:
    with smtplib.SMTP(host, port, timeout=10) as client:
        if use_tls:
            client.starttls()
        if user and password:
            client.login(user, password)
        if msg is not None:
            client.send_message(msg)


async def test_smtp_settings(config: dict[str, Any], secrets: dict[str, Any]) -> dict[str, Any]:
    """Validate and optionally connect to an email_smtp connection with strict header/secret safety."""
    try:
        host, port, _from_email = _validate_smtp_params(config)
    except ValueError as exc:
        return {"success": False, "is_stub": False, "simulated": False, "message": str(exc)}

    if bool(config.get("mock_mode", True)):
        return {
            "success": True,
            "is_stub": False,
            "simulated": True,
            "message": "SMTP configuration verified (Mock Mode)",
            "available_tables": [],
            "columns": [],
            "sample_rows": [],
        }

    user = str(config.get("smtp_user") or "").strip()
    password = str(secrets.get("smtp_password") or secrets.get("password") or "")
    use_tls = bool(config.get("smtp_tls", True))

    try:
        await asyncio.to_thread(
            _smtp_connect_and_optionally_send,
            host=host,
            port=port,
            user=user,
            password=password,
            use_tls=use_tls,
            msg=None,
        )
        return {
            "success": True,
            "is_stub": False,
            "simulated": False,
            "message": f"SMTP connection verified ({host}:{port}).",
            "available_tables": [],
            "columns": [],
            "sample_rows": [],
        }
    except Exception as exc:
        safe_err = scrub_secrets(str(exc))[:350] or "SMTP connection failed"
        return {
            "success": False,
            "is_stub": False,
            "simulated": False,
            "message": safe_err,
            "available_tables": [],
            "columns": [],
            "sample_rows": [],
        }


async def resolve_project_smtp_config(db: AsyncSession, project_id: uuid.UUID) -> dict[str, Any] | None:
    """Look up the active Project's mapped email_smtp connection and decrypt credentials in-memory."""
    conn = await db.scalar(
        select(Connection)
        .join(ProjectConnection, ProjectConnection.connection_id == Connection.id)
        .where(
            ProjectConnection.project_id == project_id,
            Connection.connector_type == "email_smtp",
        )
        .order_by(Connection.updated_at.desc(), Connection.created_at.desc())
    )
    if not conn:
        return None
    cfg = dict(conn.config or {})
    secrets: dict[str, Any] = {}
    if conn.encrypted_secrets:
        secrets = json.loads(decrypt_secret(conn.encrypted_secrets))
    return {
        "connection_name": conn.name,
        "smtp_host": str(cfg.get("smtp_host") or "").strip(),
        "smtp_port": int(cfg.get("smtp_port") or 587),
        "smtp_from": str(cfg.get("smtp_from") or settings.smtp_from or "teliv@localhost").strip(),
        "smtp_user": str(cfg.get("smtp_user") or "").strip(),
        "smtp_password": str(secrets.get("smtp_password") or secrets.get("password") or ""),
        "smtp_tls": bool(cfg.get("smtp_tls", True)),
        "mock_mode": bool(cfg.get("mock_mode", True)),
    }


def _build_email_message(
    *,
    recipients: list[str],
    subject: str,
    sender_email: str,
    title: str,
    kind: str,
    status_label: str,
    accuracy_pct: float | None,
    summary_rows: list[tuple[str, str]],
    duration_ms: int | None = None,
    attachment_name: str | None = None,
    attachment_bytes: bytes | None = None,
) -> tuple[EmailMessage, str, str]:
    safe_subject = re.sub(r"[\r\n]+", " ", scrub_secrets(subject)).strip()[:240]
    safe_sender = re.sub(r"[\r\n]+", "", sender_email or "teliv@localhost").strip() or "teliv@localhost"

    rows_to_render = list(summary_rows)
    if duration_ms is not None and not any(k.lower().startswith("duration") for k, _ in rows_to_render):
        rows_to_render.append(("Duration", format_duration_ms(duration_ms)))

    acc_str = f"{accuracy_pct:.2f}%" if accuracy_pct is not None else "N/A"
    text_lines = [
        f"Teliv {kind} Execution Report",
        f"Name: {title}",
        f"Status: {status_label}",
        f"Match Accuracy: {acc_str}",
        "",
        "Summary:",
        *[f"- {k}: {v}" for k, v in rows_to_render],
    ]
    text_body = "\n".join(text_lines)

    html_rows = "".join(
        f"<tr><td style='padding:6px 12px;border-bottom:1px solid #1e293b;color:#94a3b8'>{html.escape(k)}</td>"
        f"<td style='padding:6px 12px;border-bottom:1px solid #1e293b;color:#f8fafc;font-weight:600'>{html.escape(v)}</td></tr>"
        for k, v in rows_to_render
    )
    badge_color = "#10b981" if status_label == "PASS" else "#f43f5e"
    html_body = (
        "<html><body style='background:#070917;color:#f8fafc;font-family:Arial,sans-serif;padding:24px'>"
        "<div style='max-width:600px;margin:0 auto;background:#0f172a;border:1px solid #334155;border-radius:16px;padding:24px'>"
        f"<h2 style='margin:0 0 8px 0;color:#ffffff'>Teliv {html.escape(kind)} Report</h2>"
        f"<p style='margin:0 0 16px 0;color:#cbd5e1'>{html.escape(title)}</p>"
        f"<div style='display:inline-block;padding:6px 12px;border-radius:999px;background:{badge_color};color:#ffffff;font-weight:bold;font-size:12px'>"
        f"Status: {html.escape(status_label)} | Accuracy: {html.escape(acc_str)}</div>"
        "<table style='width:100%;border-collapse:collapse;margin-top:16px;font-size:13px'>"
        f"{html_rows}</table>"
        "</div></body></html>"
    )

    msg = EmailMessage()
    msg["From"] = safe_sender
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = safe_subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    if attachment_bytes and attachment_name:
        safe_att_name = re.sub(r"[^A-Za-z0-9._\-]", "_", attachment_name)
        msg.add_attachment(attachment_bytes, maintype="application", subtype="pdf", filename=safe_att_name)

    return msg, safe_subject, text_body


async def send_run_notification_email(
    *,
    recipients: list[str],
    title: str,
    kind: str,
    status_label: str,
    accuracy_pct: float | None,
    summary_rows: list[tuple[str, str]],
    duration_ms: int | None = None,
    attachment_name: str | None = None,
    attachment_bytes: bytes | None = None,
    smtp_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Send completion email via Project SMTP, .env fallback, or Safe Outbox Mock Mode."""
    valid, rejected = sanitize_email_addresses(recipients)
    if not valid:
        return {"delivered": False, "mode": "skipped", "to": [], "rejected": rejected, "subject": ""}

    if smtp_config is not None:
        use_mock = bool(smtp_config.get("mock_mode", False)) or not str(smtp_config.get("smtp_host") or "").strip()
        host = str(smtp_config.get("smtp_host") or "").strip()
        port = int(smtp_config.get("smtp_port") or 587)
        user = str(smtp_config.get("smtp_user") or "").strip()
        password = str(smtp_config.get("smtp_password") or "")
        use_tls = bool(smtp_config.get("smtp_tls", True))
        sender_email = str(smtp_config.get("smtp_from") or settings.smtp_from or "teliv@localhost").strip()
    else:
        host = (settings.smtp_host or "").strip()
        use_mock = not bool(host)
        port = int(settings.smtp_port)
        user = settings.smtp_user or ""
        password = settings.smtp_password or ""
        use_tls = bool(settings.smtp_tls)
        sender_email = settings.smtp_from or "teliv@localhost"

    subject = f"[Teliv] {kind} '{title}' — {status_label}"
    msg, safe_subject, text_body = _build_email_message(
        recipients=valid,
        subject=subject,
        sender_email=sender_email,
        title=title,
        kind=kind,
        status_label=status_label,
        accuracy_pct=accuracy_pct,
        summary_rows=summary_rows,
        duration_ms=duration_ms,
        attachment_name=attachment_name,
        attachment_bytes=attachment_bytes,
    )

    if use_mock:
        entry = {
            "to": valid,
            "from": sender_email,
            "rejected": rejected,
            "subject": safe_subject,
            "status": status_label,
            "kind": kind,
            "has_attachment": bool(attachment_bytes),
            "text_preview": text_body[:500],
        }
        _MAIL_OUTBOX.append(entry)
        if len(_MAIL_OUTBOX) > _MAX_OUTBOX:
            del _MAIL_OUTBOX[0]
        return {"delivered": True, "mode": "outbox_mock", **entry}

    try:
        await asyncio.to_thread(
            _smtp_connect_and_optionally_send,
            host=host,
            port=port,
            user=user,
            password=password,
            use_tls=use_tls,
            msg=msg,
        )
        return {
            "delivered": True,
            "mode": "smtp",
            "to": valid,
            "rejected": rejected,
            "subject": safe_subject,
            "has_attachment": bool(attachment_bytes),
        }
    except Exception as exc:
        safe_err = scrub_secrets(str(exc))[:300]
        logger.warning("Email notification delivery failed safely: %s", safe_err)
        return {
            "delivered": False,
            "mode": "smtp",
            "to": valid,
            "rejected": rejected,
            "subject": safe_subject,
            "error": safe_err,
        }
