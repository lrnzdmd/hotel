# Piano di Progetto — Assistente Documentale e Operativo Air-Gapped per Hotel (FastAPI + React + `llama.cpp`)

> Repository: `lrnzdmd/hotel` (nome prodotto da definire, es. **DeskVault** / **ConciergeOps**).

## Obiettivo
Un assistente interno **100% locale (air-gapped)** per **hotel indipendenti strutturati (4–5 stelle), resort stagionali e piccoli gruppi multi-struttura (2–10 hotel)**.

Risolve tre problemi reali del settore alberghiero vissuti in prima persona tra Front Desk e Back Office:
1. **Semplicità estrema per personale non tecnico / stagionale**: ridurre gli errori operativi causati da software complessi tramite un'interfaccia in linguaggio naturale che combina **procedure (SOP)** e **azioni guidate sul PMS con conferma a 1 click**.
2. **Accesso rapido e sicuro ai contratti B2B (Back Office)**: interrogare contratti Tour Operator, Corporate e MICE (allotment, release date, penali, gratuità, tariffe nette) con citazione esatta della pagina PDF e filtro automatico sui contratti scaduti.
3. **Privacy totale (GDPR / segreti commerciali)** e **visibilità per il Management**: zero dati verso API cloud, permessi separati per reparto/struttura, e analytics operativi/formativi aggregati (conformi all'Art. 4 dello Statuto dei Lavoratori) per individuare SOP mancanti e bisogni di formazione.

### Cosa dimostra nel portfolio (complementare ad `audit`)
- **Backend Python moderno async**: FastAPI, SQLAlchemy 2 async, streaming SSE, worker asincroni, `pgvector` + Full-Text Search ibrido.
- **AI locale in produzione (zero wrapper opachi)**: `llama.cpp` (`llama-server`) nativo per embedding, generazione e **Tool Calling** con pattern *Human-in-the-Loop*.
- **Architettura integrabile**: `PMSAdapter` disaccoppiato (con Mini-PMS realistico integrato per la demo, pronto per API reali come Mews/Cloudbeds/Slope).
- **Sicurezza Air-Gapped verificabile**: rete Docker `internal: true` testata in CI, ACL applicate in SQL *prima* del retrieval (anti-prompt-injection), sessioni `HttpOnly` + CSRF, audit log.

### Vincoli e ritmo
- ~3–4 ore al giorno (~20–25 ore/settimana): prodotto completo e presentabile in **3 settimane**.
- **Solo 100% locale con `llama.cpp`**: nessun adapter cloud esterno; presentazione su GitHub tramite GIF/video ad alta qualità, diagramma architetturale e `seed_demo` riproducibile in un comando.
- Repository pubblico fin dal giorno 1 con commit ordinati e CI sempre verde.

---

## Utenti, Strutture e Permessi

Un'istanza supporta più strutture (**Multi-Property**: `Property`). Ogni utente ha una membership per struttura con **Ruolo** e **Reparto**.

| Ruolo | Documenti accessibili | Azioni PMS / Management |
|-------|----------------------|-------------------------|
| **Front Desk** (incl. Night Audit / Stagionali) | SOP operative, Night Audit, emergenze, FAQ servizi, tassa di soggiorno, procedure PMS della propria struttura | `check_room_availability`, `move_guest_room` (solo stessa categoria, con conferma 1-click), `create_ticket` (Housekeeping/Manutenzione), richiesta escalation per upgrade/sconti |
| **Back Office** (Booking / Sales / MICE) | Tutto il Front Desk + Contratti Tour Operator, tariffe Corporate nette, contratti MICE/gruppi | Tutto il Front Desk + consultazione e confronto clausole contrattuali attive/storiche |
| **Manager / Direzione** | Tutti i documenti della struttura (incl. fornitori, policy interne, contratti riservati) | Gestione utenti/ruoli/documenti, approvazione escalation (es. upgrade gratuiti), **Operational & Training Analytics**, **Audit Log** |

**Regola centrale di isolamento**:
- Ogni risorsa è filtrata per `property_id` (richieste cross-property → `404`).
- Le ACL di reparto/ruolo sono applicate nella **`WHERE` SQL di PostgreSQL prima del ranking vettoriale/full-text**: un PDF malevolo o una prompt injection non può mai far emergere estratti di documenti riservati.

---

## Modello Dati (PostgreSQL + `pgvector`)

```
User (email login, password hash Argon2, is_active)
Property (name, code, star_rating, timezone, default_language)
Membership (user, property, role: front_desk|back_office|manager, department)

Document
  property, title, filename, content_type, sha256, storage_path (UUID)
  category (sop | night_audit | emergency | contract_to | contract_corporate | contract_mice | compliance | supplier)
  min_role (front_desk | back_office | manager)
  department, partner_name (nullable, es. "Alpitour", "Acme Corp")
  valid_from, valid_to (date nullable — per escludere contratti scaduti di default)
  status (pending | indexing | ready | failed), page_count, error_message
  uploaded_by, created_at, archived_at

DocumentChunk
  document, property_id (denormalizzato per indice/ACL), page_number, chunk_index
  content (text), token_count
  embedding vector(1024)         -- HNSW index (es. bge-m3 GGUF)
  search_tsv tsvector            -- GIN index (italiano + semplice per codici/sigle)

ChatSession (property, user, mode: sop|contracts|assistant, created_at)
ChatMessage (session, role: user|assistant, content, citations JSONB, confidence_score, unanswered bool, latency_ms, created_at)

-- Mini-PMS integrato (dietro interfaccia PMSAdapter)
Room (property, number, floor, category: standard|superior|deluxe|suite, housekeeping_status: clean|dirty|inspecting|out_of_order, base_rate)
Reservation (property, guest_name, room, check_in, check_out, source: direct|ota|to|corporate|mice, partner_name, rate_plan, notes, status: checked_in|confirmed|checked_out)
ServiceTicket (property, room, department: housekeeping|maintenance, priority, summary, status: open|in_progress|done, created_by, created_at)

ActionProposal
  property, message, proposed_by, action_type (move_guest_room | create_ticket | request_upgrade_approval)
  payload JSONB, summary_text, requires_manager_approval bool
  status (proposed | pending_approval | executed | rejected | expired)
  idempotency_key, confirmed_by, confirmed_at, result JSONB

AuditEvent (property, actor, event_type, target_type, target_id, metadata JSONB, created_at)
```

---

## Motore AI Locale (`llama.cpp`), Retrieval Ibrido e Tool Calling

### 1. Architettura `llama.cpp`
Due istanze leggere di `llama-server` (in container dedicati sulla rete Docker interna):
- **`llama-embed`**: modello embedding multilingua GGUF (es. `bge-m3-q8_0.gguf`, eccellente su italiano/inglese e terminologia tecnica).
- **`llama-chat`**: modello 4B–8B quantizzato `Q4_K_M` con supporto nativo al Tool Calling (es. Qwen 2.5/3 7B Instruct o Llama 3.1 8B Instruct; profilo leggero 3B/4B documentato per PC solo CPU da 16 GB RAM).

### 2. Retrieval Ibrido + Guardrail Anti-Allucinazione
- **Ricerca ibrida in una sola query SQL**: `pgvector` (similarità coseno sui concetti) + `tsvector` / trigram (parole esatte: numeri camera, codici PMS, nomi Tour Operator, sigle fiscali) combinati con **Reciprocal Rank Fusion (RRF)**.
- **Filtro temporale automatico**: in modalità contratti, i documenti con `valid_to < CURRENT_DATE` sono esclusi di default (con toggle esplicito *"Includi archivio scaduto"*).
- **Soglia di confidenza**: se nessun chunk supera la soglia minima, l'assistente non inventa nulla e risponde *"Non ho trovato riferimenti nei documenti attivi della struttura"*, marcando il messaggio `unanswered = true` per gli analytics formativi.
- **Modalità Ricerca Istantanea (<50 ms, senza LLM)**: restituisce subito gli estratti ordinati con link diretto alla pagina PDF, ideale su hardware modesto o per ricerche fulminee di un codice.

### 3. Tool Calling Sicuro (Human-in-the-Loop a 1 Click)
Strumenti esposti al modello (tutti validati lato server con Pydantic + RBAC):
1. `search_hotel_docs(query, category?, include_expired?)` — legge SOP e contratti rispettando le ACL dell'utente.
2. `get_room_and_reservation(room_number)` — legge dal `PMSAdapter` stato camera, ospite, date, tariffa, note.
3. `find_available_rooms(check_in, check_out, category?, only_clean=True)` — trova camere libere e pulite.
4. `propose_room_move(reservation_id, target_room, reason)` — **non esegue mai la modifica diretta**: verifica le regole (es. se upgrade di categoria imposta `requires_manager_approval = True`), crea un record `ActionProposal` e restituisce una scheda chiara.
5. `propose_service_ticket(room_number, department, summary, priority)` — prepara segnalazione per Housekeeping o Manutenzione.

**Esecuzione atomica solo dopo click umano**:
- Il receptionist vede la scheda in linguaggio semplicissimo (es. *"Sposta Mario Rossi da 203 → 305 · Stessa categoria (Standard) · Avviso riassetto Housekeeping su 203"*) e clicca **`Conferma`**.
- `POST /api/properties/{id}/actions/{action_id}/confirm` rivalida permessi, disponibilità camera (lock ottimistico/transazionale) e idempotenza, esegue sul `PMSAdapter`, apre il ticket housekeeping e registra l'`AuditEvent`.

---

## Analytics per il Management (Conformi ad Art. 4 Statuto dei Lavoratori & GDPR)

Per evitare controlli illegali sul rendimento individuale del singolo lavoratore (vietati dall'Art. 4 L. 300/1970 senza accordo sindacale/autorizzazione INL), la dashboard Management offre **Operational & Training Insights aggregati** (per struttura, reparto e fascia oraria/turno, **mai** pagelle nominali sui dipendenti):

1. **Gap Formativi & SOP Mancanti**:
   - Top argomenti richiesti per reparto/turno (es. *"Night audit chiusura POS"*, *"Tassa di soggiorno esenzioni"*).
   - Elenco delle domande `unanswered` (senza fonte nei documenti) → il direttore sa esattamente quale SOP scrivere o chiarire prima della stagione.
2. **Flussi Operativi per Turno (Mattina / Pomeriggio / Notte)**:
   - Volume azioni PMS proposte, confermate, annullate e tasso di escalation al Manager (es. richieste di upgrade).
   - Numero di segnalazioni Housekeeping/Manutenzione per piano/tipologia.
3. **Salute dell'Archivio Contratti**:
   - Avvisi automatici su contratti TO/Corporate in scadenza nei prossimi 30 giorni o già scaduti.
4. **Audit Log di Sicurezza (separato)**:
   - Tracciabilità nominativa esclusivamente per azioni operative sul PMS e accessi a documenti riservati (legittimo per sicurezza e tutela del patrimonio aziendale).

---

## API (FastAPI Async + OpenAPI → `openapi-typescript`)

| Metodo | Percorso | Note |
|--------|----------|------|
| POST | `/api/auth/login`, `/logout` | Sessione `HttpOnly` + CSRF + rate limit |
| GET | `/api/auth/me` | Utente, strutture e ruoli/reparti |
| GET/POST | `/api/properties/` · `/api/properties/{p}/members/` | Solo `manager` per gestione staff |
| GET/POST | `/api/properties/{p}/documents/` | Upload PDF/DOCX/MD (magic bytes, limiti) → job indicizzazione `202` |
| GET/PATCH/DELETE | `/api/properties/{p}/documents/{id}/` | Metadati validità/reparto, archiviazione, download PDF autenticato |
| GET | `/api/properties/{p}/search/` | Ricerca ibrida istantanea (<50 ms, senza LLM) con ACL SQL |
| POST | `/api/properties/{p}/chat/stream` | Chat SSE streaming con tool calling, citazioni pagina e `ActionProposal` |
| POST | `/api/properties/{p}/actions/{id}/confirm` · `/reject` | Conferma/rifiuto 1-click (o approvazione `manager` per upgrade) |
| GET | `/api/properties/{p}/pms/rooms/` · `/reservations/` · `/tickets/` | Vista live del Mini-PMS + ticket |
| GET | `/api/properties/{p}/analytics/overview/` | Metriche aggregate per turno/reparto, gap SOP, contratti in scadenza |
| GET | `/api/properties/{p}/audit/` | Audit log paginato (solo `manager`) |

---

## Schermate (React + TypeScript Strict + Tailwind)

Design focalizzato su **zero attrito per personale front desk**: pochi elementi, testo grande e leggibile, zero gergo informatico.

1. **Login & Selettore Struttura**: cambio hotel rapido per chi lavora su gruppi multi-struttura.
2. **Desk Copilot (Schermata Principale Split-Screen)**:
   - **Sinistra**: barra di domanda unica + 3 chip rapidi (*SOP Turno*, *Contratti B2B*, *Ricerca Istantanea*) + suggerimenti rapidi (*"Cambio camera"*, *"Procedura Night Audit"*, *"Penali cancellazione TO"*). Risposte brevi, badge cliccabili `[SOP_FrontDesk.pdf · p. 6]` e **Action Card a 1 click**.
   - **Destra**: **Viewer PDF integrato** (`pdfjs-dist`) che salta istantaneamente alla pagina citata con barra di evidenziazione dell'estratto.
3. **Quadro Camere & Ticket (Mini-PMS Live)**: vista visiva delle camere (`clean/dirty/occupied`), prenotazioni correnti e ticket Housekeeping/Manutenzione, aggiornata in tempo reale dopo ogni azione confermata.
4. **Archivio Documenti & Contratti**: caricamento drag-and-drop con tag categoria/reparto/partner/scadenza, stato indicizzazione live e filtro contratti attivi/scaduti.
5. **Management Insights & Approvazioni**: coda escalation upgrade/eccezioni da approvare con 1 click, grafici gap formativi e volumi per turno, avvisi contratti in scadenza e Audit Log.

---

## Sicurezza Air-Gapped (Biglietto da Visita)
- **Zero traffico esterno a runtime**: `docker-compose.prod.yml` usa `networks: internal_net: internal: true`; i pesi `.gguf` sono montati `:ro`. Un test in CI verifica che dal backend/worker non sia possibile risolvere DNS o aprire socket verso l'esterno.
- **Sessioni `HttpOnly` + `SameSite=Lax` + CSRF** (niente JWT in `localStorage`).
- **ACL SQL-first**: impossibile bypassare i permessi di reparto o struttura tramite prompt injection nei documenti caricati.
- **Upload sicuri**: controllo magic bytes (PDF/DOCX/MD), limite dimensione, nomi UUID, serviti solo dietro endpoint autenticati con `nosniff` e CSP sandbox.
- **Hardening LLM**: prompt di sistema separato con delimitatori chiari per estratti untrusted, nessun accesso a shell/filesystem/HTTP nei tool, tutte le scritture PMS richiedono conferma esplicita lato utente e rivalidazione RBAC lato server.
- **`SECURITY.md`**: threat model specifico per sistemi RAG/Agentic locali (prompt injection, data exfiltration, confused deputy sui tool) + self-audit.

---

## Piano Operativo Completo (~3–4 ore/giorno → 3 Settimane)

### Settimana 1 — Fondamenta, Multi-Property & Motore di Ricerca Ibrido
- **Giorni 1–2 (Fase 0)**: Repository pubblico, struttura `backend/` (FastAPI + Alembic + SQLAlchemy async) e `frontend/` (React + TS strict + Vite + Tailwind + shadcn/ui), `docker-compose.yml` con PostgreSQL `pgvector`, Redis, `llama-embed`, `llama-chat`, CI GitHub Actions (ruff, mypy strict, pytest, oxlint, tsc, vitest, gitleaks, build Docker).
- **Giorni 3–4**: Auth a sessione + CSRF + throttling, modello `Property` + `Membership` (ruoli/reparti), **test di isolamento cross-property e cross-role (`404`)**.
- **Giorni 5–7**: Upload PDF/DOCX/MD con validazione magic bytes, estrazione testo per pagina (`pypdf`/`pymupdf` + `python-docx`), worker async di chunking + embedding via `llama-embed`, ricerca ibrida `pgvector` + `tsvector` (RRF) con **ACL in SQL** e filtro validità contratti + schermata Archivio Documenti e Ricerca Istantanea nel frontend.

**Fine Settimana 1**: carichi PDF/DOCX, li indicizzi in locale con `llama.cpp` e la ricerca ibrida risponde in <50 ms rispettando ruoli e scadenze.

### Settimana 2 — Copilot SSE, Tool Calling + Mini-PMS & PDF Viewer
- **Giorni 8–9**: `PMSAdapter` + Mini-PMS su PostgreSQL (camere, prenotazioni, ticket) + schermata Quadro Camere live.
- **Giorni 10–11**: Endpoint chat SSE con `llama-chat`, citazioni strutturate con numero di pagina, soglia anti-allucinazione (`unanswered`) e **Tool Calling** (`get_room_and_reservation`, `find_available_rooms`, `propose_room_move`, `propose_service_ticket`) + flusso `ActionProposal` con conferma 1-click, lock transazionale e RBAC escalation.
- **Giorni 12–14**: UI **Desk Copilot Split-Screen** con **PDF viewer** (`pdfjs-dist`) sincronizzato alla pagina citata + Action Card interattiva + comando **`seed_demo`** realistico (es. *Grand Hotel Aurora*, 2 strutture, 20 camere, prenotazione sulla 203, SOP Front Desk/Night Audit + contratti TO/Corporate/MICE fittizi bilingue IT/EN).

**Fine Settimana 2**: la demo completa funziona end-to-end — chiedi del cambio camera della 203, l'AI consulta PMS + SOP, propone la 305, clicchi Conferma e il Quadro Camere + Housekeeping si aggiornano.

### Settimana 3 — Management Analytics, Hardening Air-Gapped & Showcase
- **Giorni 15–16**: Dashboard **Management Insights** (gap SOP / domande `unanswered`, volumi per turno/reparto, avvisi contratti in scadenza, coda approvazioni upgrade Manager, Audit Log filtrabile).
- **Giorni 17–18**: `docker-compose.prod.yml` air-gapped dietro nginx (rete `internal: true`, container non-root, header sicurezza + CSP), test automatico di isolamento rete in CI, test E2E **Playwright** sul flusso completo (login Front Desk → cambio camera 203→305 → login Back Office → verifica clausola contratto TO con apertura PDF).
- **Giorni 19–21**: `SECURITY.md` (threat model RAG/Agentic + nota compliance Art. 4 / GDPR), guida hardware/sizing per hotel (mini-PC CPU vs GPU 12–16 GB), README finale con diagramma architetturale e GIF di 30 secondi. Tag `v1.0`.

### Fase 4 — Estensioni Post-V1 (quando hai il primo hotel pilota)
- OCR locale (Tesseract) per vecchi contratti cartacei scansionati.
- Primo adapter PMS reale (es. Cloudbeds / Mews / Slope).
- Input vocale offline al front desk (`whisper.cpp`) per aprire ticket o cercare procedure senza togliere le mani dalla scrivania.

---

## Checklist di Presentazione (README Finale)
1. **Pitch in 2 righe** basato sulla tua esperienza reale in hotel + perché è 100% air-gapped.
2. **GIF di 30 secondi**: domanda cambio camera 203 → risposta con SOP + Action Card → click Conferma → camera 305 aggiornata + verifica clausola contratto TO con PDF aperto a pagina esatta.
3. **Diagramma architettura**: nginx → FastAPI + Worker → PostgreSQL (`pgvector` + FTS) + `llama-server` su rete Docker `internal: true`.
4. **Decisioni tecniche & compliance**: perché ricerca ibrida, perché ACL in SQL prima del retrieval, perché Human-in-the-Loop sui tool, perché analytics aggregati (Art. 4 Statuto dei Lavoratori / GDPR).
5. **Guida sizing hardware** (profilo CPU 16 GB RAM vs GPU consumer 12–16 GB) e comando singolo di avvio con `seed_demo`.

---

## Strategia di Sviluppo con Antigravity (Modelli, Orchestrator ed Effort)

Per mantenere alta la qualità architetturale senza sprecare quota sui task ripetitivi, scegli il modello in base al tipo di blocco su cui stai lavorando:

| Fase / Tipo di lavoro | Configurazione consigliata | Effort (Thinking) | Perché |
|-----------------------|---------------------------|-------------------|--------|
| **Scelte critiche & parti delicate** (schema DB + ACL SQL `pgvector`, Tool Calling + lock transazionale `PMSAdapter`, hardening air-gapped, security review, bug complessi) | **Gemini 4 Neon** *(o **Gemini 4 Carbon** per massima profondità architetturale)* — **senza Orchestrator** | **High** *(**Extra / `xhigh`** solo per design critici o debug ostici)* | Serve ragionamento continuo e zero sviste su sicurezza, concorrenza ed edge case. |
| **Implementazione feature multi-file** (endpoint FastAPI, schermate React + PDF viewer, `seed_demo`, test pytest/Vitest/Playwright, refactoring su più file) | **Orchestrator** *(Planner: **Gemini 4 Neon** + Executor: **Gemini 4 Hydrogen**)* | **Medium** *(o **High** sul planner per milestone grandi)* | Il planner tiene dritta l'architettura e i contratti API, mentre Hydrogen implementa e lancia i test più velocemente consumando meno quota. |
| **Task meccanici e rifiniture** (bozze SOP/contratti fittizi per `seed_demo`, micro-fix UI/CSS, README, traduzioni IT/EN, rename/pulizia) | **Gemini 4 Hydrogen** | **Low** / **Medium** | Rapido ed economico; inutile consumare quota di Neon/Carbon. |

> **Regola di controllo modello (per l'agente)**:
> Prima di iniziare un task sostanziale, verifica se il modello/effort attualmente attivo è coerente con la tabella sopra. **Se sto usando un modello inappropriato, farmelo notare esplicitamente prima di procedere** (con una riga breve e la configurazione consigliata).
