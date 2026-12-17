"""Matriz de aprovação: quem pode aprovar/gerir cada papel."""
import pytest

from app.modules.auth.roles import ALL_ROLES, can_manage, manageable_roles

EXPECTED = {
    "admin": {"admin", "coordinator", "teacher", "student"},
    "coordinator": {"teacher", "student"},
    "teacher": {"student"},
    "student": set(),
}


@pytest.mark.parametrize("actor", ALL_ROLES)
@pytest.mark.parametrize("target", ALL_ROLES)
def test_matriz_de_aprovacao(actor, target):
    assert can_manage(actor, target) is (target in EXPECTED[actor])


def test_papel_nulo_ou_desconhecido_nao_gerencia():
    assert can_manage(None, "student") is False
    assert can_manage("admin", None) is False
    assert can_manage("hacker", "student") is False
    assert manageable_roles(None) == ()
