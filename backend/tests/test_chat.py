"""Testes do módulo de chat: prompt, preços, providers, serviço e API (LLM e DB mockados)."""
from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.modules.chat import service
from app.modules.chat.llm.anthropic_provider import AnthropicProvider
from app.modules.chat.llm.base import LLMError, LLMResult
from app.modules.chat.llm.openai_provider import OpenAIProvider
from app.modules.chat.prompt import build_system_prompt
from tests.conftest import SAMPLE_CASE_JSON, make_patient


def _user(role: str = "student") -> MagicMock:
    u = MagicMock()
    u.id = uuid.uuid4()
    u.role = role
    u.is_active = True
    return u


def _session(user, status: str = "active") -> MagicMock:
    s = MagicMock()
    s.id = uuid.uuid4()
    s.patient_id = uuid.uuid4()
    s.student_id = user.id
    s.status = status
    s.provider = None
    s.model = None
    s.temperature = None
    s.system_prompt = None
    s.acompanhante_label = None
    s.acompanhante_presente = None
    return s


class FakeProvider:
    name = "openai"
    model = "gpt-4o-mini"

    def __init__(self, error: Exception | None = None):
        self.error = error
        self.calls: list[dict] = []

    async def chat(self, system, messages, max_tokens, temperature=0.7):
        self.calls.append({"system": system, "messages": messages, "max_tokens": max_tokens})
        if self.error:
            raise self.error
        return LLMResult("Dói aqui, doutor.", 1000, 20, "gpt-4o-mini", "openai")


def _db_with_counts(mock_db_session, patient, count: int = 0, history=None):
    mock_db_session.get = AsyncMock(return_value=patient)
    result = MagicMock()
    result.scalar.return_value = count
    result.scalars.return_value.all.return_value = history or []
    mock_db_session.execute = AsyncMock(return_value=result)


# ── prompt ────────────────────────────────────────────────────────────────────

def test_prompt_contem_perfil_historia_e_regras():
    case = {**SAMPLE_CASE_JSON, "agente_ia": {"perfil": "Homem simples do campo", "vocabulario": "coloquial"}}
    prompt = build_system_prompt(case)
    assert "PACIENTE VIRTUAL" in prompt
    assert "Homem simples do campo" in prompt
    assert "dor precordial" in prompt
    assert "Pai faleceu de IAM" in prompt
    assert "só revele se o estudante examinar" in prompt


def test_prompt_usa_caracteristicas_agente_quando_sem_agente_ia():
    prompt = build_system_prompt(SAMPLE_CASE_JSON)
    assert "fala de forma pausada" in prompt


# ── providers (parsing de usage) ──────────────────────────────────────────────

