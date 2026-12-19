import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  BadgeCheck,
  Camera,
  ImagePlus,
  Loader2,
  Pencil,
  ShieldCheck,
  Trash2,
  UserPlus,
} from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  ApiError,
  deleteGuest,
  type DocumentScanResponse,
  type GuestDocumentType,
  type GuestRegistrationRequest,
  type GuestRegistrationResponse,
  listGuests,
  type ReservationResponse,
  saveGuest,
  scanGuestDocument,
} from "@/lib/api/client";

const DOC_TYPE_LABELS: Record<GuestDocumentType, string> = {
  id_card: "Carta d'identità",
  passport: "Passaporto",
  driving_license: "Patente",
  residence_permit: "Permesso di soggiorno",
  other: "Altro documento",
};

const FIELD_KEYS = [
  "last_name",
  "first_name",
  "sex",
  "birth_date",
  "birth_place",
  "birth_country",
  "citizenship",
  "document_type",
  "document_number",
  "document_issuer",
  "document_expiry",
] as const;
type FieldKey = (typeof FIELD_KEYS)[number];

const FIELD_LABELS: Record<FieldKey, string> = {
  last_name: "Cognome",
  first_name: "Nome",
  sex: "Sesso",
  birth_date: "Data di nascita",
  birth_place: "Luogo di nascita",
  birth_country: "Stato di nascita",
  citizenship: "Cittadinanza",
  document_type: "Tipo documento",
  document_number: "Numero documento",
  document_issuer: "Rilasciato da",
  document_expiry: "Scadenza documento",
};

type FormState = Record<FieldKey, string> & { is_primary: boolean };

const EMPTY_FORM: FormState = {
  last_name: "",
  first_name: "",
  sex: "",
  birth_date: "",
  birth_place: "",
  birth_country: "",
  citizenship: "",
  document_type: "",
  document_number: "",
  document_issuer: "",
  document_expiry: "",
  is_primary: false,
};

function toForm(fields: Partial<Record<string, unknown>>, isPrimary: boolean): FormState {
  const form: FormState = { ...EMPTY_FORM, is_primary: isPrimary };
  for (const key of FIELD_KEYS) {
    const value = fields[key];
    form[key] = typeof value === "string" ? value : "";
  }
  return form;
}

function toRequest(form: FormState, source: "scan" | "manual"): GuestRegistrationRequest {
  const opt = (v: string) => (v.trim() === "" ? null : v.trim());
  return {
    last_name: form.last_name.trim(),
    first_name: form.first_name.trim(),
    sex: form.sex === "M" || form.sex === "F" ? form.sex : null,
    birth_date: opt(form.birth_date),
    birth_place: opt(form.birth_place),
    birth_country: opt(form.birth_country),
    citizenship: opt(form.citizenship),
    document_type: (opt(form.document_type) as GuestDocumentType | null) ?? null,
    document_number: opt(form.document_number),
    document_issuer: opt(form.document_issuer),
    document_expiry: opt(form.document_expiry),
    is_primary: form.is_primary,
    source,
  };
}

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [y, m, d] = iso.split("-");
  return `${d}/${m}/${y}`;
}

/** Shrink phone photos before upload (faster local reading); falls back to the original. */
async function shrinkImage(file: File, maxSide = 1600): Promise<Blob> {
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
    if (scale === 1) return file;
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, "image/jpeg", 0.9),
    );
    return blob ?? file;
  } catch {
    return file;
  }
}

// Only formats the server reads: on iPhone/iPad Safari then converts HEIC photos to JPEG.
const PHOTO_TYPES = "image/jpeg,image/png,image/webp";

function PhotoPicker({
  label,
  ariaLabel,
  file,
  onChange,
}: {
  label: string;
  ariaLabel: string;
  file: File | null;
  onChange: (file: File | null) => void;
}) {
  return (
    <div className="text-xs font-medium text-stone-700">
      <span>{label}</span>
      <label className="mt-1 flex cursor-pointer items-center gap-2 rounded-lg border-2 border-dashed border-stone-300 bg-white px-3 py-3 text-stone-700 hover:border-slate-500 hover:bg-stone-50">
        <ImagePlus className="h-5 w-5 shrink-0 text-slate-600" aria-hidden="true" />
        <span className="truncate">{file ? file.name : "Scegli foto o scatta"}</span>
        <input
          type="file"
          accept={PHOTO_TYPES}
          aria-label={ariaLabel}
          onChange={(e) => onChange(e.target.files?.[0] ?? null)}
          className="sr-only"
        />
      </label>
    </div>
  );
}

interface Props {
  propertyId: string;
  reservation: ReservationResponse;
}

