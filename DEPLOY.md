# Guia de Deploy Gratuito — Ausculta

Stack: **Supabase** (banco) + **Render** (backend) + **Vercel** (frontend)

---

## ⚠️ Antes de começar

Rotacione a `OPENAI_API_KEY` se ela foi exposta em logs ou conversas:
→ https://platform.openai.com/api-keys

---

## Passo 1 — Banco de dados: Supabase (grátis, pgvector incluso)

1. Crie uma conta em https://supabase.com
2. Clique em **New project** → preencha nome, senha (anote!) e região (preferencialmente US East)
3. Aguarde o projeto inicializar (~2 min)
4. Vá em **Project Settings → Database → Connection string**
5. Escolha **URI** e copie a string no formato:
   ```
   postgresql://postgres.[ref]:[SENHA]@aws-0-us-east-1.pooler.supabase.com:6543/postgres
   ```
6. **Substitua** `postgresql://` por `postgresql+asyncpg://` e copie para usar no Render

> O Supabase já tem a extensão `pgvector` disponível — o app a ativa automaticamente no startup.

---

## Passo 2 — Backend: Render (free tier)

1. Crie uma conta em https://render.com e conecte sua conta GitHub
2. Clique em **New → Web Service**
3. Selecione o repositório `HevertonMac/anamnese-facil`
4. Render detectará o `render.yaml` automaticamente
5. Preencha as variáveis de ambiente:

   | Variável | Valor |
   |---|---|
   | `DATABASE_URL` | String do Supabase (passo 1) com `postgresql+asyncpg://` |
   | `OPENAI_API_KEY` | Sua nova chave da OpenAI |
   | `ALLOWED_ORIGINS` | `https://anamnese-facil.vercel.app,http://localhost:3000` |

6. Clique em **Create Web Service**
7. Aguarde o build (~5 min). A URL será algo como `https://anamnese-facil-api.onrender.com`
8. Teste: acesse `https://anamnese-facil-api.onrender.com/health` → deve retornar `{"status":"ok"}`
9. Acesse `https://anamnese-facil-api.onrender.com/docs` para ver a documentação interativa da API

> **Nota:** O free tier do Render "dorme" após 15 min de inatividade. A primeira requisição pode levar ~30s para acordar.

---

## Passo 3 — Frontend: Vercel (grátis)

1. Crie uma conta em https://vercel.com e conecte sua conta GitHub
2. Clique em **New Project** → importe `HevertonMac/anamnese-facil`
3. Configure:
   - **Root Directory:** `frontend`
   - **Framework Preset:** Vite
   - **Build Command:** `npm run build`
   - **Output Directory:** `dist`
4. Em **Environment Variables**, adicione:
   - `VITE_API_URL` = (deixe **vazio** — o `vercel.json` já faz o proxy para o Render)
5. Clique em **Deploy**
6. A URL será algo como `https://anamnese-facil.vercel.app`

---

## Passo 4 — Atualizar CORS no Render

Após obter a URL do Vercel:

1. Vá no serviço no Render → **Environment**
2. Atualize `ALLOWED_ORIGINS` com a URL real do Vercel:
   ```
   https://anamnese-facil.vercel.app,http://localhost:3000
   ```
3. Render fará redeploy automático

---

## Passo 4b — Migrações do banco (rodar ANTES de subir esta versão)

Esta versão adiciona as tabelas `refresh_tokens` (0011), `anamnese_submissions` (0012) e `email_log` (0013).
Todas são idempotentes (`IF NOT EXISTS`), então podem rodar antes ou depois do `create_all` do startup:

```bash
cd backend && DATABASE_URL=postgresql+asyncpg://... alembic upgrade head
```

Tarefas antigas **não são alteradas**: as que já têm conversa encerrada passam a aparecer como
"Falta submeter" até o aluno redigir e submeter a anamnese ("Concluída" = anamnese submetida).

---

## Passo 4c — Sessão do usuário (cookie de renovação)

O access token dura `ACCESS_TOKEN_EXPIRE_MINUTES` (30) e é renovado sozinho por um refresh token
(`REFRESH_TOKEN_EXPIRE_DAYS`, 7) guardado em cookie httpOnly. Usuário desativado não renova.

