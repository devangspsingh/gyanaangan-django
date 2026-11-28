import logging
from datetime import timedelta
from typing import Any, Dict, Optional
from django.utils import timezone

from .models import MCPAuditLog

logger = logging.getLogger(__name__)


def _sanitize_value(val: Any, max_len: int = 800) -> Any:
    """Truncates very long strings (like full HTML bodies) so audit rows stay compact and readable."""
    if isinstance(val, str):
        if len(val) > max_len:
            return f"{val[:max_len]}... [truncated, total {len(val)} chars]"
        return val
    if isinstance(val, dict):
        return {k: _sanitize_value(v, max_len=max_len) for k, v in val.items()}
    if isinstance(val, list):
        return [_sanitize_value(v, max_len=max_len) for v in val[:50]]
    return val


def _extract_entity_fields(result: Optional[Dict[str, Any]], fallback_id: str = "") -> Dict[str, str]:
    if not isinstance(result, dict):
        return {"entity_id": str(fallback_id or ""), "entity_slug": "", "entity_name": ""}
    return {
        "entity_id": str(result.get("id") or fallback_id or ""),
        "entity_slug": str(result.get("slug") or ""),
        "entity_name": str(result.get("name") or result.get("title") or "")[:255],
    }


def log_mcp_action(
    tool_name: str,
    action: str,
    entity_type: str,
    arguments: Optional[Dict[str, Any]] = None,
    result: Optional[Dict[str, Any]] = None,
    before_snapshot: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
    fallback_identifier: str = "",
    summary: str = "",
) -> None:
    """
    Safely records an MCP mutation in MCPAuditLog.
    Never raises — audit failures are logged as warnings so they don't break tool execution.
    """
    try:
        is_error = bool(error) or (isinstance(result, dict) and "error" in result)
        err_msg = str(error or (result.get("error") if isinstance(result, dict) else "") or "")
        entity_info = _extract_entity_fields(result, fallback_id=fallback_identifier)

        if not entity_info["entity_slug"] and isinstance(before_snapshot, dict):
            entity_info["entity_slug"] = str(before_snapshot.get("slug") or "")
        if not entity_info["entity_name"] and isinstance(before_snapshot, dict):
            entity_info["entity_name"] = str(
                before_snapshot.get("name") or before_snapshot.get("title") or ""
            )[:255]
        if not entity_info["entity_id"] and isinstance(before_snapshot, dict):
            entity_info["entity_id"] = str(before_snapshot.get("id") or "")

        changed_keys = [
            k for k, v in (arguments or {}).items()
            if v is not None and k not in ("identifier", "confirm")
        ]
        if not summary:
            if is_error:
                summary = f"{tool_name} failed: {err_msg[:200]}"
            else:
                target = entity_info["entity_slug"] or entity_info["entity_name"] or entity_info["entity_id"] or "item"
                fields_note = f" (fields: {', '.join(changed_keys)})" if changed_keys else ""
                summary = f"{action.capitalize()} {entity_type} '{target}'{fields_note}"

        after_snap = None
        if not is_error and isinstance(result, dict):
            after_snap = _sanitize_value(
                {
                    k: result.get(k)
                    for k in (
                        "id",
                        "name",
                        "title",
                        "slug",
                        "status",
                        "resource_type",
                        "privacy",
                        "category",
                        "subject",
                        "url",
                        "word_count",
                    )
                    if k in result
                }
            )

        MCPAuditLog.objects.create(
            tool_name=tool_name,
            action=action,
            entity_type=entity_type,
            entity_id=entity_info["entity_id"][:100],
            entity_slug=entity_info["entity_slug"][:255],
            entity_name=entity_info["entity_name"][:255],
            status="error" if is_error else "success",
            summary=summary,
            arguments=_sanitize_value(arguments or {}),
            before_snapshot=_sanitize_value(before_snapshot) if before_snapshot else None,
            after_snapshot=after_snap,
            error_message=err_msg,
        )
    except Exception as exc:
        logger.warning("Failed to write MCPAuditLog for %s: %s", tool_name, exc)


def list_audit_logs(
    entity_type: Optional[str] = None,
    action: Optional[str] = None,
    tool_name: Optional[str] = None,
    status: Optional[str] = None,
    days_ago: Optional[int] = None,
    limit: int = 25,
    offset: int = 0,
) -> Dict[str, Any]:
    """Query recent MCP audit logs for inspection."""
    qs = MCPAuditLog.objects.all()
    if entity_type:
        qs = qs.filter(entity_type__iexact=entity_type.strip())
    if action:
        qs = qs.filter(action__iexact=action.strip())
    if tool_name:
        qs = qs.filter(tool_name__iexact=tool_name.strip())
    if status:
        qs = qs.filter(status__iexact=status.strip())
    if days_ago is not None and days_ago > 0:
        qs = qs.filter(created_at__gte=timezone.now() - timedelta(days=days_ago))

    total = qs.count()
    limit = min(max(1, limit), 100)
    offset = max(0, offset)
    rows = list(qs[offset:offset + limit])

    return {
        "total_matching_logs": total,
        "offset": offset,
        "limit": limit,
        "returned_count": len(rows),
        "logs": [
            {
                "id": row.id,
                "created_at": row.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                "tool_name": row.tool_name,
                "action": row.action,
                "entity_type": row.entity_type,
                "entity_id": row.entity_id,
                "entity_slug": row.entity_slug,
                "entity_name": row.entity_name,
                "status": row.status,
                "summary": row.summary,
                "error_message": row.error_message or None,
            }
            for row in rows
        ],
    }
