---
description: Vincoli non negoziabili di sicurezza air-gapped, ACL SQL-first, Tool Calling Human-in-the-Loop e compliance legale (Art. 4 Statuto dei Lavoratori / GDPR).
---

# Regole Non Negoziabili di Sicurezza e Compliance

1. **Air-Gapped by Design**:
   - Nessuna chiamata HTTP/DNS verso API cloud o Internet a runtime.
   - In produzione (`docker-compose.prod.yml`), backend, worker, DB e `llama-server` girano su rete Docker `internal: true`; i pesi `.gguf` sono montati in sola lettura (`:ro`).
2. **Multi-Property Isolation (`404`, mai `403`)**:
   - Ogni query è filtrata per `property_id` derivato dalla membership dell'utente autenticato.
   - Richieste cross-property restituiscono sempre `404 Not Found` per impedire enumerazione di ID.
3. **ACL SQL-First (Anti-Data-Leak & Prompt Injection)**:
   - I permessi di ruolo/reparto (`min_role`) e la validità temporale dei contratti (`valid_to`) devono essere filtrati nella **`WHERE` SQL di PostgreSQL PRIMA del ranking `pgvector`/`tsvector`**.
   - Mai affidare al prompt LLM il compito di nascondere documenti riservati.
4. **Human-in-the-Loop Obbligatorio sui Tool PMS**:
   - L'LLM non può **mai** eseguire scritture dirette sul PMS in autonomia.
   - Ogni tool di scrittura (`propose_room_move`, `propose_service_ticket`) crea una `ActionProposal`; l'esecuzione avviene solo dopo click esplicito umano su `/confirm`, con rivalidazione RBAC, lock transazionale e idempotency key lato server.
   - Azioni sensibili (es. upgrade gratuiti, sconti, eccezioni) richiedono approvazione di un `manager`.
5. **Auth & Upload Sicuri**:
   - Sessioni con cookie `HttpOnly`, `SameSite=Lax`, `Secure` (fuori dev) + CSRF su tutte le richieste unsafe (incluse login/logout). Niente token in `localStorage`.
   - Upload PDF/DOCX/MD validati via magic bytes e limiti di dimensione, salvati con nomi UUID fuori da route statiche, serviti solo dietro endpoint autenticati con `X-Content-Type-Options: nosniff`.
6. **Compliance Lavoro & GDPR (Management Analytics)**:
   - **Vietato** implementare classifiche, punteggi o metriche di rendimento individuale per singolo dipendente (Art. 4 L. 300/1970 Statuto dei Lavoratori + GDPR).
   - La dashboard Management espone **solo dati aggregati** (per struttura, reparto, fascia oraria/turno, gap SOP, domande senza risposta, contratti in scadenza).
   - L'`AuditEvent` nominativo è consentito esclusivamente per tracciabilità di sicurezza (azioni PMS confermate, accessi a documenti riservati).
