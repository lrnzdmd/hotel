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
import { type Messages, useI18n } from "@/i18n";

const STATUS_BADGE: Record<DocumentStatus, { label: (m: Messages) => string; className: string }> =
  {
    pending: { label: (m) => m.documents.statusPending, className: "bg-stone-100 text-stone-700" },
    indexing: { label: (m) => m.documents.statusIndexing, className: "bg-blue-50 text-blue-800" },
    ready: { label: (m) => m.documents.statusReady, className: "bg-emerald-50 text-emerald-800" },
    failed: { label: (m) => m.documents.statusFailed, className: "bg-red-50 text-red-800" },
  };

interface DocumentsArchiveViewProps {
  propertyId: string;
  role: Role;
}

export function DocumentsArchiveView({ propertyId, role }: DocumentsArchiveViewProps) {
  const { m } = useI18n();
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
        setUploadError(m.documents.uploadError);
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
      setUploadError(m.documents.noFile);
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
            <h2 className="text-lg font-semibold text-stone-900">{m.documents.uploadTitle}</h2>
          </div>
          <p className="mt-1 text-sm text-stone-600">{m.documents.uploadIntro}</p>

          <form className="mt-5 grid gap-4 sm:grid-cols-2" onSubmit={handleUpload}>
            <div className="sm:col-span-2">
              <label htmlFor="doc-file" className="block text-sm font-medium text-stone-800">
                {m.documents.file}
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
                {m.documents.docTitle}
              </label>
              <input
                id="doc-title"
                type="text"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder={m.documents.docTitlePlaceholder}
                className="mt-1.5 block w-full rounded-lg border border-stone-300 px-3 py-2 text-sm text-stone-900"
              />
            </div>

            <div>
              <label htmlFor="doc-category" className="block text-sm font-medium text-stone-800">
                {m.documents.category}
              </label>
              <select
                id="doc-category"
                value={category}
                onChange={(e) => setCategory(e.target.value as DocumentCategory)}
                className="mt-1.5 block w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900"
              >
                {Object.entries(m.docCategories).map(([val, label]) => (
                  <option key={val} value={val}>
                    {label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="doc-min-role" className="block text-sm font-medium text-stone-800">
                {m.documents.minRole}
              </label>
              <select
                id="doc-min-role"
                value={minRole}
                onChange={(e) => setMinRole(e.target.value as Role)}
                className="mt-1.5 block w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900"
              >
                <option value="front_desk">{m.documents.roleAll}</option>
                <option value="back_office">{m.documents.roleBackOffice}</option>
                {role === "manager" && <option value="manager">{m.documents.roleManager}</option>}
              </select>
            </div>

            <div>
              <label htmlFor="doc-dept" className="block text-sm font-medium text-stone-800">
                {m.documents.department}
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
                {m.documents.partner}
              </label>
              <input
                id="doc-partner"
                type="text"
                value={partnerName}
                onChange={(e) => setPartnerName(e.target.value)}
                placeholder={m.documents.partnerPlaceholder}
                className="mt-1.5 block w-full rounded-lg border border-stone-300 px-3 py-2 text-sm text-stone-900"
              />
            </div>

            <div>
              <label htmlFor="doc-valid-to" className="block text-sm font-medium text-stone-800">
                {m.documents.validTo}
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
                {uploadMutation.isPending ? m.documents.uploading : m.documents.upload}
              </Button>
            </div>
          </form>
        </div>
      )}

      <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-stone-900">{m.documents.archiveTitle}</h2>
            <p className="text-xs text-stone-500">{m.documents.visibleForRole(m.roles[role])}</p>
          </div>
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-stone-700">
            <input
              type="checkbox"
              checked={includeExpired}
              onChange={(e) => setIncludeExpired(e.target.checked)}
              className="h-4 w-4 rounded border-stone-300 text-stone-900"
            />
            {m.documents.showExpired}
          </label>
        </div>

        {docsQuery.isPending && (
          <p className="mt-4 text-sm text-stone-600">{m.documents.loadingArchive}</p>
        )}

        {docsQuery.isSuccess && docsQuery.data.length === 0 && (
          <p className="mt-4 rounded-xl bg-stone-50 p-6 text-center text-sm text-stone-600">
            {m.documents.empty}
          </p>
        )}

        {docsQuery.isSuccess && docsQuery.data.length > 0 && (
          <ul className="mt-4 divide-y divide-stone-100">
            {docsQuery.data.map((doc) => {
              const statusStyle = STATUS_BADGE[doc.status];
              return (
                <li key={doc.id} className="flex flex-wrap items-center justify-between gap-4 py-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-medium text-stone-900">{doc.title}</p>
                      <span className="rounded-full bg-stone-100 px-2 py-0.5 text-xs text-stone-700">
                        {m.docCategories[doc.category]}
                      </span>
                      <span className="rounded-full bg-stone-100 px-2 py-0.5 text-xs text-stone-600">
                        {m.roles[doc.min_role]}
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
                        {statusStyle.label(m)}
                      </span>
                      {doc.is_expired && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900">
                          <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                          {m.documents.expired(doc.valid_to ?? "")}
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-xs text-stone-500">
                      {doc.filename}
                      {doc.page_count > 0 ? m.documents.pages(doc.page_count) : ""}
                      {doc.partner_name ? m.documents.partnerInfo(doc.partner_name) : ""}
                      {doc.valid_to && !doc.is_expired ? m.documents.validUntil(doc.valid_to) : ""}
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
                      {m.documents.open}
                    </a>
                    {canManageDocs && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => archiveMutation.mutate(doc.id)}
                        disabled={archiveMutation.isPending}
                      >
                        <Archive className="h-3.5 w-3.5" aria-hidden="true" />
                        {m.documents.archive}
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
