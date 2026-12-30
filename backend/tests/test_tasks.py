"""Tarefas de turma: sorteio, atribuição manual, acesso do aluno e permissões."""
from __future__ import annotations

import random
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.main import app
from app.modules.auth.router import get_current_user
from app.modules.classes import service as class_service
from app.modules.tasks import router as tasks_router
from app.modules.tasks import service

pytestmark = pytest.mark.asyncio


def _ids(n):
    return [uuid.uuid4() for _ in range(n)]


def _as(role):
    actor = MagicMock()
    actor.id, actor.role = uuid.uuid4(), role
    app.dependency_overrides[get_current_user] = lambda: actor
    return actor


# ── sorteio ──────────────────────────────────────────────

def test_sorteio_atribui_um_paciente_a_cada_aluno():
    alunos, pool = _ids(7), _ids(3)
    r = service.draw_patients(alunos, pool, rng=random.Random(1))
    assert set(r) == set(alunos) and set(r.values()) <= set(pool)


@pytest.mark.parametrize("n_alunos,n_pacientes", [(10, 3), (3, 10), (6, 3), (1, 1), (0, 4)])
def test_sorteio_e_balanceado(n_alunos, n_pacientes):
    pool = _ids(n_pacientes)
    r = service.draw_patients(_ids(n_alunos), pool, rng=random.Random(n_alunos))
    uso = Counter(r.values())
    contagens = [uso.get(p, 0) for p in pool]
    assert max(contagens) - min(contagens) <= 1
    if n_alunos <= n_pacientes:  # sem repetir paciente enquanto houver sobra
        assert max(contagens, default=0) <= 1


def test_sorteio_considera_quem_ja_foi_atribuido():
    a, b, c = _ids(3)
    r = service.draw_patients(_ids(1), [a, b, c], counts={a: 2, b: 1, c: 1}, rng=random.Random(0))
    assert list(r.values())[0] in (b, c)  # nunca o mais usado


def test_sorteio_varia_com_a_semente():
    alunos, pool = _ids(8), _ids(8)
    resultados = {tuple(service.draw_patients(alunos, pool, rng=random.Random(s)).values()) for s in range(5)}
    assert len(resultados) > 1


# ── acesso do aluno ao chat ──────────────────────────────

def _db_com(assignment, task):
    db = AsyncMock()
    db.get = AsyncMock(side_effect=[assignment, task])
    return db


def _aluno():
    u = MagicMock()
    u.id = uuid.uuid4()
    return u


def _atribuicao(aluno):
    a = MagicMock()
    a.student_id, a.task_id, a.patient_id = aluno.id, uuid.uuid4(), uuid.uuid4()
    return a


def _tarefa(status="open", due=None):
    t = MagicMock()
    t.status, t.due_at = status, due
    return t


async def test_sem_atribuicao_nao_inicia():
    with pytest.raises(HTTPException) as e:
        await service.assignment_for_chat(AsyncMock(), _aluno(), None)
    assert e.value.status_code == 403


async def test_atribuicao_de_outro_aluno_e_404():
    dono, outro = _aluno(), _aluno()
    db = _db_com(_atribuicao(dono), _tarefa())
    with pytest.raises(HTTPException) as e:
        await service.assignment_for_chat(db, outro, uuid.uuid4())
    assert e.value.status_code == 404


async def test_tarefa_encerrada_ou_atrasada_nao_inicia():
    aluno = _aluno()
    for tarefa, trecho in [
        (_tarefa("closed"), "encerrada"),
        (_tarefa(due=datetime.now(timezone.utc) - timedelta(hours=1)), "prazo"),
    ]:
        with pytest.raises(HTTPException) as e:
            await service.assignment_for_chat(_db_com(_atribuicao(aluno), tarefa), aluno, uuid.uuid4())
        assert e.value.status_code == 409 and trecho in e.value.detail


async def test_tarefa_aberta_dentro_do_prazo_inicia():
    aluno = _aluno()
    a = _atribuicao(aluno)
    r = await service.assignment_for_chat(
        _db_com(a, _tarefa(due=datetime.now(timezone.utc) + timedelta(days=1))), aluno, uuid.uuid4()
    )
    assert r is a


@pytest.mark.parametrize("total,ended,submetida,estado", [
    (0, 0, False, "pending"), (2, 0, False, "in_progress"),
    (3, 1, False, "to_submit"),   # conversa encerrada sem anamnese (inclui tarefas antigas)
    (3, 1, True, "done"), (1, 0, True, "done"),
])
def test_estado_da_tarefa(total, ended, submetida, estado):
    assert service.progress_state(total, ended, submetida) == estado


