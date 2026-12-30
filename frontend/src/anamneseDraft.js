// Decide qual rascunho abrir: a cópia local (guardada no navegador) vale quando é mais nova que a do
// servidor, por exemplo se a sessão expirou ou a rede caiu antes do salvamento automático.
export function pickDraft(serverDraft, serverSavedAt, local) {
  if (local && local.fields && (!serverSavedAt || local.ts > new Date(serverSavedAt).getTime())) {
    return { fields: { ...serverDraft, ...local.fields }, fromLocal: true }
  }
  return { fields: serverDraft, fromLocal: false }
}

// Há diferença entre o que está na tela e o último envio?
export function changedSince(submitted, fields) {
  if (!submitted || !fields) return false
  return Object.keys(fields).some(k => (fields[k] || '') !== (submitted[k] || ''))
}
