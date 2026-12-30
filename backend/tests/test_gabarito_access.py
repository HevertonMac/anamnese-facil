# backend/tests/test_gabarito_access.py
"""Controle de acesso ao gabarito: aluno x professor/admin, login obrigatório e endpoints de criação."""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from conftest import anonymous, make_patient
from app.modules.knowledge_base.router import STUDENT_CASE_FIELDS

pytestmark = pytest.mark.asyncio

GABARITO_KEYS = {
    "diagnostico_principal", "eixo_b", "eixo_c", "agente_ia", "exame_fisico", "hipoteses_diagnosticas",
    "historia_doenca_atual", "caracteristicas_agente", "diagnostico", "diagnostico_completo", "raw_sections",
}

CASE_DATA = {
    "identificacao": {"nome": "Henrique Batista", "idade": 16, "sexo": "M"},
    "contexto_aluno": "Pronto-socorro, início da noite.",
    "queixa_principal_texto": "Dor no peito do lado esquerdo.",
    "historia_doenca_atual": "Dor pleurítica há 3 horas.",
    "diagnostico": {"principal": "Pneumotórax espontâneo primário"},
    "diagnostico_completo": "Pneumotórax espontâneo primário",
    "hipoteses_diagnosticas": ["Pneumotórax"],
    "exame_fisico": {"ausculta": "MV abolido à esquerda"},
    "agente_ia": {"temas_sensiveis": ["vape"]},
    "caracteristicas_agente": "oculta o vape",
    "raw_sections": {"x": "y"},
}


def _as(role: str):
    from app.main import app
    from app.modules.auth.router import get_current_user

    user = MagicMock()
    user.id = uuid.uuid4()
    user.role = role
    user.email = f"{role}@test.com"
    user.is_active = True
    app.dependency_overrides[get_current_user] = lambda: user
    return user


def _result(value=None, rows=None, first=None):
    r = MagicMock()
    r.scalar_one_or_none.return_value = value
    r.scalars.return_value.all.return_value = rows or []
    r.first.return_value = first
    return r


def _detail_db(db, patient, finished_session: bool, assigned: bool = True):
    """1ª consulta = paciente; 2ª = o paciente foi atribuído ao aluno por uma tarefa?;
    3ª = existe sessão encerrada do aluno com esse paciente?"""
    db.execute = AsyncMock(side_effect=[
        _result(value=patient),
        _result(first=(uuid.uuid4(),) if assigned else None),
        _result(first=(uuid.uuid4(),) if finished_session else None),
    ])


def _patient():
    return make_patient(case_data=dict(CASE_DATA), diagnostico_principal="Pneumotórax espontâneo primário")


