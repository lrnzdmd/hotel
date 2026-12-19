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
import { useI18n } from "@/i18n";

const STATUS_BADGE: Record<ActionProposalStatus, string> = {
  proposed: "bg-amber-100 text-amber-900",
  pending_approval: "bg-purple-100 text-purple-900",
  executed: "bg-emerald-100 text-emerald-900",
  rejected: "bg-stone-200 text-stone-700",
  expired: "bg-stone-200 text-stone-700",
};

const ACTION_META: Record<ActionType, { icon: LucideIcon; iconClass?: string }> = {
  move_guest_room: { icon: ArrowRightLeft },
  request_upgrade_approval: { icon: Crown, iconClass: "text-purple-700" },
  create_ticket: { icon: Wrench },
  check_in: { icon: LogIn },
  check_out: { icon: LogOut },
  create_reservation: { icon: CalendarPlus },
  update_reservation: { icon: CalendarCog },
  cancel_reservation: { icon: CalendarX },
  mark_no_show: { icon: UserX },
  late_checkout: { icon: Clock },
  post_folio_charge: { icon: Receipt },
  record_payment: { icon: CreditCard },
  update_housekeeping: { icon: Sparkles },
  update_ticket_status: { icon: ClipboardCheck },
  folio_adjustment: { icon: Undo2, iconClass: "text-amber-700" },
  close_business_day: { icon: MoonStar },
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
  const { m } = useI18n();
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
      setErrorMsg(err instanceof ApiError ? err.detail : m.proposal.confirmError);
    },
  });

  const rejectMutation = useMutation({
    mutationFn: () => rejectActionProposal(propertyId, proposal.id),
    onSuccess: (updated) => {
      setErrorMsg(null);
      onUpdated?.(updated);
    },
    onError: (err) => {
      setErrorMsg(err instanceof ApiError ? err.detail : m.proposal.rejectError);
    },
  });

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
          <span>{m.actionTypes[proposal.action_type]}</span>
        </div>

        <span
          className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${STATUS_BADGE[proposal.status]}`}
        >
          {m.proposalStatus[proposal.status]}
        </span>
      </div>

      <p className="mt-2 text-sm font-medium text-stone-900">{proposal.summary_text}</p>

      {proposal.status === "pending_approval" && role !== "manager" && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-purple-200 bg-purple-50 px-3 py-2 text-xs text-purple-900">
          <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            {proposal.action_type === "request_upgrade_approval"
              ? m.proposal.waitingUpgrade
              : proposal.action_type === "folio_adjustment"
                ? m.proposal.waitingDiscount
                : m.proposal.waitingRate}
          </span>
        </div>
      )}

      {proposal.status === "executed" && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{m.proposal.executed}</span>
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
            <Button size="sm" disabled={isBusy} onClick={() => confirmMutation.mutate()}>
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              {proposal.status === "pending_approval" ? m.proposal.approve : m.proposal.confirm}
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
              {proposal.status === "pending_approval" ? m.proposal.reject : m.proposal.cancel}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
