// Papéis e regras de aprovação (espelha backend/app/modules/auth/roles.py).
export const ROLE_LABELS = {
  admin: 'Admin',
  coordinator: 'Coordenador',
  teacher: 'Professor',
  student: 'Aluno',
}

export const ROLE_CLASS = {
  admin: 'role-admin',
  coordinator: 'role-coordinator',
  teacher: 'role-teacher',
  student: 'role-student',
}

// Equipe docente: cria casos e vê o caso completo.
export const STAFF = ['admin', 'coordinator', 'teacher']

// Papéis que cada papel pode aprovar/gerir.
export const APPROVABLE = {
  admin: ['admin', 'coordinator', 'teacher', 'student'],
  coordinator: ['teacher', 'student'],
  teacher: ['student'],
  student: [],
}

export const isStaff = (user) => STAFF.includes(user?.role)
