"""Papéis, status de conta e regras de aprovação hierárquica.

Hierarquia: admin > coordinator > teacher > student.
Quem aprova o quê:
    admin       -> admin, coordinator, teacher, student
    coordinator -> teacher, student
    teacher     -> student
"""
from __future__ import annotations

ADMIN = "admin"
COORDINATOR = "coordinator"
TEACHER = "teacher"
STUDENT = "student"

ALL_ROLES = (ADMIN, COORDINATOR, TEACHER, STUDENT)

ROLE_RANK = {STUDENT: 1, TEACHER: 2, COORDINATOR: 3, ADMIN: 4}

# Papéis que cada papel pode aprovar/gerir.
APPROVABLE_BY: dict[str, tuple[str, ...]] = {
    ADMIN: (ADMIN, COORDINATOR, TEACHER, STUDENT),
    COORDINATOR: (TEACHER, STUDENT),
    TEACHER: (STUDENT,),
    STUDENT: (),
}

# Equipe docente: criam casos e veem o caso completo (gabarito).
STAFF_ROLES = (ADMIN, COORDINATOR, TEACHER)

# Status da conta
PENDING = "pending"
ACTIVE = "active"
REJECTED = "rejected"
DISABLED = "disabled"

ALL_STATUSES = (PENDING, ACTIVE, REJECTED, DISABLED)


def is_valid_role(role: str | None) -> bool:
    return role in ALL_ROLES


def can_manage(actor_role: str | None, target_role: str | None) -> bool:
    """True se `actor_role` pode aprovar/gerir uma conta com `target_role`."""
    if actor_role is None or target_role is None:
        return False
    return target_role in APPROVABLE_BY.get(actor_role, ())


def manageable_roles(actor_role: str | None) -> tuple[str, ...]:
    return APPROVABLE_BY.get(actor_role or "", ())
