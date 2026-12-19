import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRightLeft,
  CalendarCog,
  CalendarPlus,
  CalendarX,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  CreditCard,
  Crown,
  LogIn,
  LogOut,
  MoonStar,
  type LucideIcon,
  Receipt,
  ShieldAlert,
  Undo2,
  Sparkles,
  UserX,
  Wrench,
  XCircle,
} from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  type ActionProposalResponse,
  type ActionProposalStatus,
  type ActionType,
  ApiError,
  confirmActionProposal,
  rejectActionProposal,
  type Role,
} from "@/lib/api/client";

const STATUS_META: Record<ActionProposalStatus, { label: string; badge: string }> = {
  proposed: { label: "Da confermare", badge: "bg-amber-100 text-amber-900" },
  pending_approval: { label: "In attesa Direzione", badge: "bg-purple-100 text-purple-900" },
  executed: { label: "Eseguita", badge: "bg-emerald-100 text-emerald-900" },
  rejected: { label: "Annullata", badge: "bg-stone-200 text-stone-700" },
  expired: { label: "Scaduta", badge: "bg-stone-200 text-stone-700" },
};

const ACTION_META: Record<ActionType, { label: string; icon: LucideIcon; iconClass?: string }> = {
  move_guest_room: { label: "Cambio Camera PMS", icon: ArrowRightLeft },
  request_upgrade_approval: {
    label: "Richiesta Upgrade Direzione",
    icon: Crown,
    iconClass: "text-purple-700",
  },
  create_ticket: { label: "Segnalazione Reparto", icon: Wrench },
  check_in: { label: "Check-in", icon: LogIn },
  check_out: { label: "Check-out", icon: LogOut },
  create_reservation: { label: "Nuova Prenotazione", icon: CalendarPlus },
  update_reservation: { label: "Modifica Prenotazione", icon: CalendarCog },
  cancel_reservation: { label: "Cancellazione Prenotazione", icon: CalendarX },
  mark_no_show: { label: "No Show", icon: UserX },
  late_checkout: { label: "Late Check-out", icon: Clock },
  post_folio_charge: { label: "Addebito sul Conto", icon: Receipt },
  record_payment: { label: "Incasso", icon: CreditCard },
  update_housekeeping: { label: "Stato Pulizia Camere", icon: Sparkles },
  update_ticket_status: { label: "Aggiornamento Segnalazione", icon: ClipboardCheck },
  folio_adjustment: { label: "Storno / Sconto sul Conto", icon: Undo2, iconClass: "text-amber-700" },
  close_business_day: { label: "Chiusura Giornata", icon: MoonStar },
};

interface ActionProposalCardProps {
  propertyId: string;
  role: Role;
  proposal: ActionProposalResponse;
  onUpdated?: (updated: ActionProposalResponse) => void;
}

export function ActionProposalCard({
  propertyId,
  role,
  proposal,
  onUpdated,
}: ActionProposalCardProps) {
  const queryClient = useQueryClient();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const invalidatePms = () => {
    // Copilot actions can touch rooms, reservations, folios, tickets and KPIs alike.
    void queryClient.invalidateQueries({ queryKey: ["pms"] });
    void queryClient.invalidateQueries({ queryKey: ["actions"] });
  };

  const confirmMutation = useMutation({
    mutationFn: () => confirmActionProposal(propertyId, proposal.id),
    onSuccess: (updated) => {
      setErrorMsg(null);
      invalidatePms();
      onUpdated?.(updated);
    },
    onError: (err) => {
      setErrorMsg(
        err instanceof ApiError ? err.detail : "Impossibile confermare l'azione sul PMS.",
      );
    },
  });

  const rejectMutation = useMutation({
    mutationFn: () => rejectActionProposal(propertyId, proposal.id),
    onSuccess: (updated) => {
      setErrorMsg(null);
      onUpdated?.(updated);
    },
    onError: (err) => {
      setErrorMsg(err instanceof ApiError ? err.detail : "Impossibile annullare la proposta.");
    },
  });

  const statusMeta = STATUS_META[proposal.status];
  const actionMeta = ACTION_META[proposal.action_type];
  const ActionIcon = actionMeta.icon;
  const isBusy = confirmMutation.isPending || rejectMutation.isPending;

  const canConfirm =
    proposal.status === "proposed" ||
    (proposal.status === "pending_approval" && role === "manager");
  const canReject = proposal.status === "proposed" || proposal.status === "pending_approval";

  return (
    <div className="rounded-xl border border-stone-200 bg-stone-50 p-4 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs font-semibold text-stone-800">
          <ActionIcon
            className={`h-4 w-4 ${actionMeta.iconClass ?? "text-stone-700"}`}
            aria-hidden="true"
          />
          <span>{actionMeta.label}</span>
        </div>

        <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${statusMeta.badge}`}>
          {statusMeta.label}
        </span>
      </div>

      <p className="mt-2 text-sm font-medium text-stone-900">{proposal.summary_text}</p>

      {proposal.status === "pending_approval" && role !== "manager" && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-purple-200 bg-purple-50 px-3 py-2 text-xs text-purple-900">
          <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            In attesa di approvazione della Direzione (Manager)
            {proposal.action_type === "request_upgrade_approval"
              ? " perché comporta un upgrade di categoria."
              : proposal.action_type === "folio_adjustment"
                ? " perché è uno sconto sul conto dell'ospite."
                : " perché applica una tariffa scontata."}
          </span>
        </div>
      )}

      {proposal.status === "executed" && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>Azione eseguita sul PMS e registrata nel log di sicurezza.</span>
        </div>
      )}

      {errorMsg && (
        <p role="alert" className="mt-2 text-xs font-medium text-red-700">
          {errorMsg}
        </p>
      )}

      {(canConfirm || canReject) && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {canConfirm && (
            <Button
              size="sm"
              disabled={isBusy}
              onClick={() => confirmMutation.mutate()}
            >
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              {proposal.status === "pending_approval" ? "Approva ed esegui" : "Conferma"}
            </Button>
          )}
          {canReject && (
            <Button
              variant="outline"
              size="sm"
              disabled={isBusy}
              onClick={() => rejectMutation.mutate()}
            >
              <XCircle className="h-4 w-4" aria-hidden="true" />
              {proposal.status === "pending_approval" ? "Rifiuta" : "Annulla"}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
