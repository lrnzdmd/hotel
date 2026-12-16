import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRightLeft,
  CheckCircle2,
  Crown,
  ShieldAlert,
  Wrench,
  XCircle,
} from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  type ActionProposalResponse,
  type ActionProposalStatus,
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
    void queryClient.invalidateQueries({ queryKey: ["pms", "rooms", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["pms", "tickets", propertyId] });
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
  const isBusy = confirmMutation.isPending || rejectMutation.isPending;

  const canConfirm =
    proposal.status === "proposed" ||
    (proposal.status === "pending_approval" && role === "manager");
  const canReject = proposal.status === "proposed" || proposal.status === "pending_approval";

  return (
    <div className="rounded-xl border border-stone-200 bg-stone-50 p-4 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs font-semibold text-stone-800">
          {proposal.action_type === "create_ticket" && (
            <Wrench className="h-4 w-4 text-stone-700" aria-hidden="true" />
          )}
          {proposal.action_type === "move_guest_room" && (
            <ArrowRightLeft className="h-4 w-4 text-stone-700" aria-hidden="true" />
          )}
          {proposal.action_type === "request_upgrade_approval" && (
            <Crown className="h-4 w-4 text-purple-700" aria-hidden="true" />
          )}
          <span>
            {proposal.action_type === "create_ticket" && "Segnalazione Reparto"}
            {proposal.action_type === "move_guest_room" && "Cambio Camera PMS"}
            {proposal.action_type === "request_upgrade_approval" && "Richiesta Upgrade Direzione"}
          </span>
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
            In attesa di approvazione della Direzione (Manager) perché comporta un upgrade di
            categoria.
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
