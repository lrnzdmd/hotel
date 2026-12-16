import {
  AlertCircle,
  BookOpen,
  FileCheck2,
  Loader2,
  MessageSquarePlus,
  Send,
  Sparkles,
  Wrench,
} from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { ActionProposalCard } from "@/components/ActionProposalCard";
import { PdfViewerPane } from "@/components/PdfViewerPane";
import { Button } from "@/components/ui/button";
import {
  type ActionProposalResponse,
  ApiError,
  type ChatMode,
  type CitationResponse,
  type Role,
  streamChat,
} from "@/lib/api/client";

interface ChatTurnItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: CitationResponse[];
  proposals: ActionProposalResponse[];
  unanswered?: boolean;
  latencyMs?: number;
}

const TOOL_LABELS: Record<string, string> = {
  search_hotel_docs: "Cerco nei documenti...",
  get_room_and_reservation: "Consulto camera e prenotazione PMS...",
  find_available_rooms: "Verifico camere libere e pulite...",
  propose_room_move: "Preparo scheda cambio camera...",
  propose_service_ticket: "Preparo segnalazione reparto...",
};

const QUICK_PROMPTS: Record<Role, string[]> = {
  front_desk: [
    "Sposta Mario Rossi dalla 203 in una camera pulita stessa categoria",
    "Procedura Night Audit chiusura POS",
    "Esenzioni tassa di soggiorno",
  ],
  back_office: [
    "Penali cancellazione e release date Alpitour 2026",
    "Tariffe corporate Acme Corp 2026",
    "Sposta Mario Rossi dalla 203 in una camera pulita stessa categoria",
  ],
  manager: [
    "Sposta Mario Rossi dalla 203 in una camera pulita stessa categoria",
    "Penali cancellazione e release date Alpitour 2026",
    "Sconto accordo fornitore lavanderia LindoTech",
  ],
};

interface DeskCopilotViewProps {
  propertyId: string;
  role: Role;
}

