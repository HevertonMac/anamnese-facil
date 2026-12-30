"""Notificações por e-mail: sem envio real (provedor sempre substituído), sem duplicar, sem travar a tarefa."""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.notifications import email, service
from conftest import anonymous

pytestmark = pytest.mark.asyncio
NOW = datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _sem_rede(monkeypatch):
    """Garantia: nenhum teste deste arquivo abre conexão HTTP de verdade."""
    def boom(*a, **k):
        raise AssertionError("tentou abrir conexão HTTP real")
    # só o módulo de e-mail é isolado (o cliente de teste da API também usa httpx)
    monkeypatch.setattr(email, "httpx", SimpleNamespace(AsyncClient=boom, HTTPError=httpx.HTTPError))
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("APP_BASE_URL", raising=False)


def _user(status="active"):
    return MagicMock(id=uuid.uuid4(), email="ana@exemplo.com", full_name="Ana Souza", status=status)


def _task(due=None):
    return MagicMock(id=uuid.uuid4(), title="Anamnese do caso 1", due_at=due)


def _turma():
    return MagicMock(period="2026.3", name="Clínica")


def _res(one=None, rows=None):
    r = MagicMock()
    r.scalar_one_or_none.return_value = one
    r.all.return_value = rows or []
    return r


# ── provedor ─────────────────────────────────────────────

async def test_sem_chave_so_registra_no_log(caplog):
    caplog.set_level("INFO")
    await email.send(email.Message(to="a@b.com", subject="x", text="y"))  # _sem_rede explodiria se enviasse
    assert "não enviado" in caplog.text


async def test_com_chave_falha_do_provedor_vira_email_error(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_fake")

    class FakeClient:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): ...
        async def post(self, url, **kw):
            assert url == email.RESEND_URL and kw["headers"]["Authorization"] == "Bearer re_fake"
            return MagicMock(status_code=422, text="domínio não verificado")
    monkeypatch.setattr(email, "httpx", SimpleNamespace(AsyncClient=FakeClient, HTTPError=httpx.HTTPError))
    with pytest.raises(email.EmailError):
        await email.send(email.Message(to="a@b.com", subject="x", text="y"))


# ── mensagens ────────────────────────────────────────────

def test_mensagem_de_tarefa_com_prazo_e_link(monkeypatch):
    monkeypatch.setenv("APP_BASE_URL", "https://app.exemplo.com/")
    aid = uuid.uuid4()
    m = service.build_message(service.TASK_ASSIGNED, _user(), _task(NOW), _turma(), aid)
    assert m.to == "ana@exemplo.com" and "Anamnese do caso 1" in m.subject
    assert "30/12/2026 às 12:00" in m.text  # 15:00 UTC = 12:00 em Brasília
    assert f"https://app.exemplo.com/tarefas/{aid}" in m.text
    assert "Olá, Ana!" in m.text


def test_mensagem_de_lembrete():
    m = service.build_message(service.DEADLINE_REMINDER, _user(), _task(NOW), _turma(), uuid.uuid4())
    assert "24 h" in m.subject and "ainda não foi submetida" in m.text


# ── envio, registro e duplicidade ────────────────────────

async def test_envio_registra_como_enviado(mock_db_session, monkeypatch):
    mock_db_session.execute = AsyncMock(return_value=_res(one=None))  # sem registro anterior
    enviar = AsyncMock()
    monkeypatch.setattr(email, "send", enviar)
    ok = await service._deliver(mock_db_session, service.TASK_ASSIGNED, _user(), _task(), _turma(), uuid.uuid4())
    assert ok is True
    enviar.assert_awaited_once()
    linha = mock_db_session.add.call_args.args[0]
    assert (linha.status, linha.attempts, linha.kind) == ("sent", 1, "task_assigned") and linha.sent_at


async def test_falha_do_provedor_nao_levanta_e_fica_registrada(mock_db_session, monkeypatch):
    mock_db_session.execute = AsyncMock(return_value=_res(one=None))
    monkeypatch.setattr(email, "send", AsyncMock(side_effect=email.EmailError("HTTP 500")))
    ok = await service._deliver(mock_db_session, service.TASK_ASSIGNED, _user(), _task(), _turma(), uuid.uuid4())
    assert ok is False
    linha = mock_db_session.add.call_args.args[0]
    assert linha.status == "failed" and "HTTP 500" in linha.error


