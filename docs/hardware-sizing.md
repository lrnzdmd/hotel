# Guida Hardware & Sizing per Hotel (100% Locale)

Hotel Copilot funziona interamente on-premise senza chiamate cloud. La scelta dell'hardware dipende dalla dimensione della struttura e dalla presenza o meno di una GPU dedicata.

---

## Profili Consigliati

### Profilo A — Mini-PC / Server Solo CPU (16 GB RAM)
Ideale per **1–2 hotel piccoli/medi** con budget contenuto (es. mini-PC Intel N100/i5/Ryzen 5, 16 GB RAM, SSD NVMe):

| Componente | Modello / Configurazione | RAM Stimata |
|---|---|---|
| `llama-embed` | `bge-m3-q8_0.gguf` (multilingua IT/EN, 1024 dim) | ~1.0 GB |
| `llama-chat` | Modello **3B–4B `Q4_K_M`** con supporto Tool Calling (es. Qwen 2.5 3B Instruct) | ~2.8–3.5 GB |
| PostgreSQL (`pgvector`) + Redis + FastAPI + Worker + Nginx | Container applicativi | ~1.5–2.0 GB |
| **Totale** | **~6–7 GB usati** (ampio margine su 16 GB RAM) | |

- **Latenza attesa**:
  - **Ricerca Istantanea** (senza LLM): **< 50 ms**
  - **Desk Copilot (risposta + tool calling)**: ~4–10 secondi su CPU moderna
- **Suggerimento operativo**: su hardware solo CPU, il personale Front Desk può usare la tab **Ricerca Istantanea** per consultazioni lampo durante il check-in e **Desk Copilot** per cambi camera o domande articolate.

---

### Profilo B — Workstation / Server con GPU Consumer 12–16 GB VRAM (Consigliato)
Ideale per **hotel 4–5 stelle ad alta affluenza o gruppi multi-struttura (2–10 hotel)** (es. NVIDIA RTX 3060 12 GB, RTX 4060 Ti 16 GB, RTX 4070/4080):

| Componente | Modello / Configurazione | VRAM / RAM Stimata |
|---|---|---|
| `llama-embed` | `bge-m3-q8_0.gguf` | ~1.0 GB |
| `llama-chat` | Modello **7B–8B `Q4_K_M`** con `--jinja` Tool Calling (es. Qwen 2.5 7B Instruct o Llama 3.1 8B Instruct) | ~5.0–6.0 GB + KV cache (`--ctx-size 16384`, ~1 GB: 24 tool PMS ≈ 3.6k token di prompt fisso) |
| Stack dati & app (`pgvector`, Redis, FastAPI, Worker, Nginx) | CPU / RAM di sistema (16–32 GB RAM consigliati) | ~2.0 GB RAM |

- **Latenza attesa**:
  - **Ricerca Istantanea**: **< 30 ms**
  - **Desk Copilot (streaming SSE + Tool Calling)**: **~1–2 secondi** al primo token.

---

## Preparazione dei Pesi `.gguf`

1. Scarica i pesi GGUF su una macchina autorizzata prima del deploy offline e copiali nella cartella `./models/` (montata in sola lettura `:ro` nei container):
   ```text
   models/
   ├── bge-m3-q8_0.gguf
   └── qwen2.5-7b-instruct-q4_k_m.gguf
   ```
2. Verifica i nomi file in `.env` (`LLAMA_EMBED_MODEL`, `LLAMA_CHAT_MODEL`, `LLAMA_CHAT_CTX_SIZE`).
3. I file `*.gguf` e `models/` sono esclusi da Git (`.gitignore`).

---

## Dimensionamento Disco & Backup

- **Database PostgreSQL (`postgres_prod_data`)**: ~100–500 MB per 1.000 documenti indicizzati (inclusi vettori HNSW `vector(1024)` e indici `tsvector`).
- **Archivio file caricati (`uploads_prod_data`)**: spazio proporzionale ai PDF/DOCX caricati (limite default `MAX_UPLOAD_MB=25`).
- **Backup consigliato**: snapshot giornaliero locale cifrato dei volumi `postgres_prod_data` e `uploads_prod_data` su NAS interno dell'hotel.