export function DeskCopilotView({ propertyId, role }: DeskCopilotViewProps) {
  const [mode, setMode] = useState<ChatMode>("assistant");
  const [includeExpired, setIncludeExpired] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatTurnItem[]>([]);
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [activeTool, setActiveTool] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<CitationResponse | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Reset chat session and PDF viewer when switching hotels or roles.
  useEffect(() => {
    abortRef.current?.abort();
    setSessionId(null);
    setMessages([]);
    setActiveCitation(null);
    setActiveTool(null);
    setErrorMsg(null);
    setIsStreaming(false);
    if (role === "front_desk" && mode === "contracts") {
      setMode("assistant");
    }
  }, [propertyId, role]); // eslint-disable-line react-hooks/exhaustive-deps

  function resetConversation() {
    abortRef.current?.abort();
    setSessionId(null);
    setMessages([]);
    setActiveCitation(null);
    setActiveTool(null);
    setErrorMsg(null);
    setIsStreaming(false);
  }

  async function sendPrompt(text: string) {
    const trimmed = text.trim();
    if (trimmed.length < 2 || isStreaming) return;

    setErrorMsg(null);
    setInput("");
    setIsStreaming(true);
    setActiveTool(null);

    const userMsgId = `u-${Date.now()}`;
    const assistantMsgId = `a-${Date.now()}`;

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: trimmed, citations: [], proposals: [] },
      { id: assistantMsgId, role: "assistant", content: "", citations: [], proposals: [] },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChat(
        propertyId,
        {
          message: trimmed,
          session_id: sessionId,
          mode,
          include_expired: role !== "front_desk" ? includeExpired : false,
        },
        (evt) => {
          if (evt.event === "session") {
            setSessionId(evt.data.session_id);
          } else if (evt.event === "tool_start") {
            setActiveTool(TOOL_LABELS[evt.data.tool_name] ?? "Consulto il sistema...");
          } else if (evt.event === "tool_result") {
            setActiveTool(null);
          } else if (evt.event === "token") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId ? { ...m, content: m.content + evt.data.delta } : m,
              ),
            );
          } else if (evt.event === "citations") {
            const cits = evt.data.citations;
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, citations: cits } : m)),
            );
            if (cits[0]) {
              setActiveCitation(cits[0]);
            }
          } else if (evt.event === "action_proposal") {
            const prop = evt.data.proposal;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId ? { ...m, proposals: [...m.proposals, prop] } : m,
              ),
            );
          } else if (evt.event === "done") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? {
                      ...m,
                      unanswered: evt.data.unanswered,
                      latencyMs: evt.data.latency_ms,
                    }
                  : m,
              ),
            );
          } else if (evt.event === "error") {
            setErrorMsg(evt.data.detail);
          }
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as { name?: string }).name === "AbortError") {
        return;
      }
      setErrorMsg(
        err instanceof ApiError
          ? err.detail
          : "Assistente AI locale momentaneamente non raggiungibile.",
      );
    } finally {
      setIsStreaming(false);
      setActiveTool(null);
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void sendPrompt(input);
  }

  function handleProposalUpdated(messageId: string, updated: ActionProposalResponse) {
    setMessages((prev) =>
      prev.map((m) =>
        m.id === messageId
          ? {
              ...m,
              proposals: m.proposals.map((p) => (p.id === updated.id ? updated : p)),
            }
          : m,
      ),
    );
  }

  const modeOptions: Array<{ value: ChatMode; label: string; icon: typeof Sparkles }> = [
    { value: "assistant", label: "Assistente + PMS", icon: Sparkles },
    { value: "sop", label: "SOP Turno", icon: BookOpen },
    ...(role !== "front_desk"
      ? [{ value: "contracts" as const, label: "Contratti B2B", icon: FileCheck2 }]
      : []),
  ];

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      {/* Left: Desk Copilot Chat & 1-click Action Cards */}
      <section className="flex flex-col rounded-2xl border border-stone-200 bg-white shadow-sm lg:col-span-7">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 px-5 py-4">
          <div>
            <h2 className="text-lg font-semibold text-stone-900">Desk Copilot</h2>
            <p className="text-xs text-stone-500">
              Procedure SOP, contratti e azioni guidate sul PMS con conferma a 1 click
            </p>
          </div>
          {messages.length > 0 && (
            <Button variant="outline" size="sm" onClick={resetConversation}>
              <MessageSquarePlus className="h-4 w-4" aria-hidden="true" />
              Nuova chat
            </Button>
          )}
        </div>

        {/* Mode selector */}
        <div className="flex flex-wrap items-center gap-2 border-b border-stone-100 bg-stone-50/70 px-5 py-3">
          {modeOptions.map((opt) => {
            const Icon = opt.icon;
            const active = mode === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                onClick={() => setMode(opt.value)}
                className={
                  active
                    ? "inline-flex items-center gap-1.5 rounded-full bg-stone-900 px-3 py-1.5 text-xs font-medium text-white"
                    : "inline-flex items-center gap-1.5 rounded-full border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-100"
                }
              >
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                {opt.label}
              </button>
            );
          })}

          {role !== "front_desk" && (
            <label className="ml-auto inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-stone-700">
              <input
                type="checkbox"
                checked={includeExpired}
                onChange={(e) => setIncludeExpired(e.target.checked)}
                className="h-4 w-4 rounded border-stone-300"
              />
              Includi scaduti
            </label>
          )}
        </div>

        {/* Conversation log */}
        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-5" style={{ minHeight: "340px" }}>
          {messages.length === 0 ? (
            <div className="space-y-4 py-4">
              <p className="text-sm text-stone-600">
                Chiedi qualsiasi procedura di reparto o operazione sul PMS in linguaggio naturale:
              </p>
              <div className="flex flex-wrap gap-2">
                {QUICK_PROMPTS[role].map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => void sendPrompt(prompt)}
                    className="rounded-xl border border-stone-200 bg-stone-50 px-3.5 py-2 text-left text-xs font-medium text-stone-800 hover:bg-stone-100"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((msg) => (
              <div
                key={msg.id}
                className={msg.role === "user" ? "flex justify-end" : "space-y-3"}
              >
                {msg.role === "user" ? (
                  <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-stone-900 px-4 py-2.5 text-sm text-stone-50">
                    {msg.content}
                  </div>
                ) : (
                  <div className="space-y-3 rounded-2xl border border-stone-200 bg-white p-4 shadow-2xs">
                    {msg.content ? (
                      <p className="whitespace-pre-wrap text-sm leading-relaxed text-stone-900">
                        {msg.content}
                      </p>
                    ) : (
                      isStreaming && (
                        <p className="flex items-center gap-2 text-xs text-stone-500">
                          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                          {activeTool ?? "Elaborazione risposta locale..."}
                        </p>
                      )
                    )}

                    {msg.unanswered && (
                      <div className="flex items-center gap-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">
                        <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                        <span>
                          Nessuna fonte attiva trovata — segnalato per aggiornamento SOP.
                        </span>
                      </div>
                    )}

                    {msg.citations.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5 pt-1">
                        {msg.citations.map((cit) => {
                          const selected =
                            activeCitation?.chunk_id === cit.chunk_id;
                          return (
                            <button
                              key={cit.chunk_id}
                              type="button"
                              onClick={() => setActiveCitation(cit)}
                              className={
                                selected
                                  ? "inline-flex items-center gap-1 rounded-lg bg-amber-200 px-2.5 py-1 text-xs font-semibold text-amber-950"
                                  : "inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1 text-xs font-medium text-stone-800 hover:bg-amber-50"
                              }
                            >
                              [{cit.filename} · p. {cit.page_number}]
                            </button>
                          );
                        })}
                      </div>
                    )}

                    {msg.proposals.length > 0 && (
                      <div className="space-y-2.5 pt-1">
                        {msg.proposals.map((prop) => (
                          <ActionProposalCard
                            key={prop.id}
                            propertyId={propertyId}
                            role={role}
                            proposal={prop}
                            onUpdated={(updated) => handleProposalUpdated(msg.id, updated)}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))
          )}

          {isStreaming && activeTool && (
            <div
              role="status"
              className="inline-flex items-center gap-2 rounded-full bg-stone-100 px-3 py-1 text-xs font-medium text-stone-700"
            >
              <Wrench className="h-3.5 w-3.5 animate-pulse" aria-hidden="true" />
              {activeTool}
            </div>
          )}

          {errorMsg && (
            <div
              role="alert"
              className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
            >
              {errorMsg}
            </div>
          )}
        </div>

        {/* Input bar */}
        <form
          onSubmit={handleSubmit}
          className="flex items-center gap-2 border-t border-stone-200 bg-stone-50 px-4 py-3"
        >
          <input
            type="text"
            aria-label="Chiedi a Desk Copilot"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Scrivi qui una domanda o un'operazione (es. sposta la 203)..."
            disabled={isStreaming}
            className="flex-1 rounded-xl border border-stone-300 bg-white px-4 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/15"
          />
          <Button type="submit" disabled={isStreaming || input.trim().length < 2}>
            <Send className="h-4 w-4" aria-hidden="true" />
            Invia
          </Button>
        </form>
      </section>

      {/* Right: Synchronized local PDF viewer */}
      <div className="lg:col-span-5">
        <PdfViewerPane
          propertyId={propertyId}
          citation={activeCitation}
          onClose={activeCitation ? () => setActiveCitation(null) : undefined}
        />
      </div>
    </div>
  );
}