@pytest.mark.parametrize("status,tentativas,reenvia", [
    ("sent", 1, False), ("pending", 1, False), ("failed", 3, False), ("failed", 1, True),
])
async def test_nao_duplica_e_retenta_so_falhas(mock_db_session, monkeypatch, status, tentativas, reenvia):
    existente = MagicMock(status=status, attempts=tentativas, error=None)
    mock_db_session.execute = AsyncMock(return_value=_res(one=existente))
    enviar = AsyncMock()
    monkeypatch.setattr(email, "send", enviar)
    await service._deliver(mock_db_session, service.TASK_ASSIGNED, _user(), _task(), _turma(), uuid.uuid4())
    assert (enviar.await_count == 1) is reenvia
    mock_db_session.add.assert_not_called()


async def test_reserva_simultanea_perdida_nao_envia(mock_db_session, monkeypatch):
    mock_db_session.execute = AsyncMock(return_value=_res(one=None))
    mock_db_session.commit = AsyncMock(side_effect=IntegrityError("x", {}, Exception()))
    enviar = AsyncMock()
    monkeypatch.setattr(email, "send", enviar)
    ok = await service._deliver(mock_db_session, service.TASK_ASSIGNED, _user(), _task(), _turma(), uuid.uuid4())
    assert ok is False
    enviar.assert_not_awaited()
    mock_db_session.rollback.assert_awaited()


# ── segundo plano ────────────────────────────────────────

async def test_sem_chave_nao_abre_banco_nem_envia(monkeypatch, caplog):
    caplog.set_level("INFO")
    import app.db.database as database
    monkeypatch.setattr(database, "async_session_factory", MagicMock(side_effect=AssertionError("abriu o banco")))
    await service.notify_task_assigned([uuid.uuid4()])
    assert "RESEND_API_KEY não configurada" in caplog.text