def _patch_httpx(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(
        "httpx.AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **{k: v for k, v in kw.items()})
    )


async def test_openai_provider_le_usage(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["messages"][0]["role"] == "system"
        assert body["max_tokens"] == 50
        return httpx.Response(200, json={
            "model": "gpt-4o-mini-2024-07-18",
            "choices": [{"message": {"content": "Oi"}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3},
        })

    _patch_httpx(monkeypatch, handler)
    r = await OpenAIProvider("gpt-4o-mini").chat("sys", [{"role": "user", "content": "x"}], 50)
    assert (r.text, r.prompt_tokens, r.completion_tokens, r.provider) == ("Oi", 12, 3, "openai")


async def test_anthropic_provider_le_usage(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["system"] == "sys" and request.headers["x-api-key"] == "sk-ant-test"
        return httpx.Response(200, json={
            "model": "m", "content": [{"type": "text", "text": "Olá"}],
            "usage": {"input_tokens": 20, "output_tokens": 5},
        })

    _patch_httpx(monkeypatch, handler)
    r = await AnthropicProvider("m").chat("sys", [{"role": "user", "content": "x"}], 50)
    assert (r.text, r.prompt_tokens, r.completion_tokens, r.provider) == ("Olá", 20, 5, "anthropic")


async def test_provider_http_error_vira_llmerror(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    _patch_httpx(monkeypatch, lambda req: httpx.Response(500, json={}))
    with pytest.raises(LLMError):
        await OpenAIProvider("m").chat("s", [], 10)


async def test_provider_sem_chave_levanta_not_configured(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from app.modules.chat.llm.base import LLMNotConfigured
    with pytest.raises(LLMNotConfigured):
        await OpenAIProvider("m").chat("s", [], 10)


# ── serviço ───────────────────────────────────────────────────────────────────

async def test_send_message_grava_mensagens(mock_db_session, monkeypatch):
    user, fake = _user(), FakeProvider()
    monkeypatch.setattr(service, "get_provider", lambda *a, **k: fake)
    _db_with_counts(mock_db_session, make_patient())

    user_msg, patient_msg = await service.send_message(mock_db_session, _session(user), user, " Qual sua queixa? ")

    assert user_msg.content == "Qual sua queixa?" and user_msg.role == "user"
    assert patient_msg.role == "assistant"
    assert patient_msg.created_at > user_msg.created_at
    assert fake.calls[0]["messages"][-1] == {"role": "user", "content": "Qual sua queixa?"}
    mock_db_session.commit.assert_awaited()


async def test_send_message_descarta_assistant_inicial_do_historico(mock_db_session, monkeypatch):
    user, fake = _user(), FakeProvider()
    monkeypatch.setattr(service, "get_provider", lambda *a, **k: fake)
    old = MagicMock(role="assistant", content="resposta antiga")
    _db_with_counts(mock_db_session, make_patient(), history=[old])

    await service.send_message(mock_db_session, _session(user), user, "oi")
    assert fake.calls[0]["messages"] == [{"role": "user", "content": "oi"}]


async def test_send_message_sessao_encerrada(mock_db_session):
    from fastapi import HTTPException
    user = _user()
    with pytest.raises(HTTPException) as e:
        await service.send_message(mock_db_session, _session(user, "ended"), user, "oi")
    assert e.value.status_code == 409


async def test_send_message_limite_por_sessao(mock_db_session, monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setenv("CHAT_MAX_MESSAGES_PER_SESSION", "4")
    user = _user()
    _db_with_counts(mock_db_session, make_patient(), count=4)
    with pytest.raises(HTTPException) as e:
        await service.send_message(mock_db_session, _session(user), user, "oi")
    assert e.value.status_code == 429


async def test_send_message_mensagem_longa_demais(mock_db_session, monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setenv("CHAT_MAX_MESSAGE_CHARS", "10")
    user = _user()
    with pytest.raises(HTTPException) as e:
        await service.send_message(mock_db_session, _session(user), user, "x" * 11)
    assert e.value.status_code == 422


async def test_send_message_llm_falha_vira_502_sem_persistir(mock_db_session, monkeypatch):
    from fastapi import HTTPException
    user = _user()
    monkeypatch.setattr(service, "get_provider", lambda *a, **k: FakeProvider(error=LLMError("boom")))
    _db_with_counts(mock_db_session, make_patient())
    with pytest.raises(HTTPException) as e:
        await service.send_message(mock_db_session, _session(user), user, "oi")
    assert e.value.status_code == 502
    mock_db_session.commit.assert_not_awaited()


# ── API ───────────────────────────────────────────────────────────────────────

@pytest.fixture
def as_user(api_client):
    from app.main import app
    from app.modules.auth.router import get_current_user

    def _set(user):
        app.dependency_overrides[get_current_user] = lambda: user

    return _set


async def test_api_exige_login(api_client):
    from tests.conftest import anonymous
    anonymous()
    r = await api_client.post("/api/v1/chat/sessions", json={"patient_id": str(uuid.uuid4())})
    assert r.status_code in (401, 403)


async def test_api_criar_sessao_paciente_inexistente(api_client, mock_db_session, as_user):
    as_user(_user())
    mock_db_session.get = AsyncMock(return_value=None)
    r = await api_client.post("/api/v1/chat/sessions", json={"patient_id": str(uuid.uuid4())})
    assert r.status_code == 404


async def test_api_fluxo_mensagem(api_client, mock_db_session, as_user, monkeypatch):
    user = _user()
    as_user(user)
    sess = _session(user)
    monkeypatch.setattr(service, "get_session", AsyncMock(return_value=sess))
    monkeypatch.setattr(service, "get_provider", lambda *a, **k: FakeProvider())
    _db_with_counts(mock_db_session, make_patient())

    r = await api_client.post(f"/api/v1/chat/sessions/{sess.id}/messages", json={"content": "Bom dia"})
    assert r.status_code == 200
    body = r.json()
    assert body["patient_message"]["content"] == "Dói aqui, doutor."
    assert body["user_message"]["role"] == "user"


async def test_api_sessao_alheia_403(api_client, mock_db_session, as_user):
    as_user(_user())
    other = _session(_user())
    result = MagicMock()
    result.scalar_one_or_none.return_value = other
    mock_db_session.execute = AsyncMock(return_value=result)
    r = await api_client.post(f"/api/v1/chat/sessions/{other.id}/messages", json={"content": "oi"})
    assert r.status_code == 403


# ── humanização / limpeza da resposta ─────────────────────────────────────────

def test_prompt_pede_fala_humana():
    prompt = build_system_prompt(SAMPLE_CASE_JSON)
    assert "NÃO é um assistente" in prompt
    assert "Nada de listas" in prompt


@pytest.mark.parametrize("raw,expected", [
    ("Paciente: Tô com dor, doutor.", "Tô com dor, doutor."),
    ('"Bom dia, doutor."', "Bom dia, doutor."),
    ("É **forte** mesmo.", "É forte mesmo."),
    ("- dói aqui\n- e aqui", "dói aqui\ne aqui"),
])
def test_clean_reply(raw, expected):
    assert service.clean_reply(raw) == expected


async def test_send_message_usa_temperatura_configurada(mock_db_session, monkeypatch):
    monkeypatch.setenv("CHAT_TEMPERATURE", "0.95")
    user = _user()
    seen = {}

    class P(FakeProvider):
        async def chat(self, system, messages, max_tokens, temperature=0.7):
            seen["t"] = temperature
            return await super().chat(system, messages, max_tokens, temperature)

    monkeypatch.setattr(service, "get_provider", lambda *a, **k: P())
    _db_with_counts(mock_db_session, make_patient())
    _, patient_msg = await service.send_message(mock_db_session, _session(user), user, "oi")
    assert seen["t"] == 0.95


# ── escolha de modelo, snapshot da sessão e flag de análise ───────────────────

ASSIGNMENT_PATIENT = uuid.uuid4()


def _atribuicao():
    a = MagicMock()
    a.id, a.patient_id = uuid.uuid4(), ASSIGNMENT_PATIENT
    return a


@pytest.fixture(autouse=True)
def _aluno_matriculado(monkeypatch):
    monkeypatch.setattr(service, "has_approved_enrollment", AsyncMock(return_value=True))
    # O aluno só inicia conversa por uma atribuição de tarefa (validada em tasks/test_tasks.py).
    monkeypatch.setattr(service, "assignment_for_chat", AsyncMock(return_value=_atribuicao()))


async def test_create_session_aluno_sem_matricula_aprovada(mock_db_session, monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setattr(service, "has_approved_enrollment", AsyncMock(return_value=False))
    with pytest.raises(HTTPException) as e:
        await service.create_session(mock_db_session, _user(), uuid.uuid4())
    assert e.value.status_code == 403 and "matriculado" in e.value.detail


async def test_create_session_equipe_nao_precisa_de_matricula(mock_db_session, monkeypatch):
    monkeypatch.setattr(service, "has_approved_enrollment", AsyncMock(return_value=False))
    mock_db_session.get = AsyncMock(return_value=make_patient())
    s = await service.create_session(mock_db_session, _user("teacher"), uuid.uuid4())
    assert s.student_id is not None


async def test_create_session_admin_escolhe_modelo_e_grava_contexto(mock_db_session):
    admin = _user("admin")
    mock_db_session.get = AsyncMock(return_value=make_patient())
    s = await service.create_session(mock_db_session, admin, uuid.uuid4(), "gpt-4o")
    assert s.model == "gpt-4o" and s.provider == "openai"
    assert s.temperature == 0.9
    assert "PACIENTE VIRTUAL" in s.system_prompt


async def test_create_session_sem_modelo_usa_padrao(mock_db_session, monkeypatch):
    monkeypatch.setenv("CHAT_PROVIDER", "openai")
    monkeypatch.delenv("CHAT_MODEL", raising=False)
    mock_db_session.get = AsyncMock(return_value=make_patient())
    s = await service.create_session(mock_db_session, _user(), uuid.uuid4())
    assert s.model == "gpt-4o-mini"


async def test_create_session_aluno_nao_escolhe_modelo(mock_db_session):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        await service.create_session(mock_db_session, _user(), uuid.uuid4(), "gpt-4o")
    assert e.value.status_code == 403


async def test_create_session_modelo_fora_da_allowlist(mock_db_session):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        await service.create_session(mock_db_session, _user("admin"), uuid.uuid4(), "modelo-x")
    assert e.value.status_code == 422


async def test_send_message_usa_modelo_e_snapshot_da_sessao(mock_db_session, monkeypatch):
    user, fake, seen = _user(), FakeProvider(), {}

    def factory(provider=None, model=None):
        seen["args"] = (provider, model)
        return fake

    monkeypatch.setattr(service, "get_provider", factory)
    sess = _session(user)
    sess.provider, sess.model, sess.temperature = "openai", "gpt-4o", 0.5
    sess.system_prompt = "PROMPT CONGELADO"
    _db_with_counts(mock_db_session, make_patient())

    await service.send_message(mock_db_session, sess, user, "oi")
    assert seen["args"] == ("openai", "gpt-4o")
    assert fake.calls[0]["system"] == "PROMPT CONGELADO"
    mock_db_session.get.assert_not_awaited()  # não reconstrói o prompt do caso


async def test_chat_config(api_client, as_user, monkeypatch):
    monkeypatch.setenv("CHAT_PROVIDER", "openai")
    as_user(_user("admin"))
    body = (await api_client.get("/api/v1/chat/config")).json()
    assert body["can_choose_model"] is True
    ids = [m["id"] for m in body["models"]]
    assert "gpt-4o-mini" in ids and "gpt-4o" in ids

    as_user(_user("student"))
    body = (await api_client.get("/api/v1/chat/config")).json()
    assert body["can_choose_model"] is False


# ── acompanhante (presença na sala) ───────────────────────────────────────────

CASE_COM_MAE = {
    "agente_ia": {
        "perfil": "colaborativo",
        "acompanhante": ["Mãe (Patrícia, enfermeira): preocupada, objetiva. Não sabe do vape."],
    },
}


def _case_com_mae():
    return make_patient(case_data={**make_patient().case_data, **CASE_COM_MAE})


def test_acompanhante_label_extrai_rotulo_e_fallback():
    from app.modules.chat.prompt import acompanhante_label
    assert acompanhante_label(CASE_COM_MAE) == "Mãe (Patrícia, enfermeira)"
    assert acompanhante_label({"agente_ia": {"acompanhante": ["Vizinha muito atenta"]}}) == "Acompanhante"
    assert acompanhante_label({"agente_ia": {"acompanhante": []}}) is None
    assert acompanhante_label({"agente_ia": {}}) is None
    assert acompanhante_label({}) is None


def test_prompt_so_tem_regras_de_acompanhante_quando_ha_acompanhante():
    com = build_system_prompt(CASE_COM_MAE)
    sem = build_system_prompt({"agente_ia": {"perfil": "x"}})
    assert "Acompanhante na consulta" in com
    assert "Acompanhante na consulta" not in sem


def test_presence_block_dois_estados():
    from app.modules.chat.prompt import presence_block
    assert "está presente" in presence_block("Mãe", True)
    assert "saiu da sala" in presence_block("Mãe", False)


async def test_create_session_com_acompanhante(mock_db_session):
    mock_db_session.get = AsyncMock(return_value=_case_com_mae())
    s = await service.create_session(mock_db_session, _user(), uuid.uuid4())
    assert s.acompanhante_label == "Mãe (Patrícia, enfermeira)"
    assert s.acompanhante_presente is True


async def test_create_session_sem_acompanhante_deixa_nulo(mock_db_session):
    mock_db_session.get = AsyncMock(return_value=make_patient())
    s = await service.create_session(mock_db_session, _user(), uuid.uuid4())
    assert s.acompanhante_label is None and s.acompanhante_presente is None


def _session_com_mae(user, presente=True, status="active"):
    s = _session(user, status)
    s.acompanhante_label = "Mãe (Patrícia, enfermeira)"
    s.acompanhante_presente = presente
    return s


async def test_set_acompanhante_pede_que_saia_e_grava_evento(mock_db_session):
    user = _user()
    sess = _session_com_mae(user, presente=True)
    await service.set_acompanhante(mock_db_session, sess, False)
    assert sess.acompanhante_presente is False
    evento = mock_db_session.add.call_args.args[0]
    assert evento.role == "evento" and "aguardasse fora da sala" in evento.content
    mock_db_session.commit.assert_awaited()


async def test_set_acompanhante_chama_de_volta(mock_db_session):
    sess = _session_com_mae(_user(), presente=False)
    await service.set_acompanhante(mock_db_session, sess, True)
    assert sess.acompanhante_presente is True
    assert "voltou para a sala" in mock_db_session.add.call_args.args[0].content


async def test_set_acompanhante_sem_mudanca_nao_grava_evento(mock_db_session):
    sess = _session_com_mae(_user(), presente=True)
    await service.set_acompanhante(mock_db_session, sess, True)
    mock_db_session.add.assert_not_called()


async def test_set_acompanhante_caso_sem_acompanhante_409(mock_db_session):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        await service.set_acompanhante(mock_db_session, _session(_user()), False)
    assert e.value.status_code == 409


async def test_set_acompanhante_sessao_encerrada_409(mock_db_session):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        await service.set_acompanhante(mock_db_session, _session_com_mae(_user(), status="ended"), False)
    assert e.value.status_code == 409


@pytest.mark.parametrize("presente,trecho", [(True, "está presente"), (False, "saiu da sala")])
async def test_send_message_anexa_estado_de_presenca_sem_alterar_prompt_guardado(
    mock_db_session, monkeypatch, presente, trecho
):
    user, fake = _user(), FakeProvider()
    monkeypatch.setattr(service, "get_provider", lambda *a, **k: fake)
    _db_with_counts(mock_db_session, make_patient())
    sess = _session_com_mae(user, presente=presente)
    sess.system_prompt = "PROMPT BASE"

    await service.send_message(mock_db_session, sess, user, "e o cigarro?")

    assert fake.calls[0]["system"].startswith("PROMPT BASE")
    assert "Situação da consulta" in fake.calls[0]["system"] and trecho in fake.calls[0]["system"]
    assert sess.system_prompt == "PROMPT BASE"


async def test_send_message_sem_acompanhante_nao_anexa_estado(mock_db_session, monkeypatch):
    user, fake = _user(), FakeProvider()
    monkeypatch.setattr(service, "get_provider", lambda *a, **k: fake)
    _db_with_counts(mock_db_session, make_patient())
    sess = _session(user)
    sess.system_prompt = "PROMPT BASE"
    await service.send_message(mock_db_session, sess, user, "oi")
    assert fake.calls[0]["system"] == "PROMPT BASE"


async def test_historico_e_limite_excluem_eventos(mock_db_session, monkeypatch):
    user, fake = _user(), FakeProvider()
    monkeypatch.setattr(service, "get_provider", lambda *a, **k: fake)
    _db_with_counts(mock_db_session, make_patient())
    await service.send_message(mock_db_session, _session_com_mae(user), user, "oi")
    consultas = [str(c.args[0]) for c in mock_db_session.execute.await_args_list]
    # 1ª consulta = total da sessão (limite); última = histórico enviado ao modelo
    assert "conversation_messages.role !=" in consultas[0]
    assert "conversation_messages.role !=" in consultas[-1]


async def test_api_acompanhante_alterna_presenca(api_client, mock_db_session, as_user, monkeypatch):
    user = _user()
    as_user(user)
    sess = _session_com_mae(user)
    sess.patient_id = uuid.uuid4()
    sess.student_id = user.id
    sess.started_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    sess.ended_at = None
    sess.assignment_id = None
    monkeypatch.setattr(service, "get_session", AsyncMock(return_value=sess))
    r = await api_client.post(f"/api/v1/chat/sessions/{sess.id}/acompanhante", json={"presente": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["acompanhante_presente"] is False
    assert body["acompanhante_label"] == "Mãe (Patrícia, enfermeira)"


async def test_api_acompanhante_sessao_alheia_403(api_client, mock_db_session, as_user):
    as_user(_user())
    other = _session(_user())
    result = MagicMock()
    result.scalar_one_or_none.return_value = other
    mock_db_session.execute = AsyncMock(return_value=result)
    r = await api_client.post(f"/api/v1/chat/sessions/{other.id}/acompanhante", json={"presente": False})
    assert r.status_code == 403


async def test_aluno_conversa_com_o_paciente_da_tarefa_e_ignora_patient_id(mock_db_session):
    mock_db_session.get = AsyncMock(return_value=make_patient())
    s = await service.create_session(mock_db_session, _user(), uuid.uuid4(), None, uuid.uuid4())
    assert s.patient_id == ASSIGNMENT_PATIENT          # o patient_id enviado pelo aluno não vale
    assert s.assignment_id is not None
    mock_db_session.get.assert_awaited_once()
    assert mock_db_session.get.await_args.args[1] == ASSIGNMENT_PATIENT


async def test_aluno_sem_tarefa_nao_inicia_conversa(mock_db_session, monkeypatch):
    from fastapi import HTTPException
    from app.modules.tasks import service as tasks_service
    monkeypatch.setattr(service, "assignment_for_chat", tasks_service.assignment_for_chat)
    with pytest.raises(HTTPException) as e:
        await service.create_session(mock_db_session, _user(), uuid.uuid4())
    assert e.value.status_code == 403 and "tarefa" in e.value.detail


async def test_equipe_escolhe_o_paciente_sem_tarefa(mock_db_session):
    mock_db_session.get = AsyncMock(return_value=make_patient())
    pid = uuid.uuid4()
    s = await service.create_session(mock_db_session, _user("teacher"), pid)
    assert s.patient_id == pid and s.assignment_id is None


async def test_equipe_sem_paciente_422(mock_db_session):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        await service.create_session(mock_db_session, _user("admin"), None)
    assert e.value.status_code == 422
