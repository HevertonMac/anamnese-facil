import { useEffect, useRef } from 'react'

const CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID

// Botão "Entrar com Google". `onCredential` recebe o ID token.
export default function GoogleSignInButton({ onCredential, style }) {
  const ref = useRef(null)
  const cb = useRef(onCredential)
  cb.current = onCredential

  useEffect(() => {
    if (!CLIENT_ID) return
    let timer
    function init() {
      if (!window.google?.accounts?.id) {
        timer = setTimeout(init, 150)
        return
      }
      window.google.accounts.id.initialize({ client_id: CLIENT_ID, callback: (r) => cb.current(r.credential) })
      window.google.accounts.id.renderButton(ref.current, {
        theme: 'outline', size: 'large', text: 'signin_with', locale: 'pt-BR', width: 280,
      })
    }
    init()
    return () => clearTimeout(timer)
  }, [])

  return <div ref={ref} style={{ display: 'flex', justifyContent: 'center', ...style }} />
}