class TestDetalheDoCaso:
    async def test_sem_login_nao_acessa(self, api_client, mock_db_session):
        anonymous()
        r = await api_client.get(f"/api/v1/kb/patients/{uuid.uuid4()}")
        assert r.status_code in (401, 403)

    async def test_aluno_sem_sessao_encerrada_ve_so_o_basico(self, api_client, mock_db_session):
        _as("student")
        _detail_db(mock_db_session, _patient(), finished_session=False)
        r = await api_client.get(f"/api/v1/kb/patients/{uuid.uuid4()}")
        assert r.status_code == 200
        body = r.json()
        assert body["acesso"] == "restrito"
        assert set(body["case_data"]) <= set(STUDENT_CASE_FIELDS)
        assert body["case_data"]["contexto_aluno"].startswith("Pronto-socorro")
        assert not (GABARITO_KEYS & set(body)), GABARITO_KEYS & set(body)
        assert not (GABARITO_KEYS & set(body["case_data"]))
        assert "Pneumotórax" not in r.text

    async def test_aluno_com_sessao_encerrada_ve_o_caso_completo(self, api_client, mock_db_session):
        _as("student")
        _detail_db(mock_db_session, _patient(), finished_session=True)
        r = await api_client.get(f"/api/v1/kb/patients/{uuid.uuid4()}")
        body = r.json()
        assert body["acesso"] == "completo"
        assert body["diagnostico_principal"] == "Pneumotórax espontâneo primário"
        assert "agente_ia" in body["case_data"]

    async def test_gabarito_so_depois_de_submeter_a_anamnese(self, api_client, mock_db_session):
        """Encerrar a conversa não libera o gabarito: só a anamnese submetida (do próprio aluno, desse paciente)."""
        user = _as("student")
        _detail_db(mock_db_session, _patient(), finished_session=False)
        pid = uuid.uuid4()
        await api_client.get(f"/api/v1/kb/patients/{pid}")
        sql = mock_db_session.execute.await_args_list[2].args[0]
        compiled = sql.compile(compile_kwargs={"literal_binds": False})
        text = str(sql)
        assert "anamnese_submissions.submitted_at IS NOT NULL" in text
        assert "task_assignments.student_id" in text and "task_assignments.patient_id" in text
        assert "simulation_sessions" not in text
        assert user.id in compiled.params.values() and pid in compiled.params.values()

    @pytest.mark.parametrize("role", ["admin", "teacher"])
    async def test_admin_e_professor_veem_tudo_sem_consultar_sessoes(self, api_client, mock_db_session, role):
        _as(role)
        mock_db_session.execute = AsyncMock(return_value=_result(value=_patient()))
        r = await api_client.get(f"/api/v1/kb/patients/{uuid.uuid4()}")
        assert r.json()["acesso"] == "completo"
        assert "diagnostico_principal" in r.json()
        assert mock_db_session.execute.await_count == 1

    async def test_aluno_nao_ve_paciente_nao_atribuido(self, api_client, mock_db_session):
        _as("student")
        _detail_db(mock_db_session, _patient(), finished_session=False, assigned=False)
        r = await api_client.get(f"/api/v1/kb/patients/{uuid.uuid4()}")
        assert r.status_code == 404
        assert "Pneumotórax" not in r.text

    async def test_aluno_paciente_inexistente_404(self, api_client, mock_db_session):
        _as("student")
        mock_db_session.execute = AsyncMock(return_value=_result(value=None))
        r = await api_client.get(f"/api/v1/kb/patients/{uuid.uuid4()}")
        assert r.status_code == 404

    async def test_lista_branca_do_aluno_nao_tem_campo_de_gabarito(self):
        assert not (set(STUDENT_CASE_FIELDS) & (GABARITO_KEYS - {"diagnostico"}))


class TestListaDePacientes:
    async def test_sem_login_nao_lista(self, api_client):
        anonymous()
        r = await api_client.get("/api/v1/kb/patients")
        assert r.status_code in (401, 403)

    async def test_aluno_nao_recebe_diagnostico_nem_perfil(self, api_client, mock_db_session):
        _as("student")
        mock_db_session.execute = AsyncMock(return_value=_result(rows=[_patient()]))
        r = await api_client.get("/api/v1/kb/patients")
        assert r.status_code == 200
        item = r.json()[0]
        assert not ({"diagnostico_principal", "eixo_b", "eixo_c"} & set(item))
        assert {"nome", "eixo_a", "complexidade", "queixa_principal", "origem"} <= set(item)
        assert "Pneumotórax" not in r.text

    @pytest.mark.parametrize("role", ["admin", "teacher"])
    async def test_staff_recebe_lista_completa(self, api_client, mock_db_session, role):
        _as(role)
        mock_db_session.execute = AsyncMock(return_value=_result(rows=[_patient()]))
        item = (await api_client.get("/api/v1/kb/patients")).json()[0]
        assert {"diagnostico_principal", "eixo_b", "eixo_c"} <= set(item)


