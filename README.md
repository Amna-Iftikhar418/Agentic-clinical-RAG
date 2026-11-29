# Dental Clinic AI — updated

FastAPI backend, Streamlit frontend, and LangGraph clinic assistant.

## Recommended environment

Use **Python 3.12** (recommended) or Python 3.11. This project currently targets Python `<3.14`; do not use Python 3.14 for this dependency set.

```powershell
conda create -n dental-ai python=3.12 -y
conda activate dental-ai
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Create a `.env` file in the project root:

```env
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b
DATABASE_URL=postgresql+psycopg2://USER:PASSWORD@HOST:5432/DATABASE
AUTH_SECRET=your-generated-random-secret-at-least-32-characters
```

Use the PostgreSQL connection string supplied by your database provider. For Supabase, prefer the direct/session connection for LangGraph checkpoint storage where available; transaction-mode pooler endpoints can be incompatible with features that expect session-level PostgreSQL behavior. Generate a secret (PowerShell): `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Put the generated value in `AUTH_SECRET`. The application refuses to start if the value is missing, too short, or a placeholder. Never commit `.env` or share tokens/passwords.

## Run

Terminal 1 — backend:

```powershell
uvicorn backend.main:app --reload
```

Check `http://127.0.0.1:8000/health`.

Terminal 2 — frontend:

```powershell
streamlit run frontend/app.py
```

## Checkpointer lifecycle fix

The LangGraph `PostgresSaver` now uses a psycopg 3 connection pool owned by the FastAPI lifespan. The pool remains open while the app is running, validates pooled connections, refreshes stale idle connections, and closes during application shutdown. Chat requests no longer keep a SQLAlchemy session open while waiting for the LLM. Checkpoint reads are retried once after a pool health check; agent tool execution is not blindly retried because it may already have changed clinic data.

If startup fails at `checkpointer.setup()`, verify the database URL, network access, PostgreSQL permissions, and that the database supports the required checkpoint tables. The application cannot guarantee a working connection without valid database credentials and an accessible PostgreSQL server.


## Persistent conversations and semantic memory

- Chat transcripts are stored in `agent_conversations` and LangGraph checkpoints in PostgreSQL.
- Semantic memories are isolated by both authenticated `user_id` and `role` (`patient` or `doctor`). Only user-originated statements are embedded and retrieved with local BGE-small embeddings; assistant-generated claims are not promoted into user memory.
- Embeddings are stored as JSON in PostgreSQL; pgvector is not required. The first semantic-memory operation downloads the `BAAI/bge-small-en-v1.5` model through FastEmbed and may take longer than later requests.
- The **New conversation** and **Delete conversation** controls create a separate thread or delete the selected thread, its LangGraph checkpoint and its thread-specific semantic memories. Memories from other threads remain available to that same user/role.

## Patient report uploads and dentist matching

- Patients can upload PDF, TXT, PNG or JPG reports from the **AI Assistant** section (maximum 10 MB).
- PDF and TXT text is extracted automatically. Image OCR is optional and requires the Tesseract OCR executable to be installed on the machine in addition to the Python `pytesseract` and Pillow packages. If OCR is unavailable, the file is still stored but report analysis cannot use its image text.
- Report-to-dentist matching uses extracted report text and an AI-assisted routing analysis when available, with a keyword-based fallback if AI analysis is unavailable. It is administrative routing only, not diagnosis or treatment advice. A qualified dentist must review the original report.
- Reports are stored in the backend's local `uploads/patient_reports` directory. For deployment, move this storage to private object storage and configure backups, access controls and retention policies. Do not expose this directory as a public static folder.
- A doctor can read a patient's extracted report text only through the role-scoped patient-history tool when that patient has an appointment with that doctor.

## Doctor schedules and directory

- Doctor registration displays the specialization field immediately when **Doctor** is selected.
- Doctors can see their saved weekly availability in **My Availability** after saving it.
- The **Doctors Directory** and `find_available_doctors` assistant tool show active doctors and their configured weekly schedules. This is not a live free-slot guarantee; actual appointment slots must still be checked before booking.


## Security, memory and date/time corrections