async def test_erro_no_segundo_plano_nao_propaga(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_fake")
    import app.db.database as database
    monkeypatch.setattr(database, "async_session_factory", MagicMock(side_effect=RuntimeError("banco fora")))
    await service.notify_task_assigned([uuid.uuid4()])  # não levanta


async def test_criar_tarefa_agenda_o_aviso_em_segundo_plano(api_client, mock_db_session, monkeypatch):
    from app.modules.tasks import router as tr
    chamado = AsyncMock()
    monkeypatch.setattr(tr, "notify_task_assigned", chamado)
    monkeypatch.setattr(tr.class_service, "can_manage_class", AsyncMock(return_value=True))
    monkeypatch.setattr(tr, "_class_or_404", AsyncMock())
    aluno, pac = uuid.uuid4(), uuid.uuid4()
    monkeypatch.setattr(tr.service, "approved_student_ids", AsyncMock(return_value=[aluno]))
    monkeypatch.setattr(tr, "_valid_patients", AsyncMock())
    monkeypatch.setattr(tr, "_task_outs", AsyncMock(return_value=[{
        "id": "1", "class_id": "2", "title": "T", "mode": "manual", "status": "open"}]))
    r = await api_client.post(f"/api/v1/classes/{uuid.uuid4()}/tasks", json={
        "title": "T", "mode": "manual", "assignments": [{"student_id": str(aluno), "patient_id": str(pac)}]})
    assert r.status_code == 201, r.text
    chamado.assert_awaited_once()
    assert len(chamado.await_args.args[0]) == 1


async def test_tarefa_e_criada_mesmo_com_o_email_quebrado(api_client, mock_db_session, monkeypatch):
    """O envio roda depois da resposta e engole os próprios erros: a criação não depende dele."""
    from app.modules.tasks import router as tr
    monkeypatch.setenv("RESEND_API_KEY", "re_fake")
    import app.db.database as database
    monkeypatch.setattr(database, "async_session_factory", MagicMock(side_effect=RuntimeError("fora do ar")))
    monkeypatch.setattr(tr.class_service, "can_manage_class", AsyncMock(return_value=True))
    monkeypatch.setattr(tr, "_class_or_404", AsyncMock())
    aluno, pac = uuid.uuid4(), uuid.uuid4()
    monkeypatch.setattr(tr.service, "approved_student_ids", AsyncMock(return_value=[aluno]))
    monkeypatch.setattr(tr, "_valid_patients", AsyncMock())
    monkeypatch.setattr(tr, "_task_outs", AsyncMock(return_value=[{
        "id": "1", "class_id": "2", "title": "T", "mode": "manual", "status": "open"}]))
    r = await api_client.post(f"/api/v1/classes/{uuid.uuid4()}/tasks", json={
        "title": "T", "mode": "manual", "assignments": [{"student_id": str(aluno), "patient_id": str(pac)}]})
    assert r.status_code == 201


async def test_aluno_aprovado_depois_tambem_e_avisado(api_client, mock_db_session, monkeypatch):
    from app.main import app
    from app.modules.auth.router import get_current_user
    from app.modules.classes import router as cr
    prof = MagicMock(id=uuid.uuid4(), role="teacher")
    app.dependency_overrides[get_current_user] = lambda: prof
    pedido = MagicMock(status="pending", class_id=uuid.uuid4(), student_id=uuid.uuid4(), created_at=None)
    pedido.id = uuid.uuid4()
    mock_db_session.get = AsyncMock(side_effect=[pedido, MagicMock(full_name="Ana", email="a@x.com")])
    monkeypatch.setattr(cr.service, "can_manage_class", AsyncMock(return_value=True))
    novo = uuid.uuid4()

    async def atribui(db, sid, cid, created_ids=None):
        created_ids.append(novo)
        return 1
    monkeypatch.setattr(cr.task_service, "assign_new_student", atribui)
    chamado = AsyncMock()
    monkeypatch.setattr(cr, "notify_task_assigned", chamado)
    r = await api_client.post(f"/api/v1/classes/enrollments/{pedido.id}/approve")
    assert r.status_code == 200, r.text
    chamado.assert_awaited_once_with([novo])


# ── lembrete de prazo ────────────────────────────────────

async def test_lembrete_sem_chave_so_conta(mock_db_session):
    rows = [(uuid.uuid4(), _user(), _task(NOW), _turma())]
    mock_db_session.execute = AsyncMock(return_value=_res(rows=rows))
    out = await service.send_deadline_reminders(mock_db_session, NOW)
    assert out == {"candidates": 1, "sent": 0, "skipped": 0, "configured": False}


async def test_lembrete_envia_uma_vez(mock_db_session, monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_fake")
    rows = [(uuid.uuid4(), _user(), _task(NOW), _turma()), (uuid.uuid4(), _user(), _task(NOW), _turma())]
    # 1ª consulta: candidatos; depois, uma consulta de reserva por aluno (a 2ª já tinha sido enviada)
    mock_db_session.execute = AsyncMock(side_effect=[
        _res(rows=rows), _res(one=None), _res(one=MagicMock(status="sent", attempts=1))])
    enviar = AsyncMock()
    monkeypatch.setattr(email, "send", enviar)
    out = await service.send_deadline_reminders(mock_db_session, NOW)
    assert (out["sent"], out["skipped"]) == (1, 1)
    enviar.assert_awaited_once()


async def test_consulta_de_lembrete_filtra_janela_e_submissao(mock_db_session):
    mock_db_session.execute = AsyncMock(return_value=_res())
    await service.send_deadline_reminders(mock_db_session, NOW)
    sql = str(mock_db_session.execute.call_args.args[0])
    assert "class_tasks.due_at >" in sql and "class_tasks.due_at <=" in sql
    assert "anamnese_submissions.submitted_at IS NULL" in sql and "class_tasks.status" in sql


# ── endpoint do agendador ────────────────────────────────

async def test_endpoint_exige_segredo_configurado(api_client, monkeypatch):
    anonymous()
    monkeypatch.delenv("CRON_SECRET", raising=False)
    r = await api_client.post("/api/v1/internal/reminders", headers={"X-Cron-Secret": "x"})
    assert r.status_code == 503


@pytest.mark.parametrize("header", [None, "errado"])
async def test_endpoint_recusa_segredo_errado(api_client, monkeypatch, header):
    anonymous()
    monkeypatch.setenv("CRON_SECRET", "s3gredo")
    r = await api_client.post("/api/v1/internal/reminders", headers={"X-Cron-Secret": header} if header else {})
    assert r.status_code == 401


async def test_endpoint_com_segredo_roda_os_lembretes(api_client, monkeypatch):
    anonymous()
    monkeypatch.setenv("CRON_SECRET", "s3gredo")
    rodar = AsyncMock(return_value={"candidates": 0, "sent": 0, "skipped": 0, "configured": False})
    monkeypatch.setattr(service, "send_deadline_reminders", rodar)
    r = await api_client.post("/api/v1/internal/reminders", headers={"X-Cron-Secret": "s3gredo"})
    assert r.status_code == 200 and r.json()["configured"] is False
    rodar.assert_awaited_once()
