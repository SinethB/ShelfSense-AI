from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.ai import assistant
from app.api.deps import DB, CurrentTenant, rate_limited
from app.core.errors import NotFound
from app.models import AssistantConversation, AssistantMessage, Business, Notification
from app.schemas.core import ChatIn, ChatOut, NotificationOut

router = APIRouter(tags=["assistant & notifications"])


@router.post(
    "/assistant/chat", response_model=ChatOut, dependencies=[Depends(rate_limited("assistant", "rate_limit_assistant_per_minute", 60))]
)
def chat(body: ChatIn, db: DB, tenant: CurrentTenant) -> ChatOut:
    if body.conversation_id:
        conv = db.get(AssistantConversation, body.conversation_id)
        if not conv or conv.business_id != tenant.business_id or conv.user_id != tenant.user_id:
            raise NotFound("Conversation not found")
    else:
        conv = AssistantConversation(business_id=tenant.business_id, user_id=tenant.user_id, title=body.message[:120])
        db.add(conv)
        db.flush()
    currency = db.get(Business, tenant.business_id).base_currency
    result = assistant.answer(db, tenant.business_id, body.message, currency)
    db.add_all(
        [
            AssistantMessage(business_id=tenant.business_id, conversation_id=conv.id, role="user", content=body.message),
            AssistantMessage(
                business_id=tenant.business_id,
                conversation_id=conv.id,
                role="assistant",
                content=result.answer,
                intent=result.intent,
                evidence={"items": result.evidence, "generated_by": result.generated_by},
            ),
        ]
    )
    return ChatOut(
        conversation_id=conv.id,
        answer=result.answer,
        intent=result.intent,
        evidence=result.evidence,
        generated_by=result.generated_by,
        suggestions=result.suggestions,
    )  # type: ignore[arg-type]


@router.get("/assistant/suggestions", response_model=list[str])
def suggestions(tenant: CurrentTenant) -> list[str]:
    return assistant.SUGGESTIONS


@router.get("/notifications", response_model=list[NotificationOut])
def notifications(
    db: DB, tenant: CurrentTenant, unread_only: bool = False, limit: Annotated[int, Query(ge=1, le=100)] = 30
) -> list[NotificationOut]:
    stmt = select(Notification).where(
        Notification.business_id == tenant.business_id, (Notification.user_id.is_(None)) | (Notification.user_id == tenant.user_id)
    )
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    return [NotificationOut.model_validate(n) for n in db.scalars(stmt.order_by(Notification.created_at.desc()).limit(limit))]


@router.post("/notifications/{notification_id}/read", status_code=204)
def mark_read(notification_id: uuid.UUID, db: DB, tenant: CurrentTenant) -> None:
    n = db.get(Notification, notification_id)
    if not n or n.business_id != tenant.business_id:
        raise NotFound("Notification not found")
    n.read_at = datetime.now(UTC)