async def test_aluno_novo_recebe_so_tarefas_aleatorias(mock_db_session):
    aluno, classe = uuid.uuid4(), uuid.uuid4()
    tarefa = MagicMock()
    tarefa.id = uuid.uuid4()
    pool = _ids(2)

    def resultado(**kw):
        r = MagicMock()
        r.scalars.return_value.all.return_value = kw.get("scalars", [])
        r.first.return_value = kw.get("first")
        r.all.return_value = kw.get("all", [])
        return r

    mock_db_session.execute = AsyncMock(side_effect=[
        resultado(scalars=[tarefa]),   # tarefas aleatórias abertas
        resultado(first=None),         # ainda sem atribuição
        resultado(scalars=pool),       # conjunto de pacientes
        resultado(all=[]),             # uso atual
    ])
    criadas = await service.assign_new_student(mock_db_session, aluno, classe)
    assert criadas == 1
    atribuicao = mock_db_session.add.call_args.args[0]
    assert (atribuicao.student_id, atribuicao.task_id) == (aluno, tarefa.id) and atribuicao.patient_id in pool


async def test_aluno_novo_nao_duplica_atribuicao(mock_db_session):
    tarefa = MagicMock()
    tarefa.id = uuid.uuid4()
    r1, r2 = MagicMock(), MagicMock()
    r1.scalars.return_value.all.return_value = [tarefa]
    r2.first.return_value = (uuid.uuid4(),)
    mock_db_session.execute = AsyncMock(side_effect=[r1, r2])
    assert await service.assign_new_student(mock_db_session, uuid.uuid4(), uuid.uuid4()) == 0
    mock_db_session.add.assert_not_called()


# ── rotas ────────────────────────────────────────────────

@pytest.fixture
def gestao(monkeypatch):
    """Turma existente, usuário com permissão de gestão e utilitários de consulta mockados."""
    monkeypatch.setattr(tasks_router, "_class_or_404", AsyncMock())
    monkeypatch.setattr(class_service, "can_manage_class", AsyncMock(return_value=True))
    monkeypatch.setattr(tasks_router, "_task_outs", AsyncMock(return_value=[]))
    return monkeypatch


def _corpo(mode, **kw):
    return {"title": "Anamnese 1", "mode": mode, **kw}


def _adds(db, tipo):
    return [c.args[0] for c in db.add.call_args_list if type(c.args[0]).__name__ == tipo]


async def test_cria_tarefa_aleatoria_para_todos_os_alunos(api_client, mock_db_session, gestao):
    _as("teacher")
    alunos, pool = _ids(5), _ids(3)
    gestao.setattr(service, "approved_student_ids", AsyncMock(return_value=alunos))
    gestao.setattr(tasks_router, "_valid_patients", AsyncMock())
    tasks_router._task_outs.return_value = [MagicMock()]
    gestao.setattr(tasks_router, "_task_outs", AsyncMock(return_value=[{
        "id": "1", "class_id": "1", "title": "t", "mode": "random", "status": "open"}]))
    r = await api_client.post(f"/api/v1/classes/{uuid.uuid4()}/tasks", json=_corpo("random", patient_ids=[str(p) for p in pool]))
    assert r.status_code == 201, r.text
    atribuicoes = _adds(mock_db_session, "TaskAssignment")
    assert {a.student_id for a in atribuicoes} == set(alunos)
    assert {a.patient_id for a in atribuicoes} <= set(pool)
    assert {p.patient_id for p in _adds(mock_db_session, "ClassTaskPatient")} == set(pool)


async def test_aleatoria_exige_ao_menos_um_paciente(api_client, gestao):
    _as("teacher")
    gestao.setattr(service, "approved_student_ids", AsyncMock(return_value=_ids(2)))
    r = await api_client.post(f"/api/v1/classes/{uuid.uuid4()}/tasks", json=_corpo("random"))
    assert r.status_code == 422