- Com o proxy do Vercel (`frontend/vercel.json`, `VITE_API_URL` vazio) o cookie é de primeira parte (mesmo site do
  frontend), o que funciona em todos os navegadores.
- Se o frontend chamar o Render direto (`VITE_API_URL` apontando para outro domínio) o cookie é de terceiros
  (`SameSite=None; Secure`) e o Safari/alguns navegadores podem bloqueá-lo. Prefira o proxy ou um domínio próprio
  (ex.: `app.seudominio.com` e `api.seudominio.com`).
- `ENVIRONMENT=production` é obrigatório em produção (ativa `Secure`). `ALLOWED_ORIGINS` precisa listar a origem exata do frontend.

---

## Passo 4d — E-mails de aviso (opcional)

Avisos enviados ao aluno: **tarefa recebida** (inclusive para quem é aprovado depois) e **prazo em menos de 24 h
sem anamnese submetida**.

**Restrições do plano free do Render** (conferidas na documentação do Render, 12/2026):

- Portas SMTP de saída **25, 465 e 587 são bloqueadas** nos web services gratuitos (desde 16/09/2025). SMTP (Gmail,
  Outlook etc.) vai dar timeout. Por isso o envio usa a **API HTTP** do provedor (porta 443, sem bloqueio).
- O serviço **hiberna após 15 min sem requisições**. O aviso de tarefa sai logo após a ação do professor (o servidor
  está acordado). O lembrete de prazo **não pode depender do processo web**: é disparado por um agendador externo.

**Opções de provedor**

| Opção | Prós | Contras |
|---|---|---|
| **Resend (implementado)** | API HTTP simples; plano grátis de 100 e-mails/dia e 3.000/mês | Para enviar a qualquer destinatário é preciso verificar um domínio seu (DNS) |
| Brevo | Plano grátis com cota diária maior (conferir no site) | Exigiria um novo adaptador (a interface é pequena: `notifications/email.py`) |
| SMTP (Gmail etc.) | Sem cadastro novo | Bloqueado no free; só funcionaria em plano pago do Render (465/587) |

**Configuração (Render → Environment)**

| Variável | Valor |
|---|---|
| `RESEND_API_KEY` | Chave criada em https://resend.com/api-keys |
| `EMAIL_FROM` | `Ausculta <avisos@seu-dominio.com.br>` (domínio verificado no Resend) |
| `APP_BASE_URL` | URL do frontend, usada nos links (ex.: `https://anamnese-facil.vercel.app`) |
| `CRON_SECRET` | Texto longo e aleatório (ex.: `openssl rand -hex 32`) |

Sem `RESEND_API_KEY` nada é enviado: a mensagem só aparece no log (`[email] ... não enviado`).
Os envios ficam em `email_log` (um por tipo e por tarefa do aluno), então nunca duplicam; falhas são retentadas
até 3 vezes pelo agendador e não impedem criar a tarefa.

**Agendador do lembrete (externo)**

O workflow `.github/workflows/reminders.yml` chama `POST /api/v1/internal/reminders` de hora em hora (e acorda o
servidor). No GitHub: Settings → Secrets and variables → Actions, crie:

- `API_BASE_URL` = `https://anamnese-facil.onrender.com` (sem barra no fim)
- `CRON_SECRET` = o mesmo valor configurado no Render

Alternativa sem GitHub: cron-job.org com `POST` na mesma URL e o header `X-Cron-Secret`.

---

## Passo 5 (opcional) — Ingestão dos casos clínicos

Para popular o banco com os 10 casos já existentes:

```bash
# Configure o .env local apontando para o Supabase
DATABASE_URL=postgresql+asyncpg://... python -m backend.scripts.ingest.ingest_cases
```

Ou use a API diretamente via `/docs` após o deploy.

---

## URLs finais esperadas

| Serviço | URL |
|---|---|
| Frontend | `https://anamnese-facil.vercel.app` |
| API (docs interativos) | `https://anamnese-facil-api.onrender.com/docs` |
| Health check | `https://anamnese-facil-api.onrender.com/health` |

---

## Atualizar o vercel.json

Após criar o serviço no Render, abra `frontend/vercel.json` e substitua
`anamnese-facil-api.onrender.com` pela URL real gerada pelo Render (se for diferente).

Então faça commit e push — o Vercel redeploya automaticamente.
