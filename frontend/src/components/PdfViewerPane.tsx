import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileText,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { getDocument, GlobalWorkerOptions, type PDFDocumentProxy } from "pdfjs-dist";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { type CitationResponse, documentFileUrl } from "@/lib/api/client";

// 100% local worker bundled by Vite (zero CDN calls, air-gapped compliant).
GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

interface PdfViewerPaneProps {
  propertyId: string;
  citation: CitationResponse | null;
  onClose?: () => void;
}

export function PdfViewerPane({ propertyId, citation, onClose }: PdfViewerPaneProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [pdfDoc, setPdfDoc] = useState<PDFDocumentProxy | null>(null);
  const [numPages, setNumPages] = useState<number>(0);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [scale, setScale] = useState<number>(1.15);
  const [loading, setLoading] = useState<boolean>(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const isPdf = citation?.filename.toLowerCase().endsWith(".pdf") ?? false;
  const documentId = citation?.document_id ?? null;
  const citedPage = citation?.page_number ?? 1;

  // Synchronize page number whenever a new citation is selected.
  useEffect(() => {
    setCurrentPage(citedPage);
  }, [documentId, citedPage]);

  // Load PDF binary from authenticated endpoint whenever documentId changes.
  useEffect(() => {
    if (!documentId || !isPdf) {
      setPdfDoc(null);
      setNumPages(0);
      setLoadError(null);
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setLoadError(null);

    const loadingTask = getDocument({
      url: documentFileUrl(propertyId, documentId),
      withCredentials: true,
    });

    loadingTask.promise
      .then((doc) => {
        if (cancelled) {
          return;
        }
        setPdfDoc(doc);
        setNumPages(doc.numPages);
        setLoading(false);
      })
      .catch(() => {
        if (!cancelled) {
          setPdfDoc(null);
          setNumPages(0);
          setLoadError("Impossibile caricare l'anteprima PDF. Usa 'Apri file' qui sopra.");
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
      void loadingTask.destroy();
    };
  }, [propertyId, documentId, isPdf]);

  // Render the selected page onto the canvas.
  useEffect(() => {
    if (!pdfDoc || !canvasRef.current) return;
    const targetPage = Math.min(Math.max(1, currentPage), pdfDoc.numPages);
    let cancelled = false;
    let renderTask: { cancel: () => void; promise: Promise<void> } | null = null;

    pdfDoc
      .getPage(targetPage)
      .then((page) => {
        if (cancelled || !canvasRef.current) return;
        const viewport = page.getViewport({ scale });
        const canvas = canvasRef.current;
        canvas.width = Math.floor(viewport.width);
        canvas.height = Math.floor(viewport.height);
        renderTask = page.render({ canvas, viewport });
        return renderTask.promise;
      })
      .catch(() => {
        // Ignore cancellation errors when page/zoom changes rapidly.
      });

    return () => {
      cancelled = true;
      renderTask?.cancel();
    };
  }, [pdfDoc, currentPage, scale]);

  if (!citation) {
    return (
      <aside className="flex h-full min-h-[420px] flex-col items-center justify-center rounded-2xl border border-dashed border-stone-300 bg-white p-8 text-center">
        <FileText className="h-10 w-10 text-stone-400" aria-hidden="true" />
        <h3 className="mt-3 text-base font-semibold text-stone-900">Verifica Documenti PDF</h3>
        <p className="mt-1.5 max-w-xs text-sm text-stone-600">
          Clicca su una citazione <span className="font-medium">[documento · p. N]</span> per
          aprire subito la pagina esatta qui a destra.
        </p>
      </aside>
    );
  }

  return (
    <aside
      aria-label="Viewer PDF documento citato"
      className="flex flex-col rounded-2xl border border-stone-200 bg-white shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-200 px-4 py-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-stone-900">
            {citation.document_title}
          </p>
          <p className="text-xs text-stone-500">
            [{citation.filename} · p. {citation.page_number}]
          </p>
        </div>
        <div className="flex items-center gap-2">
          <a
            href={documentFileUrl(propertyId, citation.document_id, currentPage)}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-2.5 py-1 text-xs font-medium text-stone-900 hover:bg-stone-100"
          >
            <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            Apri file
          </a>
          {onClose && (
            <Button variant="ghost" size="sm" onClick={onClose}>
              Chiudi
            </Button>
          )}
        </div>
      </div>

      {/* Highlighted cited excerpt bar */}
      <div className="border-b border-amber-200 bg-amber-50/80 px-4 py-3">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-amber-900">
          Estratto citato · Pagina {citation.page_number}
        </p>
        <p className="mt-1 text-xs leading-relaxed text-amber-950">{citation.excerpt}</p>
      </div>

      {isPdf ? (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 bg-stone-50 px-4 py-2 text-xs">
            <div className="flex items-center gap-1">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                disabled={currentPage <= 1}
                aria-label="Pagina precedente"
              >
                <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
              <span className="px-2 font-medium text-stone-700">
                Pagina {currentPage}
                {numPages > 0 ? ` / ${numPages}` : ""}
              </span>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setCurrentPage((p) => (numPages > 0 ? Math.min(numPages, p + 1) : p + 1))}
                disabled={numPages > 0 && currentPage >= numPages}
                aria-label="Pagina successiva"
              >
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            </div>

            <div className="flex items-center gap-1">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setScale((s) => Math.max(0.75, Number((s - 0.15).toFixed(2))))}
                aria-label="Riduci zoom"
              >
                <ZoomOut className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
              <span className="w-11 text-center font-medium text-stone-700">
                {Math.round(scale * 100)}%
              </span>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setScale((s) => Math.min(2.0, Number((s + 0.15).toFixed(2))))}
                aria-label="Aumenta zoom"
              >
                <ZoomIn className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            </div>
          </div>

          <div className="max-h-[560px] overflow-auto bg-stone-100 p-4">
            {loading && (
              <p className="py-12 text-center text-sm text-stone-600" role="status">
                Caricamento pagina {currentPage}...
              </p>
            )}
            {loadError && (
              <p className="py-8 text-center text-sm text-amber-800" role="alert">
                {loadError}
              </p>
            )}
            <canvas
              ref={canvasRef}
              className="mx-auto block rounded-md bg-white shadow-sm"
            />
          </div>
        </>
      ) : (
        <div className="p-5 text-sm text-stone-700">
          <p>
            Anteprima visuale disponibile per file PDF. Per questo documento (
            <span className="font-medium">{citation.filename}</span>) usa il pulsante{" "}
            <span className="font-medium">Apri file</span> o verifica l&apos;estratto evidenziato
            qui sopra.
          </p>
        </div>
      )}
    </aside>
  );
}