async def test_cria_tarefa_manual_para_um_aluno(api_client, mock_db_session, gestao):
    _as("teacher")
    alunos = _ids(3)
    pid = uuid.uuid4()
    gestao.setattr(service, "approved_student_ids", AsyncMock(return_value=alunos))
    gestao.setattr(tasks_router, "_valid_patients", AsyncMock())
    gestao.setattr(tasks_router, "_task_outs", AsyncMock(return_value=[{
        "id": "1", "class_id": "1", "title": "t", "mode": "manual", "status": "open"}]))
    r = await api_client.post(
        f"/api/v1/classes/{uuid.uuid4()}/tasks",
        json=_corpo("manual", assignments=[{"student_id": str(alunos[1]), "patient_id": str(pid)}]),
    )
    assert r.status_code == 201, r.text
    [a] = _adds(mock_db_session, "TaskAssignment")
    assert (a.student_id, a.patient_id) == (alunos[1], pid)
    assert _adds(mock_db_session, "ClassTaskPatient") == []


async def test_manual_rejeita_aluno_de_fora_da_turma(api_client, gestao):
    _as("teacher")
    gestao.setattr(service, "approved_student_ids", AsyncMock(return_value=_ids(2)))
    r = await api_client.post(
        f"/api/v1/classes/{uuid.uuid4()}/tasks",
        json=_corpo("manual", assignments=[{"student_id": str(uuid.uuid4()), "patient_id": str(uuid.uuid4())}]),
    )
    assert r.status_code == 422


async def test_manual_rejeita_aluno_repetido(api_client, gestao):
    _as("teacher")
    aluno = uuid.uuid4()
    gestao.setattr(service, "approved_student_ids", AsyncMock(return_value=[aluno]))
    item = {"student_id": str(aluno), "patient_id": str(uuid.uuid4())}
    r = await api_client.post(f"/api/v1/classes/{uuid.uuid4()}/tasks", json=_corpo("manual", assignments=[item, item]))
    assert r.status_code == 422


async def test_manual_exige_atribuicoes(api_client, gestao):
    _as("teacher")
    gestao.setattr(service, "approved_student_ids", AsyncMock(return_value=_ids(2)))
    assert (await api_client.post(f"/api/v1/classes/{uuid.uuid4()}/tasks", json=_corpo("manual"))).status_code == 422


async def test_professor_de_fora_nao_cria_tarefa(api_client, gestao):
    _as("teacher")
    gestao.setattr(class_service, "can_manage_class", AsyncMock(return_value=False))
    r = await api_client.post(f"/api/v1/classes/{uuid.uuid4()}/tasks", json=_corpo("random", patient_ids=[str(uuid.uuid4())]))
    assert r.status_code == 403


async def test_aluno_nao_cria_nem_lista_tarefas_da_turma(api_client):
    _as("student")
    cid = uuid.uuid4()
    assert (await api_client.post(f"/api/v1/classes/{cid}/tasks", json=_corpo("random"))).status_code == 403
    assert (await api_client.get(f"/api/v1/classes/{cid}/tasks")).status_code == 403


async def test_fechar_tarefa_e_remover_prazo(api_client, mock_db_session, gestao):
    _as("teacher")
    tarefa = MagicMock(class_id=uuid.uuid4(), status="open", due_at=datetime.now(timezone.utc))
    mock_db_session.get = AsyncMock(return_value=tarefa)
    gestao.setattr(tasks_router, "_task_outs", AsyncMock(return_value=[{
        "id": "1", "class_id": "1", "title": "t", "mode": "random", "status": "closed"}]))
    r = await api_client.patch(f"/api/v1/tasks/{uuid.uuid4()}", json={"status": "closed", "due_at": None})
    assert r.status_code == 200, r.text
    assert tarefa.status == "closed" and tarefa.due_at is None


async def test_atualizar_sem_enviar_prazo_mantem_o_prazo(api_client, mock_db_session, gestao):
    _as("teacher")
    prazo = datetime.now(timezone.utc)
    tarefa = MagicMock(class_id=uuid.uuid4(), status="open", due_at=prazo)
    mock_db_session.get = AsyncMock(return_value=tarefa)
    gestao.setattr(tasks_router, "_task_outs", AsyncMock(return_value=[{
        "id": "1", "class_id": "1", "title": "t", "mode": "random", "status": "open"}]))
    await api_client.patch(f"/api/v1/tasks/{uuid.uuid4()}", json={"title": "Novo"})
    assert tarefa.due_at == prazo and tarefa.title == "Novo"


async def test_status_invalido_422(api_client, mock_db_session, gestao):
    _as("teacher")
    mock_db_session.get = AsyncMock(return_value=MagicMock(class_id=uuid.uuid4()))
    assert (await api_client.patch(f"/api/v1/tasks/{uuid.uuid4()}", json={"status": "x"})).status_code == 422


