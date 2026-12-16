---
description: Regole di scelta del modello, Orchestrator ed effort su questo repository e avviso automatico se il modello attivo è inappropriato.
---

# Regole di Scelta del Modello (Antigravity)

Prima di iniziare qualsiasi task sostanziale in questo repository, confronta il task con la tabella seguente e controlla il modello / effort attualmente in uso.

| Tipo di task | Configurazione consigliata | Effort |
|---|---|---|
| **Architettura, sicurezza & logica critica** (schema DB + ACL SQL `pgvector`, Tool Calling + lock transazionale `PMSAdapter`, auth/CSRF, hardening air-gapped, bug complessi) | **Gemini 4 Neon** *(o **Gemini 4 Carbon**)* — **senza Orchestrator** | **High** *(**Extra / `xhigh`** solo per design critici o debug ostici)* |
| **Implementazione feature multi-file** (endpoint FastAPI, schermate React + PDF viewer, `seed_demo`, test pytest/Vitest/Playwright, refactoring) | **Orchestrator** *(Planner: **Gemini 4 Neon** + Executor: **Gemini 4 Hydrogen**)* | **Medium** *(o **High** sul planner per milestone grandi)* |
| **Task meccanici e rifiniture** (bozze SOP/contratti demo, micro-fix UI/CSS, README, traduzioni IT/EN, pulizia/rename) | **Gemini 4 Hydrogen** | **Low** / **Medium** |

## Obbligo di avviso proattivo
Se il modello o l'effort attivo **non è appropriato** per il task richiesto, **avvisa esplicitamente l'utente in 1–2 righe prima di procedere**:
- **Modello sovradimensionato** (es. Neon High/Extra o Carbon su task meccanici, testi demo, README, piccoli fix UI): segnala lo spreco di quota e suggerisci di passare a **Gemini 4 Hydrogen (Low/Medium)** o **Orchestrator**.
- **Modello sottodimensionato** (es. Hydrogen o effort Low su ACL SQL, Tool Calling/concorrenza PMS, auth/CSRF, hardening air-gapped o debug complesso): segnala il rischio di errori sottili e suggerisci di passare a **Gemini 4 Neon (High/Extra)** o **Gemini 4 Carbon**.