- Authentication tokens are sent in the `Authorization: Bearer ...` header; protected routes no longer accept credentials in query strings or chat request bodies.
- The conversational onboarding assistant can identify an account by email but never issues a login token. The user must enter their password in the secure Login form.
- `AUTH_SECRET` is read through application settings and must contain at least 32 random characters. The app fails closed rather than using a hardcoded signing secret.
- Semantic memory stores user-originated statements only, not assistant-generated claims, and is retrieved as separate historical system context.
- Episodic memory is recorded after tool execution and scoped by authenticated account and role. It covers both patient and doctor tool actions. Deleting a conversation also deletes its episodes.
- Existing PostgreSQL installations must run `backend/migrations/002_account_scoped_episodic_memory.sql` once before starting this version. In Supabase, run the SQL file in the SQL Editor; otherwise execute it with your PostgreSQL migration workflow. Back up the database first. The migration preserves legacy episode rows that cannot be mapped to an account; they remain inaccessible to account-scoped retrieval.
- Relative appointment dates are resolved by the `resolve_clinic_datetime` tool using `Asia/Karachi` and the current clinic clock. The resolver requires an explicit time; backend availability validation remains authoritative.
- The chat response guard prevents unsupported success claims for appointment booking, cancellation and rescheduling.

## Single Admin setup and role dashboards

1. Copy `.env.example` to `.env` and configure `GROQ_API_KEY`, `DATABASE_URL`, `AUTH_SECRET`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and `ADMIN_FULL_NAME`.
2. Use a unique `AUTH_SECRET` with at least 32 random characters. Use a unique Admin password of at least 12 characters.
3. From the project root, provision or update the one Admin account:

   ```bash
   python -m backend.scripts.seed_admin
   ```

   The script is idempotent. If one Admin exists, it updates that account from `.env`; it will not create another. The database also has a partial unique index allowing at most one `role='admin'` account.
4. Start the API and Streamlit UI as described below. The public registration page remains for patients and dentists; dentist registrations stay pending until the Admin approves them. Admin accounts cannot be created through public registration.
5. The Admin can update their email, display name, and password in Admin Dashboard → Settings. A password change invalidates previously issued tokens. If `.env` is later used to reseed, its values become authoritative again.

### Role dashboards

- **Admin:** clinic overview, dentist creation and approvals, patient directory, appointments, report metadata, audit logs, AI assistant, memory diagnostics, and own credential updates.
- **Doctor:** own appointments, schedule/availability, authorized patient history, and doctor AI assistant.
- **Patient:** own appointments, uploaded reports, dentist discovery, booking and patient AI assistant.

### LangGraph and memory verification

Inspect role-specific graph nodes and edges:

```bash
python -m backend.scripts.verify_agent_graphs
```

Run a live Groq smoke test for Admin, Doctor, and Patient graphs (requires installed requirements, valid `GROQ_API_KEY`, network access, and working model access):

```bash
python -m backend.scripts.verify_agent_graphs --live-llm
```

Admin Dashboard → Settings → **Check semantic and episodic memory** runs an embedding smoke test and reports memory record counts by role. The chat layer scopes conversation ownership, LangGraph checkpoint thread IDs, semantic recall, and episodic recall by authenticated `user_id` and `role`; it does not use an LLM-supplied role or account identifier.


## Admin account controls and persistent dashboard login

- The single configured Admin can activate/deactivate dentist and patient accounts from the Admin dashboard.
- Each change requires an explicit confirmation in the UI and an optional reason; the action is written to the clinic activity log.
- Only Admin endpoints can change account active status. Patient/doctor self-deactivation endpoints reject non-admin callers.
- Inactive patient/dentist tokens are rejected on every authenticated API request; existing appointment records are retained.
- Streamlit persists the signed 24-hour login token in a browser cookie and restores the authenticated user through `GET /api/auth/me` after a refresh. Logout and Admin credential changes clear the cookie.
- Install the added browser-cookie component with `pip install -r requirements.txt`. Use HTTPS in production and protect the Streamlit deployment against cross-site scripting because browser-managed session cookies are accessible to the frontend runtime.