async def test_trocar_paciente_depois_de_conversar_e_409(api_client, mock_db_session, gestao):
    _as("teacher")
    aluno = uuid.uuid4()
    mock_db_session.get = AsyncMock(return_value=MagicMock(id=uuid.uuid4(), class_id=uuid.uuid4()))
    gestao.setattr(service, "approved_student_ids", AsyncMock(return_value=[aluno]))
    gestao.setattr(tasks_router, "_valid_patients", AsyncMock())
    existente = MagicMock(id=uuid.uuid4(), patient_id=uuid.uuid4())
    r = MagicMock()
    r.scalar_one_or_none.return_value = existente
    mock_db_session.execute = AsyncMock(return_value=r)
    gestao.setattr(tasks_router, "_session_stats", AsyncMock(return_value={existente.id: (2, 0)}))
    resp = await api_client.put(
        f"/api/v1/tasks/{uuid.uuid4()}/assignments", json={"student_id": str(aluno), "patient_id": str(uuid.uuid4())}
    )
    assert resp.status_code == 409


async def test_atribui_paciente_a_aluno_que_entrou_depois(api_client, mock_db_session, gestao):
    _as("teacher")
    aluno, pid = uuid.uuid4(), uuid.uuid4()
    mock_db_session.get = AsyncMock(return_value=MagicMock(id=uuid.uuid4(), class_id=uuid.uuid4()))
    gestao.setattr(service, "approved_student_ids", AsyncMock(return_value=[aluno]))
    gestao.setattr(tasks_router, "_valid_patients", AsyncMock())
    r = MagicMock()
    r.scalar_one_or_none.return_value = None
    mock_db_session.execute = AsyncMock(return_value=r)
    gestao.setattr(tasks_router, "_task_outs", AsyncMock(return_value=[{
        "id": "1", "class_id": "1", "title": "t", "mode": "manual", "status": "open"}]))
    resp = await api_client.put(
        f"/api/v1/tasks/{uuid.uuid4()}/assignments", json={"student_id": str(aluno), "patient_id": str(pid)}
    )
    assert resp.status_code == 200, resp.text
    [a] = _adds(mock_db_session, "TaskAssignment")
    assert (a.student_id, a.patient_id) == (aluno, pid)


async def test_minhas_tarefas_vazio_para_quem_nao_tem(api_client, mock_db_session):
    _as("student")
    r = MagicMock()
    r.all.return_value = []
    mock_db_session.execute = AsyncMock(return_value=r)
    resp = await api_client.get("/api/v1/tasks/mine")
    assert resp.status_code == 200 and resp.json() == []


async def test_tarefa_com_anamneses_nao_e_excluida(api_client, mock_db_session, monkeypatch):
    from app.modules.tasks import router as tasks_router
    from app.modules.classes import service as cs
    _as("teacher")
    tarefa = MagicMock(id=uuid.uuid4(), class_id=uuid.uuid4())
    monkeypatch.setattr(tasks_router, "_task_or_404", AsyncMock(return_value=tarefa))
    monkeypatch.setattr(cs, "can_manage_class", AsyncMock(return_value=True))
    r = MagicMock()
    r.first.return_value = (uuid.uuid4(),)
    mock_db_session.execute = AsyncMock(return_value=r)
    resp = await api_client.delete(f"/api/v1/tasks/{tarefa.id}")
    assert resp.status_code == 409 and "Encerre a tarefa" in resp.json()["detail"]
    mock_db_session.delete.assert_not_awaited()


async def test_tarefa_sem_anamneses_e_excluida(api_client, mock_db_session, monkeypatch):
    from app.modules.tasks import router as tasks_router
    from app.modules.classes import service as cs
    _as("teacher")
    tarefa = MagicMock(id=uuid.uuid4(), class_id=uuid.uuid4())
    monkeypatch.setattr(tasks_router, "_task_or_404", AsyncMock(return_value=tarefa))
    monkeypatch.setattr(cs, "can_manage_class", AsyncMock(return_value=True))
    r = MagicMock()
    r.first.return_value = None
    mock_db_session.execute = AsyncMock(return_value=r)
    assert (await api_client.delete(f"/api/v1/tasks/{tarefa.id}")).status_code == 204
    mock_db_session.delete.assert_awaited_once_with(tarefa)
