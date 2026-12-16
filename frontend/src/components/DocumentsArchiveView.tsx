import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Archive,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileUp,
  Loader2,
  XCircle,
} from "lucide-react";
import { type FormEvent, useState } from "react";

import { CATEGORY_LABELS } from "@/components/InstantSearchView";
import { formatRoleLabel } from "@/components/PropertySelector";
import { Button } from "@/components/ui/button";
import {
  ApiError,
  archiveDocument,
  type DocumentCategory,
  type DocumentStatus,
  documentFileUrl,
  listDocuments,
  type Role,
  uploadDocument,
} from "@/lib/api/client";

const STATUS_BADGE: Record<DocumentStatus, { label: string; className: string }> = {
  pending: { label: "In coda", className: "bg-stone-100 text-stone-700" },
  indexing: { label: "Indicizzazione...", className: "bg-blue-50 text-blue-800" },
  ready: { label: "Pronto", className: "bg-emerald-50 text-emerald-800" },
  failed: { label: "Errore", className: "bg-red-50 text-red-800" },
};

interface DocumentsArchiveViewProps {
  propertyId: string;
  role: Role;
}

export function DocumentsArchiveView({ propertyId, role }: DocumentsArchiveViewProps) {
  const queryClient = useQueryClient();
  const canManageDocs = role === "back_office" || role === "manager";

  const [includeExpired, setIncludeExpired] = useState(true);
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState<DocumentCategory>("sop");
  const [minRole, setMinRole] = useState<Role>("front_desk");
  const [department, setDepartment] = useState("front_desk");
  const [partnerName, setPartnerName] = useState("");
  const [validTo, setValidTo] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const docsQuery = useQuery({
    queryKey: ["documents", propertyId, includeExpired],
    queryFn: () => listDocuments(propertyId, { include_expired: includeExpired }),
    refetchInterval: (query) => {
      const items = query.state.data;
      if (!items) return false;
      return items.some((d) => d.status === "pending" || d.status === "indexing") ? 2000 : false;
    },
  });

  const uploadMutation = useMutation({
    mutationFn: (formData: FormData) => uploadDocument(propertyId, formData),
    onSuccess: () => {
      setTitle("");
      setPartnerName("");
      setValidTo("");
      setSelectedFile(null);
      setUploadError(null);
      void queryClient.invalidateQueries({ queryKey: ["documents", propertyId] });
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setUploadError(err.detail);
      } else {
        setUploadError("Errore durante il caricamento del file.");
      }
    },
  });

  const archiveMutation = useMutation({
    mutationFn: (documentId: string) => archiveDocument(propertyId, documentId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["documents", propertyId] });
    },
  });

  function handleUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedFile) {
      setUploadError("Seleziona un file PDF, DOCX o Markdown da caricare.");
      return;
    }
    setUploadError(null);
    const formData = new FormData();
    formData.append("file", selectedFile);
    formData.append("title", title.trim() || selectedFile.name);
    formData.append("category", category);
    formData.append("min_role", minRole);
    formData.append("department", department.trim() || "front_desk");
    if (partnerName.trim()) formData.append("partner_name", partnerName.trim());
    if (validTo) formData.append("valid_to", validTo);
    uploadMutation.mutate(formData);
  }

  return (
    <section className="space-y-6">
      {canManageDocs && (
        <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
          <div className="flex items-center gap-2">
            <FileUp className="h-5 w-5 text-stone-700" aria-hidden="true" />
            <h2 className="text-lg font-semibold text-stone-900">Carica documento o contratto</h2>
          </div>
          <p className="mt-1 text-sm text-stone-600">
            Formati supportati: PDF, DOCX e Markdown. Il documento viene indicizzato in locale e
            reso subito ricercabile secondo il ruolo scelto.
          </p>

          <form className="mt-5 grid gap-4 sm:grid-cols-2" onSubmit={handleUpload}>
            <div className="sm:col-span-2">
              <label htmlFor="doc-file" className="block text-sm font-medium text-stone-800">
                File (PDF, DOCX, MD)
              </label>
              <input
                id="doc-file"
                type="file"
                accept=".pdf,.docx,.md,.markdown"
                onChange={(e) => {
                  const file = e.target.files?.[0] ?? null;
                  setSelectedFile(file);
                  if (file && !title) {
                    setTitle(file.name.replace(/\.[^.]+$/, ""));
                  }
                }}
                className="mt-1.5 block w-full rounded-lg border border-dashed border-stone-300 bg-stone-50 px-3.5 py-3 text-sm text-stone-700 file:mr-3 file:rounded-md file:border-0 file:bg-stone-900 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-white hover:file:bg-stone-800"
              />
            </div>

            <div>
              <label htmlFor="doc-title" className="block text-sm font-medium text-stone-800">
                Titolo documento
              </label>
              <input
                id="doc-title"
                type="text"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Es. Contratto Alpitour Estate 2026"
                className="mt-1.5 block w-full rounded-lg border border-stone-300 px-3 py-2 text-sm text-stone-900"
              />
            </div>

            <div>
              <label htmlFor="doc-category" className="block text-sm font-medium text-stone-800">
                Categoria
              </label>
              <select
                id="doc-category"
                value={category}
                onChange={(e) => setCategory(e.target.value as DocumentCategory)}
                className="mt-1.5 block w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900"
              >
                {Object.entries(CATEGORY_LABELS).map(([val, label]) => (
                  <option key={val} value={val}>
                    {label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="doc-min-role" className="block text-sm font-medium text-stone-800">
                Visibilità minima
              </label>
              <select
                id="doc-min-role"
                value={minRole}
                onChange={(e) => setMinRole(e.target.value as Role)}
                className="mt-1.5 block w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900"
              >
                <option value="front_desk">Front Desk (tutto lo staff)</option>
                <option value="back_office">Back Office e Direzione</option>
                {role === "manager" && <option value="manager">Solo Direzione</option>}
              </select>
            </div>

            <div>
              <label htmlFor="doc-dept" className="block text-sm font-medium text-stone-800">
                Reparto
              </label>
              <input
                id="doc-dept"
                type="text"
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
                placeholder="front_desk / booking / sales"
                className="mt-1.5 block w-full rounded-lg border border-stone-300 px-3 py-2 text-sm text-stone-900"
              />
            </div>

            <div>
              <label htmlFor="doc-partner" className="block text-sm font-medium text-stone-800">
                Partner B2B (opzionale)
              </label>
              <input
                id="doc-partner"
                type="text"
                value={partnerName}
                onChange={(e) => setPartnerName(e.target.value)}
                placeholder="Es. Alpitour, Acme Corp"
                className="mt-1.5 block w-full rounded-lg border border-stone-300 px-3 py-2 text-sm text-stone-900"
              />
            </div>

            <div>
              <label htmlFor="doc-valid-to" className="block text-sm font-medium text-stone-800">
                Data scadenza (opzionale)
              </label>
              <input
                id="doc-valid-to"
                type="date"
                value={validTo}
                onChange={(e) => setValidTo(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-stone-300 px-3 py-2 text-sm text-stone-900"
              />
            </div>

            {uploadError && (
              <div
                role="alert"
                className="rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-800 sm:col-span-2"
              >
                {uploadError}
              </div>
            )}

            <div className="sm:col-span-2">
              <Button type="submit" disabled={uploadMutation.isPending}>
                <FileUp className="h-4 w-4" aria-hidden="true" />
                {uploadMutation.isPending ? "Caricamento..." : "Carica e indicizza"}
              </Button>
            </div>
          </form>
        </div>
      )}

      <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-stone-900">Archivio Documenti</h2>
            <p className="text-xs text-stone-500">
              Visualizzi solo i documenti autorizzati per il tuo ruolo ({formatRoleLabel(role)}).
            </p>
          </div>
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-stone-700">
            <input
              type="checkbox"
              checked={includeExpired}
              onChange={(e) => setIncludeExpired(e.target.checked)}
              className="h-4 w-4 rounded border-stone-300 text-stone-900"
            />
            Mostra anche scaduti
          </label>
        </div>

        {docsQuery.isPending && <p className="mt-4 text-sm text-stone-600">Caricamento archivio...</p>}

        {docsQuery.isSuccess && docsQuery.data.length === 0 && (
          <p className="mt-4 rounded-xl bg-stone-50 p-6 text-center text-sm text-stone-600">
            Nessun documento presente in archivio per questa struttura.
          </p>
        )}

        {docsQuery.isSuccess && docsQuery.data.length > 0 && (
          <ul className="mt-4 divide-y divide-stone-100">
            {docsQuery.data.map((doc) => {
              const statusStyle = STATUS_BADGE[doc.status];
              return (
                <li
                  key={doc.id}
                  className="flex flex-wrap items-center justify-between gap-4 py-4"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-medium text-stone-900">{doc.title}</p>
                      <span className="rounded-full bg-stone-100 px-2 py-0.5 text-xs text-stone-700">
                        {CATEGORY_LABELS[doc.category]}
                      </span>
                      <span className="rounded-full bg-stone-100 px-2 py-0.5 text-xs text-stone-600">
                        {formatRoleLabel(doc.min_role)}
                      </span>
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${statusStyle.className}`}
                      >
                        {doc.status === "ready" && (
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                        )}
                        {doc.status === "indexing" && (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                        )}
                        {doc.status === "pending" && (
                          <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                        )}
                        {doc.status === "failed" && (
                          <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                        )}
                        {statusStyle.label}
                      </span>
                      {doc.is_expired && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900">
                          <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                          Scaduto ({doc.valid_to})
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-xs text-stone-500">
                      {doc.filename}
                      {doc.page_count > 0 ? ` · ${doc.page_count} pagine` : ""}
                      {doc.partner_name ? ` · Partner: ${doc.partner_name}` : ""}
                      {doc.valid_to && !doc.is_expired ? ` · Valido fino al ${doc.valid_to}` : ""}
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    <a
                      href={documentFileUrl(propertyId, doc.id)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-900 hover:bg-stone-100"
                    >
                      <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                      Apri
                    </a>
                    {canManageDocs && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => archiveMutation.mutate(doc.id)}
                        disabled={archiveMutation.isPending}
                      >
                        <Archive className="h-3.5 w-3.5" aria-hidden="true" />
                        Archivia
                      </Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
