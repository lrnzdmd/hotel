# Guida Utente — Hotel Copilot

Benvenuto in **Hotel Copilot**, l'assistente interno dell'hotel che funziona **al 100% in locale** (nessun dato degli ospiti o contratto aziendale esce verso servizi cloud).

Questa guida spiega passo passo come usare l'applicazione in base al tuo ruolo:
- [Parte 1: Accesso e Cambio Struttura](#parte-1-accesso-e-cambio-struttura)
- [Parte 2: Guida per lo Staff Operativo (Front Desk, Night Audit, Back Office)](#parte-2-guida-per-lo-staff-operativo)
- [Parte 3: Guida per la Direzione / Manager](#parte-3-guida-per-la-direzione--manager)

---

## Parte 1: Accesso e Cambio Struttura

1. **Login**: inserisci la tua **Email aziendale** e la **Password** fornite dalla Direzione e clicca su **Accedi**.
   - Per sicurezza, dopo 5 tentativi errati consecutivi il sistema blocca temporaneamente l'accesso per 60 secondi.
2. **Selettore Struttura (Multi-Hotel)**: se lavori su più alberghi del gruppo (es. *Grand Hotel Aurora* e *Boutique Villa Sole*), usa il menu **Struttura** in alto a destra per cambiare hotel in qualsiasi momento.
   - Ogni hotel mostra esclusivamente le proprie camere, documenti e ticket.
   - Il tuo ruolo può variare da un hotel all'altro (es. *Front Desk* in una struttura e *Manager* in un'altra).
3. **Esci**: a fine turno clicca su **Esci** in alto a destra per chiudere la sessione.

---

## Parte 2: Guida per lo Staff Operativo

### 1. Desk Copilot (Schermata Principale Split-Screen)
È lo strumento principale per lavorare velocemente durante il turno:

- **Scegli la modalità** (i pulsanti in alto nella chat):
  - **Assistente + PMS**: combina la ricerca nei manuali con le operazioni sulle camere (es. *"Sposta Mario Rossi dalla 203 in una camera pulita stessa categoria"* oppure *"Apri un ticket manutenzione per la camera 306"*).
  - **SOP Turno**: risponde solo consultando le procedure operative interne (Check-in, Tassa di soggiorno, Night Audit, Emergenze).
  - **Contratti B2B** *(visibile solo a Back Office e Direzione)*: interroga i contratti Tour Operator, Corporate e MICE attivi. Di default esclude i contratti scaduti; se ti serve consultare un vecchio contratto storico, spunta **Includi scaduti**.

- **Verifica la fonte sul Viewer PDF a destra**:
  - Sotto ogni risposta compaiono i badge cliccabili come `[SOP_FrontDesk_Aurora.pdf · p. 2]`.
  - Cliccando sul badge (o automaticamente alla prima citazione), il **Viewer PDF** a destra apre il documento originale alla pagina esatta e mostra in alto il riquadro evidenziato con l'estratto citato.
  - Se nessun documento attivo contiene la risposta, l'assistente te lo dice chiaramente (*"Non ho trovato riferimenti nei documenti attivi della struttura"*) invece di inventare una risposta.

- **Conferma a 1 Click delle Azioni sul PMS (Sicurezza Operativa)**:
  - L'assistente **non modifica mai nulla da solo** sul PMS.
  - Quando chiedi un cambio camera o l'apertura di un ticket, compare una **Scheda Azione** chiara (es. *"Sposta Mario Rossi da 203 → 305 · Categoria Standard · Avviso riassetto Housekeeping su 203"*).
  - Controlla i dettagli e clicca **`Conferma`** (oppure **`Annulla`** se non vuoi procedere).
  - Alla conferma:
    1. La prenotazione viene spostata sulla nuova camera (solo se è ancora libera e pulita).
    2. La vecchia camera viene segnata automaticamente **Da pulire (`dirty`)** e si apre un ticket per il reparto **Housekeeping**.
  - **Nota sugli Upgrade gratuiti**: se chiedi di spostare un ospite in una categoria superiore (es. da *Standard* a *Suite*), la scheda viene inviata automaticamente alla coda **In attesa Direzione**: solo un Manager potrà approvarla.

---

### 2. Ricerca Istantanea (< 50 ms, senza AI)
Perfetta quando hai l'ospite davanti al banco e vuoi trovare subito un codice PMS, una regola o una penale:
1. Apri la tab **Ricerca Istantanea**.
2. Scrivi la parola chiave o il codice (es. `TAX-EX-14`, `chiusura POS`, `Alpitour`).
3. Puoi filtrare per categoria (*SOP Turno*, *Night Audit*, *Emergenze*, e per il Back Office anche *Contratti TO / Corporate / MICE*).
4. Clicca **Apri documento (p. N)** su qualsiasi risultato per aprire il file originale alla pagina giusta.

---

### 3. Quadro Camere & Ticket Live
1. Apri la tab **Quadro Camere**.
2. In alto trovi il riepilogo immediato: **Camere occupate**, **Libere e pulite**, **Da pulire**, **Ticket aperti**.
3. Ogni riquadro camera mostra numero, categoria, stato pulizia, ospite attuale e data di check-out.
4. Puoi aggiornare lo stato pulizia direttamente dal menu a tendina della camera (*Pulita*, *Da pulire*, *In controllo*, *Fuori servizio*).
5. In basso trovi la lista **Ticket Housekeeping & Manutenzione**: puoi filtrare per reparto e aggiornare lo stato con **`Prendi in carico`** e **`Completa`**.

---

### 4. Archivio Documenti
- **Front Desk**: può consultare e aprire tutti i documenti operativi visibili al proprio ruolo (SOP, Night Audit, Emergenze). I contratti B2B riservati e gli accordi fornitori restano nascosti.
- **Back Office**: oltre a consultare i contratti B2B attivi/scaduti, può **caricare nuovi file** (PDF, DOCX, Markdown) compilando titolo, categoria, visibilità minima (*Front Desk* o *Back Office*), reparto, eventuale partner B2B e data di scadenza, oppure **archiviare** documenti obsoleti.

---

## Parte 3: Guida per la Direzione / Manager

Il ruolo **Manager / Direzione** ha accesso completo a tutte le funzioni operative viste sopra, più i seguenti strumenti riservati:

### 1. Gestione Documenti Riservati
- In **Archivio Documenti**, puoi caricare documenti con visibilità **Solo Direzione** (es. accordi fornitori, policy riservate) che non saranno mai visibili a Front Desk o Back Office né in chat né in ricerca.

### 2. Management Insights & Approvazioni
Apri la tab **Management Insights** (visibile solo ai Manager della struttura attiva):

1. **Coda Approvazioni Direzione**:
   - Mostra tutte le richieste di **upgrade gratuito** o eccezione proposte dal Front Desk.
   - Con un click su **`Approva ed esegui`** autorizzi ed esegui istantaneamente lo spostamento sul PMS; con **`Rifiuta`** annulli la richiesta.
2. **Flussi Operativi per Turno e Reparto**:
   - Puoi selezionare il periodo (**7 / 30 / 90 giorni**) e osservare i volumi di domande e azioni suddivisi per turno (**Mattina 06–14**, **Pomeriggio 14–22**, **Notte 22–06**) e per reparto.
   - **Privacy & Statuto dei Lavoratori (Art. 4 L. 300/1970)**: questa dashboard mostra **esclusivamente dati aggregati** — non esistono classifiche o punteggi sui singoli dipendenti.
3. **Gap Formativi & SOP Mancanti**:
   - Elenca in forma anonima le domande a cui l'assistente non ha trovato risposta nei documenti attivi (es. *"Procedura chiusura POS NEXI emergenza offline?"*), indicando reparto e turno.
   - Ti permette di capire esattamente quali nuove SOP scrivere o aggiornare prima dell'alta stagione.
4. **Salute Archivio Contratti (Scadenza ≤ 30 giorni)**:
   - Evidenzia in rosso i contratti/accordi già scaduti e in ambra quelli in scadenza entro 30 giorni.
5. **Audit Log di Sicurezza (Separato)**:
   - Tabella paginata e filtrabile dedicata esclusivamente alla tracciabilità di sicurezza (azioni PMS confermate/rifiutate e accessi ai documenti riservati), utile per verifiche interne e tutela aziendale.

---

## Account Demo Preconfigurati (`make seed-demo`)

Se hai avviato l'ambiente demo locale, puoi provare subito i diversi ruoli con la password **`HotelDemo2026!`**:

| Email | Ruolo | Strutture |
|---|---|---|
| `desk@aurora.it` | Front Desk | Grand Hotel Aurora |
| `backoffice@aurora.it` | Back Office | Grand Hotel Aurora + Boutique Villa Sole |
| `manager@aurora.it` | Manager / Direzione | Grand Hotel Aurora |
| `director@sole.it` | Manager / Direzione | Boutique Villa Sole |