export function GuestRegistrationPanel({ propertyId, reservation }: Props) {
  const queryClient = useQueryClient();
  const queryKey = ["guests", propertyId, reservation.id];
  const guestsQuery = useQuery({
    queryKey,
    queryFn: () => listGuests(propertyId, reservation.id),
  });
  const guests = guestsQuery.data ?? [];
  const expected = reservation.adults + reservation.children;

  const [editing, setEditing] = useState<GuestRegistrationResponse | "new" | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [source, setSource] = useState<"scan" | "manual">("manual");
  const [scan, setScan] = useState<DocumentScanResponse | null>(null);
  const [front, setFront] = useState<File | null>(null);
  const [back, setBack] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // The photo preview lives only in this browser tab and is released when no longer shown.
  useEffect(() => {
    if (!front) {
      setPreview(null);
      return;
    }
    const url = URL.createObjectURL(front);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [front]);

  function reset() {
    setEditing(null);
    setScan(null);
    setFront(null);
    setBack(null);
    setError(null);
    setForm(EMPTY_FORM);
  }

  const scanMutation = useMutation({
    mutationFn: async () => {
      if (!front) throw new Error("Carica la foto del documento.");
      const [f, b] = await Promise.all([shrinkImage(front), back ? shrinkImage(back) : null]);
      return scanGuestDocument(propertyId, reservation.id, f, b);
    },
    onSuccess: (result) => {
      setScan(result);
      setSource("scan");
      setForm(toForm(result.fields, guests.length === 0));
      setError(null);
    },
    onError: (err) => setError(err instanceof Error ? err.message : "Lettura non riuscita."),
  });

  const saveMutation = useMutation({
    mutationFn: () =>
      saveGuest(
        propertyId,
        reservation.id,
        toRequest(form, source),
        editing && editing !== "new" ? editing.id : undefined,
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey });
      reset();
    },
    onError: (err) =>
      setError(err instanceof ApiError || err instanceof Error ? err.message : "Errore."),
  });

  const deleteMutation = useMutation({
    mutationFn: (guestId: string) => deleteGuest(propertyId, reservation.id, guestId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey }),
  });

  function startNew() {
    reset();
    setEditing("new");
    setSource("manual");
    setForm({ ...EMPTY_FORM, is_primary: guests.length === 0 });
  }

  function startScan() {
    reset();
    setEditing("new");
    setSource("scan");
  }

  function startEdit(guest: GuestRegistrationResponse) {
    reset();
    setEditing(guest);
    setSource(guest.source);
    setForm(toForm(guest, guest.is_primary));
  }

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    saveMutation.mutate();
  }

  const verified = new Set(scan?.verified_fields ?? []);
  const purgeDate = guests[0]?.purge_after;
  const canAdd = guests.length < expected && reservation.status !== "cancelled";

  return (
    <div className="space-y-5">
      <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <p>
          La foto del documento viene letta sul server dell&apos;hotel e{" "}
          <strong>non viene salvata</strong>. Si conservano solo i dati per la schedina della
          Questura, cancellati in automatico
          {purgeDate ? ` il ${formatDate(purgeDate)}` : " dopo la partenza"}.
        </p>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-stone-900">
          Schede ospiti ({guests.length}/{expected})
        </h3>
        {canAdd && editing === null && (
          <div className="flex gap-2">
            <Button size="sm" onClick={startScan}>
              <Camera className="h-4 w-4" aria-hidden="true" />
              Scansiona documento
            </Button>
            <Button size="sm" variant="outline" onClick={startNew}>
              <UserPlus className="h-4 w-4" aria-hidden="true" />
              Compila a mano
            </Button>
          </div>
        )}
      </div>

      {guestsQuery.isPending && <p className="text-xs text-stone-500">Caricamento schede...</p>}
      {!guestsQuery.isPending && guests.length === 0 && editing === null && (
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          Nessuna scheda ospite: scansiona il documento al check-in.
        </p>
      )}

      <ul className="space-y-2">
        {guests.map((g) => (
          <li
            key={g.id}
            className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-stone-200 bg-white px-4 py-3"
          >
            <div className="min-w-0 text-xs text-stone-700">
              <p className="text-sm font-semibold text-stone-900">
                {g.last_name} {g.first_name}
                {g.is_primary && (
                  <span className="ml-2 rounded-full bg-slate-900 px-2 py-0.5 text-[10px] font-semibold text-white">
                    Capofamiglia
                  </span>
                )}
              </p>
              <p className="mt-0.5">
                {g.birth_date ? `Nato/a il ${formatDate(g.birth_date)}` : "Data di nascita —"}
                {g.birth_place ? ` a ${g.birth_place}` : ""}
                {g.citizenship ? ` · ${g.citizenship}` : ""}
              </p>
              {g.document_type && (
                <p className="mt-0.5 text-stone-500">
                  {DOC_TYPE_LABELS[g.document_type]} {g.document_number ?? ""}
                  {g.document_expiry ? ` · scade il ${formatDate(g.document_expiry)}` : ""}
                </p>
              )}
              {g.missing_fields.length > 0 && (
                <p className="mt-1 font-medium text-amber-700">
                  Mancano:{" "}
                  {g.missing_fields.map((f) => FIELD_LABELS[f as FieldKey] ?? f).join(", ")}
                </p>
              )}
            </div>
            <div className="flex gap-1.5">
              <Button
                size="sm"
                variant="outline"
                onClick={() => startEdit(g)}
                aria-label={`Modifica scheda ${g.last_name}`}
              >
                <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={deleteMutation.isPending}
                onClick={() => deleteMutation.mutate(g.id)}
                aria-label={`Elimina scheda ${g.last_name}`}
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            </div>
          </li>
        ))}
      </ul>

      {editing !== null && source === "scan" && !scan && (
        <div className="space-y-3 rounded-xl border border-stone-200 bg-stone-50 p-4">
          <p className="text-xs text-stone-700">
            Fotografa o carica il documento. Per la carta d&apos;identità carica anche il retro: con
            le righe &lt;&lt;&lt; i dati vengono verificati in automatico.
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <PhotoPicker
              label="Fronte (o pagina con la foto)"
              ariaLabel="Foto fronte documento"
              file={front}
              onChange={setFront}
            />
            <PhotoPicker
              label="Retro (facoltativo)"
              ariaLabel="Foto retro documento"
              file={back}
              onChange={setBack}
            />
          </div>
          {error && (
            <p role="alert" className="text-xs text-red-700">
              {error}
            </p>
          )}
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={!front || scanMutation.isPending}
              onClick={() => scanMutation.mutate()}
            >
              {scanMutation.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <Camera className="h-4 w-4" aria-hidden="true" />
              )}
              {scanMutation.isPending ? "Lettura in corso..." : "Leggi documento"}
            </Button>
            <Button size="sm" variant="outline" onClick={reset}>
              Annulla
            </Button>
          </div>
        </div>
      )}

      {editing !== null && (source === "manual" || scan || editing !== "new") && (
        <form
          onSubmit={handleSubmit}
          className="space-y-4 rounded-xl border border-stone-200 bg-white p-4"
          aria-label="Scheda ospite"
        >
          {scan && (
            <div className="space-y-1.5">
              {scan.mrz_valid ? (
                <p className="flex items-center gap-1.5 text-xs font-medium text-emerald-700">
                  <BadgeCheck className="h-4 w-4" aria-hidden="true" />
                  Dati verificati con la banda di lettura ottica: controlla solo i campi senza
                  spunta.
                </p>
              ) : null}
              {scan.warnings.map((w) => (
                <p
                  key={w}
                  className="flex items-start gap-1.5 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900"
                >
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  {w}
                </p>
              ))}
            </div>
          )}

          <div className={preview && scan ? "grid gap-4 md:grid-cols-[180px_1fr]" : ""}>
            {preview && scan && (
              <img
                src={preview}
                alt="Documento caricato"
                className="w-full rounded-lg border border-stone-200 object-contain"
              />
            )}
            <div className="grid gap-3 sm:grid-cols-2">
              {FIELD_KEYS.map((key) => {
                const label = FIELD_LABELS[key];
                const isVerified = verified.has(key);
                const needsCheck = scan !== null && !isVerified && form[key] !== "";
                const inputClass = `mt-1 w-full rounded-lg border px-3 py-2 text-xs ${
                  isVerified
                    ? "border-emerald-300 bg-emerald-50"
                    : needsCheck
                      ? "border-amber-300 bg-amber-50/40"
                      : "border-stone-300 bg-white"
                }`;
                return (
                  <label key={key} className="block text-xs font-medium text-stone-700">
                    <span className="flex items-center gap-1">
                      {label}
                      {isVerified && (
                        <BadgeCheck
                          className="h-3.5 w-3.5 text-emerald-600"
                          aria-label="verificato"
                        />
                      )}
                    </span>
                    {key === "sex" ? (
                      <select
                        value={form.sex}
                        onChange={(e) => setForm({ ...form, sex: e.target.value })}
                        className={inputClass}
                      >
                        <option value="">—</option>
                        <option value="F">F</option>
                        <option value="M">M</option>
                      </select>
                    ) : key === "document_type" ? (
                      <select
                        value={form.document_type}
                        onChange={(e) => setForm({ ...form, document_type: e.target.value })}
                        className={inputClass}
                      >
                        <option value="">—</option>
                        {Object.entries(DOC_TYPE_LABELS).map(([value, text]) => (
                          <option key={value} value={value}>
                            {text}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        type={key.endsWith("_date") || key === "document_expiry" ? "date" : "text"}
                        required={key === "last_name" || key === "first_name"}
                        value={form[key]}
                        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                        className={inputClass}
                      />
                    )}
                  </label>
                );
              })}
              <label className="flex items-center gap-2 text-xs font-medium text-stone-700 sm:col-span-2">
                <input
                  type="checkbox"
                  checked={form.is_primary}
                  onChange={(e) => setForm({ ...form, is_primary: e.target.checked })}
                />
                Capofamiglia / ospite principale (serve il documento)
              </label>
            </div>
          </div>

          {error && (
            <p role="alert" className="text-xs text-red-700">
              {error}
            </p>
          )}
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={saveMutation.isPending}>
              <BadgeCheck className="h-4 w-4" aria-hidden="true" />
              Conferma e salva scheda
            </Button>
            <Button type="button" size="sm" variant="outline" onClick={reset}>
              Annulla
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
