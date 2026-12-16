import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Clock, ExternalLink, FileText, Search } from "lucide-react";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  type DocumentCategory,
  documentFileUrl,
  type Role,
  searchDocuments,
} from "@/lib/api/client";

export const CATEGORY_LABELS: Record<DocumentCategory, string> = {
  sop: "SOP Front Desk",
  night_audit: "Night Audit",
  emergency: "Emergenze",
  contract_to: "Contratto TO",
  contract_corporate: "Corporate",
  contract_mice: "MICE / Gruppi",
  compliance: "Compliance",
  supplier: "Fornitori",
};

const QUICK_SUGGESTIONS: Record<Role, string[]> = {
  front_desk: ["Cambio camera", "Night Audit chiusura POS", "Tassa di soggiorno esenzioni"],
  back_office: ["Penali cancellazione TO", "Release date allotment", "Cambio camera"],
  manager: ["Penali cancellazione TO", "Night Audit chiusura POS", "Accordi fornitori"],
};

interface InstantSearchViewProps {
  propertyId: string;
  role: Role;
}

export function InstantSearchView({ propertyId, role }: InstantSearchViewProps) {
  const [inputQuery, setInputQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [category, setCategory] = useState<DocumentCategory | "">("");
  const [includeExpired, setIncludeExpired] = useState(false);

  const searchQuery = useQuery({
    queryKey: ["search", propertyId, submittedQuery, category, includeExpired],
    queryFn: () =>
      searchDocuments(propertyId, {
        q: submittedQuery,
        category: category || undefined,
        include_expired: includeExpired,
      }),
    enabled: submittedQuery.trim().length >= 2,
  });

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleaned = inputQuery.trim();
    if (cleaned.length >= 2) {
      setSubmittedQuery(cleaned);
    }
  }

  function runSuggestion(text: string) {
    setInputQuery(text);
    setSubmittedQuery(text);
  }

  const categoryChips: Array<{ value: DocumentCategory | ""; label: string }> = [
    { value: "", label: "Tutti i documenti" },
    { value: "sop", label: "SOP Turno" },
    { value: "night_audit", label: "Night Audit" },
    { value: "emergency", label: "Emergenze" },
    ...(role !== "front_desk"
      ? ([
          { value: "contract_to", label: "Contratti TO" },
          { value: "contract_corporate", label: "Corporate" },
          { value: "contract_mice", label: "MICE" },
        ] as const)
      : []),
  ];

  return (
    <section className="space-y-6">
      <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-stone-900">Ricerca Istantanea nei Documenti</h2>
        <p className="mt-1 text-sm text-stone-600">
          Trova subito procedure SOP, codici operativi o clausole contrattuali con riferimento
          diretto alla pagina.
        </p>

        <form className="mt-4 flex flex-col gap-3 sm:flex-row" onSubmit={handleSubmit}>
          <div className="relative flex-1">
            <Search
              className="pointer-events-none absolute left-3.5 top-1/2 h-5 w-5 -translate-y-1/2 text-stone-400"
              aria-hidden="true"
            />
            <input
              type="search"
              aria-label="Cerca nei documenti della struttura"
              value={inputQuery}
              onChange={(e) => setInputQuery(e.target.value)}
              placeholder="Es. chiusura POS, penale cancellazione Alpitour, tassa soggiorno..."
              className="w-full rounded-xl border border-stone-300 bg-white py-3 pl-11 pr-4 text-base text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/15"
            />
          </div>
          <Button type="submit" size="lg" disabled={inputQuery.trim().length < 2}>
            Cerca
          </Button>
        </form>

        <div className="mt-4 flex flex-wrap items-center gap-2">
          {categoryChips.map((chip) => {
            const active = category === chip.value;
            return (
              <button
                key={chip.value || "all"}
                type="button"
                onClick={() => setCategory(chip.value)}
                className={
                  active
                    ? "rounded-full bg-stone-900 px-3 py-1.5 text-xs font-medium text-stone-50"
                    : "rounded-full border border-stone-200 bg-stone-50 px-3 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-100"
                }
              >
                {chip.label}
              </button>
            );
          })}

          {role !== "front_desk" && (
            <label className="ml-auto inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-stone-700">
              <input
                type="checkbox"
                checked={includeExpired}
                onChange={(e) => setIncludeExpired(e.target.checked)}
                className="h-4 w-4 rounded border-stone-300 text-stone-900 focus:ring-stone-900"
              />
              Includi contratti scaduti
            </label>
          )}
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-stone-100 pt-3">
          <span className="text-xs text-stone-500">Ricerche frequenti:</span>
          {QUICK_SUGGESTIONS[role].map((suggestion) => (
            <button
              key={suggestion}
              type="button"
              onClick={() => runSuggestion(suggestion)}
              className="rounded-lg bg-stone-100 px-2.5 py-1 text-xs font-medium text-stone-700 hover:bg-stone-200"
            >
              {suggestion}
            </button>
          ))}
        </div>
      </div>

      {searchQuery.isFetching && (
        <p className="text-sm text-stone-600" role="status">
          Ricerca nei documenti della struttura...
        </p>
      )}

      {searchQuery.isError && (
        <div
          role="alert"
          className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800"
        >
          Errore durante la ricerca. Riprova tra qualche secondo.
        </div>
      )}

      {searchQuery.isSuccess && (
        <div className="space-y-3">
          <div className="flex items-center justify-between text-xs text-stone-500">
            <span>
              {searchQuery.data.total}{" "}
              {searchQuery.data.total === 1 ? "risultato trovato" : "risultati trovati"} per &ldquo;
              {searchQuery.data.query}&rdquo;
            </span>
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
              {searchQuery.data.latency_ms} ms
            </span>
          </div>

          {searchQuery.data.results.length === 0 ? (
            <div className="rounded-2xl border border-stone-200 bg-white p-8 text-center">
              <FileText className="mx-auto h-8 w-8 text-stone-400" aria-hidden="true" />
              <p className="mt-2 text-sm font-medium text-stone-800">
                Nessun riferimento trovato nei documenti attivi della struttura.
              </p>
              <p className="mt-1 text-xs text-stone-500">
                Prova con parole chiave diverse o verifica nell&apos;Archivio Documenti.
              </p>
            </div>
          ) : (
            <ul className="space-y-3">
              {searchQuery.data.results.map((hit) => (
                <li
                  key={hit.chunk_id}
                  className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="text-base font-semibold text-stone-900">
                          {hit.document_title}
                        </h3>
                        <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-medium text-stone-700">
                          {CATEGORY_LABELS[hit.category]}
                        </span>
                        {hit.partner_name && (
                          <span className="rounded-full bg-blue-50 px-2.5 py-0.5 text-xs font-medium text-blue-800">
                            {hit.partner_name}
                          </span>
                        )}
                        {hit.is_expired && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-900">
                            <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                            Contratto scaduto ({hit.valid_to})
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-xs text-stone-500">
                        [{hit.filename} · p. {hit.page_number}]
                      </p>
                    </div>

                    <a
                      href={documentFileUrl(propertyId, hit.document_id, hit.page_number)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-900 hover:bg-stone-100"
                    >
                      <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                      Apri documento (p. {hit.page_number})
                    </a>
                  </div>

                  <p className="mt-3 rounded-xl bg-stone-50 p-3.5 text-sm leading-relaxed text-stone-800">
                    {hit.excerpt}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