class TestBuscaSemantica:
    async def test_sem_login(self, api_client):
        anonymous()
        r = await api_client.post("/api/v1/kb/search", json={"query": "dor"})
        assert r.status_code in (401, 403)

    async def test_aluno_403(self, api_client):
        _as("student")
        r = await api_client.post("/api/v1/kb/search", json={"query": "dor"})
        assert r.status_code == 403

    async def test_professor_acessa(self, api_client, mock_db_session):
        _as("teacher")
        mock_db_session.execute = AsyncMock(return_value=[])
        with patch("app.core.embeddings.get_embedding", new=AsyncMock(return_value=[0.0] * 1536)):
            r = await api_client.post("/api/v1/kb/search", json={"query": "dor"})
        assert r.status_code == 200


class TestStats:
    async def test_sem_login(self, api_client):
        anonymous()
        assert (await api_client.get("/api/v1/kb/stats")).status_code in (401, 403)


class TestEndpointsDeCriacao:
    GENERATE = {"eixo_a": "cardiovascular"}
    MANUAL = {
        "eixo_a": "cardiovascular", "nome": "João", "idade": 55, "sexo": "M",
        "queixa_principal": "Dor", "diagnostico_principal": "Angina",
        "historia_doenca_atual": "x" * 80,
    }
    KB_CREATE = {
        "case_number": 999, "eixo_a": "cardiovascular", "eixo_b": "colaborativo",
        "eixo_c": "baixo_letramento_vulneravel", "complexidade": "media", "nome": "Ana", "idade": 30,
        "sexo": "F", "queixa_principal": "x", "diagnostico_principal": "y",
        "case_data": {"identificacao": {"nome": "Ana", "idade": 30, "sexo": "F"},
                      "queixa_principal_texto": "x", "historia_doenca_atual": "y" * 20,
                      "hipoteses_diagnosticas": ["y"]},
    }

    def _call(self, api_client, which):
        if which == "generate":
            return api_client.post("/api/v1/patients/generate", json=self.GENERATE)
        if which == "manual":
            return api_client.post("/api/v1/patients/manual", json=self.MANUAL)
        if which == "parse":
            return api_client.post("/api/v1/patients/parse-docx", files={"file": ("a.docx", b"x")})
        return api_client.post("/api/v1/kb/patients", json=self.KB_CREATE)

    @pytest.mark.parametrize("which", ["generate", "manual", "parse", "kb"])
    async def test_sem_login(self, api_client, which):
        anonymous()
        assert (await self._call(api_client, which)).status_code in (401, 403)

    @pytest.mark.parametrize("which", ["generate", "manual", "parse", "kb"])
    async def test_aluno_403(self, api_client, mock_db_session, which):
        _as("student")
        r = await self._call(api_client, which)
        assert r.status_code == 403
        mock_db_session.commit.assert_not_called()

    @pytest.mark.parametrize("which", ["manual", "parse"])
    async def test_professor_passa_pela_autorizacao(self, api_client, mock_db_session, which):
        _as("teacher")
        mock_db_session.execute = AsyncMock(return_value=_result(rows=[]))
        mock_db_session.execute.return_value.fetchall = MagicMock(return_value=[])
        with patch("app.modules.patient.router.get_embeddings", new=AsyncMock(return_value=[[0.0] * 1536] * 20)):
            r = await self._call(api_client, which)
        assert r.status_code != 403 and r.status_code != 401


class TestEndpointsDeManutencao:
    @pytest.mark.parametrize("role", ["student", "teacher"])
    @pytest.mark.parametrize("path", ["/api/v1/kb/embed-all", "/api/v1/kb/ingest", "/api/v1/kb/ingest-sync?reset=true"])
    async def test_so_admin(self, api_client, mock_db_session, role, path):
        _as(role)
        r = await api_client.post(path)
        assert r.status_code == 403
        mock_db_session.execute.assert_not_called()

    @pytest.mark.parametrize("path", ["/api/v1/kb/embed-all", "/api/v1/kb/ingest", "/api/v1/kb/ingest-sync?reset=true"])
    async def test_sem_login(self, api_client, path):
        anonymous()
        assert (await api_client.post(path)).status_code in (401, 403)
