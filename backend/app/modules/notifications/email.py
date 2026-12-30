"""Envio de e-mail por API HTTP (Resend).

Por quê API e não SMTP: o plano gratuito do Render bloqueia as portas SMTP de saída (25, 465 e 587);
HTTPS (443) funciona. Sem RESEND_API_KEY nada é enviado: a mensagem só vai para o log.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"


class EmailError(Exception):
    pass


@dataclass
class Message:
    to: str
    subject: str
    text: str


def is_configured() -> bool:
    return bool(os.environ.get("RESEND_API_KEY", "").strip())


def sender() -> str:
    return os.environ.get("EMAIL_FROM", "Ausculta <onboarding@resend.dev>")


async def send(msg: Message) -> None:
    """Envia a mensagem. Levanta EmailError em falha. Sem chave configurada, só registra no log."""
    key = os.environ.get("RESEND_API_KEY", "").strip()
    if not key:
        log.info("[email] (sem RESEND_API_KEY, não enviado) para=%s assunto=%r", msg.to, msg.subject)
        return
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                RESEND_URL,
                headers={"Authorization": f"Bearer {key}"},
                json={"from": sender(), "to": [msg.to], "subject": msg.subject, "text": msg.text},
            )
    except httpx.HTTPError as exc:
        raise EmailError(f"{exc.__class__.__name__}: {exc}") from exc
    if resp.status_code >= 300:
        raise EmailError(f"HTTP {resp.status_code}: {resp.text[:300]}")
