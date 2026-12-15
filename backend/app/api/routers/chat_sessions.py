from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
import uuid
from datetime import datetime
from pydantic import BaseModel

from app.db.database import get_db
from app.models.user import User
from app.models.chat import ChatSession, Message
from app.models.repository import Repository
from app.api.dependencies import get_current_user

router = APIRouter(prefix="/chat-sessions", tags=["chat_sessions"])


class ChatSessionWithRepoResponse(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    repository_name: str
    title: str
    created_at: datetime
    last_message_preview: str | None = None

    class Config:
        from_attributes = True


@router.get("", response_model=List[ChatSessionWithRepoResponse])
async def list_all_chat_sessions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    latest_msg_subq = (
        select(
            Message.chat_session_id,
            Message.content,
            func.row_number().over(
                partition_by=Message.chat_session_id,
                order_by=Message.created_at.desc(),
            ).label("rn"),
        )
        .join(ChatSession, ChatSession.id == Message.chat_session_id)
        .where(ChatSession.user_id == current_user.id)
        .subquery()
    )

    stmt = (
        select(ChatSession, Repository.name, latest_msg_subq.c.content)
        .join(
            Repository,
            (ChatSession.repository_id == Repository.id) & (Repository.user_id == current_user.id),
        )
        .outerjoin(
            latest_msg_subq,
            (latest_msg_subq.c.chat_session_id == ChatSession.id) & (latest_msg_subq.c.rn == 1),
        )
        .where(ChatSession.user_id == current_user.id)
        .order_by(ChatSession.created_at.desc())
    )

    result = await db.execute(stmt)
    rows = result.all()

    response_data = []
    for session, repo_name, last_msg in rows:
        preview = None
        if last_msg:
            preview = last_msg[:100] + "..." if len(last_msg) > 100 else last_msg

        response_data.append(
            ChatSessionWithRepoResponse(
                id=session.id,
                repository_id=session.repository_id,
                repository_name=repo_name,
                title=session.title,
                created_at=session.created_at,
                last_message_preview=preview,
            )
        )

    return response_data
