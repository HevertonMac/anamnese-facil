import { useCallback, useEffect, useRef, useState } from 'react'

// Guarda o que o usuário está digitando no navegador, para sobreviver a sessão expirada,
// recarga ou queda de rede. `key` identifica o formulário (ex.: `chat:${sessionId}`).
export default function useLocalDraft(key, initial = '') {
  const storageKey = `ausculta_draft:${key}`
  const read = () => {
    try {
      const raw = localStorage.getItem(storageKey)
      return raw === null ? initial : JSON.parse(raw)
    } catch {
      return initial
    }
  }
  const [value, setValue] = useState(read)
  const keyRef = useRef(storageKey)

  // Troca de chave (ex.: outra conversa): recarrega o rascunho daquela chave.
  useEffect(() => {
    if (keyRef.current !== storageKey) {
      keyRef.current = storageKey
      setValue(read())
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [storageKey])

  useEffect(() => {
    try { localStorage.setItem(keyRef.current, JSON.stringify(value)) } catch { /* cheio/privado */ }
  }, [value])

  const clear = useCallback(() => {
    try { localStorage.removeItem(keyRef.current) } catch { /* ignora */ }
    setValue(initial)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return [value, setValue, clear]
}
