"""Conversations and messages: one conversation per client/case shared by text, voice notes and live voice."""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.events import bus
from app.security.masking import mask_aadhaar_deep, mask_aadhaar_text
from app.store.entities import Conversation, Message


def public_message(m: Message) -> dict[str, Any]:
    return {"id": m.id, "seq": m.seq, "role": m.role, "modality": m.modality, "text": m.text,
            "cards": list(m.cards or []), "created_at": m.created_at.isoformat() if m.created_at else None}


def public_conversation(c: Conversation) -> dict[str, Any]:
    return {"id": c.id, "client_id": c.client_id, "case_id": c.case_id,
            "created_at": c.created_at.isoformat() if c.created_at else None}


class ConversationService:
    def __init__(self, repo: Any) -> None:
        self.repo = repo

    async def create(self, user_id: str, client_id: str | None, case_id: str | None) -> Conversation:
        conv = Conversation(user_id=user_id, client_id=client_id, case_id=case_id, state={})
        async with self.repo.sessions() as s:
            s.add(conv)
            await s.commit()
        return conv

    async def get(self, conv_id: str) -> Conversation | None:
        async with self.repo.sessions() as s:
            return await s.get(Conversation, conv_id)

    async def list(self, client_id: str) -> list[Conversation]:
        async with self.repo.sessions() as s:
            rows = await s.execute(select(Conversation).where(Conversation.client_id == client_id)
                                   .order_by(Conversation.created_at.desc()))
            return list(rows.scalars())

    async def for_case(self, case_id: str) -> list[Conversation]:
        async with self.repo.sessions() as s:
            return list((await s.execute(select(Conversation).where(Conversation.case_id == case_id))).scalars())

    async def update(self, conv_id: str, **fields: Any) -> Conversation:
        async with self.repo.sessions() as s:
            conv = await s.get(Conversation, conv_id)
            for k, v in fields.items():
                setattr(conv, k, v)
            await s.commit()
            return conv

    async def messages(self, conv_id: str, after_seq: int = 0, limit: int = 500) -> list[Message]:
        async with self.repo.sessions() as s:
            rows = await s.execute(select(Message).where(Message.conversation_id == conv_id, Message.seq > after_seq)
                                   .order_by(Message.seq).limit(limit))
            return list(rows.scalars())

    async def recent(self, conv_id: str, n: int) -> list[Message]:
        async with self.repo.sessions() as s:
            rows = await s.execute(select(Message).where(Message.conversation_id == conv_id)
                                   .order_by(Message.seq.desc()).limit(n))
            return list(reversed(list(rows.scalars())))

    async def by_key(self, conv_id: str, key: str) -> tuple[Message | None, Message | None]:
        """(user message, its assistant reply) for an idempotency key already seen."""
        async with self.repo.sessions() as s:
            user = (await s.execute(select(Message).where(Message.conversation_id == conv_id,
                                                          Message.idempotency_key == key))).scalar()
            if user is None:
                return None, None
            reply = (await s.execute(select(Message).where(Message.conversation_id == conv_id,
                                                           Message.reply_to == user.id))).scalar()
            return user, reply

    async def add(self, conv_id: str, role: str, text: str, *, modality: str = "text",
                  cards: list[dict[str, Any]] | None = None, tool_data: list[dict[str, Any]] | None = None,
                  user_id: str | None = None, idempotency_key: str | None = None, audio_uri: str | None = None,
                  reply_to: str | None = None) -> Message:
        # SECURITY.md: Aadhaar numbers are masked before anything is persisted (typed text, voice-note and live
        # transcripts, WhatsApp texts, cards and tool logs alike); the assistant only ever sees the masked text.
        text = mask_aadhaar_text(text or "")
        cards = mask_aadhaar_deep(cards) if cards else cards
        tool_data = mask_aadhaar_deep(tool_data) if tool_data else tool_data
        for _ in range(5):  # seq is per conversation; retry if two writers race for the same number
            async with self.repo.sessions() as s:
                seq = ((await s.execute(select(func.max(Message.seq)).where(
                    Message.conversation_id == conv_id))).scalar() or 0) + 1
                msg = Message(conversation_id=conv_id, seq=seq, role=role, text=text, modality=modality,
                              cards=cards or [], tool_data=tool_data or [], user_id=user_id,
                              idempotency_key=idempotency_key, audio_uri=audio_uri, reply_to=reply_to)
                s.add(msg)
                try:
                    await s.commit()
                except IntegrityError:
                    await s.rollback()
                    if idempotency_key:
                        existing, _ = await self.by_key(conv_id, idempotency_key)
                        if existing is not None:
                            return existing
                    continue
            bus.publish(f"conversation:{conv_id}", "message", public_message(msg))
            return msg
        raise RuntimeError("could not store the message")
