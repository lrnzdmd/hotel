import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  BarChart3,
  ChevronLeft,
  ChevronRight,
  Crown,
  FileWarning,
  HelpCircle,
  ShieldCheck,
} from "lucide-react";
import { useState } from "react";

import { ActionProposalCard } from "@/components/ActionProposalCard";
import { Button } from "@/components/ui/button";
import {
  fetchAnalyticsOverview,
  fetchAuditLog,
  listActionProposals,
  type Role,
} from "@/lib/api/client";
import { formatDate, intlLocale, useI18n } from "@/i18n";

const AUDIT_PAGE_SIZE = 10;

interface ManagementInsightsViewProps {
  propertyId: string;
  role: Role;
}

export function ManagementInsightsView({ propertyId, role }: ManagementInsightsViewProps) {
  const { m } = useI18n();
  const queryClient = useQueryClient();
  const [days, setDays] = useState<number>(30);
  const [eventTypeFilter, setEventTypeFilter] = useState<string>("");
  const [auditOffset, setAuditOffset] = useState<number>(0);

  const approvalsQuery = useQuery({
    queryKey: ["actions", "pending_approval", propertyId],
    queryFn: () => listActionProposals(propertyId, { pending_approval_only: true }),
    enabled: role === "manager",
  });

  const analyticsQuery = useQuery({
    queryKey: ["analytics", "overview", propertyId, days],
    queryFn: () => fetchAnalyticsOverview(propertyId, days),
    enabled: role === "manager",
  });

  const auditQuery = useQuery({
    queryKey: ["audit", propertyId, eventTypeFilter, auditOffset],
    queryFn: () =>
      fetchAuditLog(propertyId, {
        event_type: eventTypeFilter || undefined,
        limit: AUDIT_PAGE_SIZE,
        offset: auditOffset,
      }),
    enabled: role === "manager",
  });

  if (role !== "manager") {
    return null;
  }

  const pendingApprovals = approvalsQuery.data ?? [];
  const overview = analyticsQuery.data;
  const auditData = auditQuery.data;

  const maxShiftQuestions = Math.max(
    1,
    ...(overview?.shift_volumes.map((s) => s.questions) ?? [1]),
  );

  function refreshAllManagementData() {
    void queryClient.invalidateQueries({ queryKey: ["actions", "pending_approval", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["analytics", "overview", propertyId] });
    void queryClient.invalidateQueries({ queryKey: ["audit", propertyId] });
  }

  return (
    <section className="space-y-6">
      {/* Compliance banner (Art. 4 L. 300/1970 + GDPR) */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50/70 px-5 py-3.5 text-xs text-emerald-950">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
          <span>{m.insights.compliance}</span>
        </div>

        <label className="inline-flex items-center gap-2 font-medium">
          {m.insights.period}
          <select
            aria-label={m.insights.periodLabel}
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="rounded-lg border border-emerald-300 bg-white px-2.5 py-1 text-xs text-stone-900"
          >
            {[7, 30, 90].map((d) => (
              <option key={d} value={d}>
                {m.insights.lastDays(d)}
              </option>
            ))}
          </select>
        </label>
      </div>

      {/* 1. Manager Upgrade & Exception Approvals Queue */}
      <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Crown className="h-5 w-5 text-purple-700" aria-hidden="true" />
            <h2 className="text-lg font-semibold text-stone-900">{m.insights.approvalsTitle}</h2>
          </div>
          <span className="rounded-full bg-purple-100 px-2.5 py-0.5 text-xs font-semibold text-purple-900">
            {m.insights.waiting(pendingApprovals.length)}
          </span>
        </div>

        {approvalsQuery.isPending && (
          <p className="mt-3 text-sm text-stone-600">{m.insights.loadingApprovals}</p>
        )}

        {approvalsQuery.isSuccess && pendingApprovals.length === 0 && (
          <p className="mt-3 rounded-xl bg-stone-50 p-4 text-sm text-stone-600">
            {m.insights.noApprovals}
          </p>
        )}

        {pendingApprovals.length > 0 && (
          <div className="mt-4 space-y-3">
            {pendingApprovals.map((prop) => (
              <ActionProposalCard
                key={prop.id}
                propertyId={propertyId}
                role={role}
                proposal={prop}
                onUpdated={refreshAllManagementData}
              />
            ))}
          </div>
        )}
      </div>

      {/* 2. KPI Summary & Shift/Department Volumes */}
      {overview && (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">{m.insights.questions}</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">
                {overview.total_questions}
              </p>
            </div>
            <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-4 shadow-sm">
              <p className="text-xs font-medium text-amber-800">{m.insights.unanswered}</p>
              <p className="mt-1 text-2xl font-semibold text-amber-900">
                {overview.unanswered_questions}
              </p>
            </div>
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">{m.insights.actionsProposed}</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">
                {overview.action_summary.executed}{" "}
                <span className="text-xs font-normal text-stone-500">
                  {m.insights.executedOf(overview.action_summary.total)}
                </span>
              </p>
            </div>
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <p className="text-xs font-medium text-stone-500">{m.insights.escalation}</p>
              <p className="mt-1 text-2xl font-semibold text-stone-900">
                {Math.round(overview.action_summary.escalation_rate * 100)}%
              </p>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Shift Volumes */}
            <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
              <div className="flex items-center gap-2">
                <BarChart3 className="h-5 w-5 text-stone-700" aria-hidden="true" />
                <h3 className="text-base font-semibold text-stone-900">{m.insights.shiftFlows}</h3>
              </div>
              <div className="mt-4 space-y-4">
                {overview.shift_volumes.map((item) => {
                  const pct = Math.round((item.questions / maxShiftQuestions) * 100);
                  return (
                    <div key={item.shift} className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-medium text-stone-800">{m.shifts[item.shift]}</span>
                        <span className="text-stone-600">
                          {m.insights.shiftLine(item.questions, item.actions_proposed)}
                          <span className="text-amber-800">{m.insights.gaps(item.unanswered)}</span>
                        </span>
                      </div>
                      <div className="h-2.5 w-full overflow-hidden rounded-full bg-stone-100">
                        <div
                          className="h-full rounded-full bg-stone-900"
                          style={{ width: `${item.questions > 0 ? Math.max(8, pct) : 0}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>

              {overview.department_volumes.length > 0 && (
                <div className="mt-5 border-t border-stone-100 pt-4">
                  <p className="text-xs font-semibold uppercase tracking-wide text-stone-500">
                    {m.insights.byDepartment}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {overview.department_volumes.map((dept) => (
                      <span
                        key={dept.department}
                        className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-1.5 text-xs font-medium text-stone-800"
                      >
                        {dept.department}: {dept.questions} ({m.insights.gaps(dept.unanswered)})
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Ticket Summary & Contract Expiry Alerts */}
            <div className="space-y-6">
              <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
                <div className="flex items-center gap-2">
                  <FileWarning className="h-5 w-5 text-amber-700" aria-hidden="true" />
                  <h3 className="text-base font-semibold text-stone-900">
                    {m.insights.contractsTitle}
                  </h3>
                </div>
                {overview.contract_alerts.length === 0 ? (
                  <p className="mt-3 text-sm text-stone-600">{m.insights.noContracts}</p>
                ) : (
                  <ul className="mt-3 space-y-2.5">
                    {overview.contract_alerts.map((alert) => (
                      <li
                        key={alert.document_id}
                        className={
                          alert.is_expired
                            ? "flex items-center justify-between gap-3 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs"
                            : "flex items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs"
                        }
                      >
                        <div>
                          <p className="font-semibold text-stone-900">{alert.title}</p>
                          <p className="text-stone-600">
                            {m.docCategories[alert.category]}
                            {alert.partner_name ? ` · ${alert.partner_name}` : ""}
                          </p>
                        </div>
                        <span
                          className={
                            alert.is_expired
                              ? "inline-flex items-center gap-1 font-semibold text-red-800"
                              : "inline-flex items-center gap-1 font-semibold text-amber-900"
                          }
                        >
                          <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                          {alert.is_expired
                            ? m.insights.expired(formatDate(alert.valid_to))
                            : m.insights.expiresIn(
                                alert.days_remaining,
                                formatDate(alert.valid_to),
                              )}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
                <h3 className="text-base font-semibold text-stone-900">
                  {m.insights.ticketsTitle(overview.period_days)}
                </h3>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  {overview.ticket_summary.map((tk) => (
                    <div
                      key={tk.department}
                      className="rounded-xl border border-stone-200 bg-stone-50 p-3.5 text-xs"
                    >
                      <p className="font-semibold text-stone-900">
                        {tk.department === "housekeeping"
                          ? m.insights.housekeeping
                          : m.insights.maintenance}
                      </p>
                      <p className="mt-1 text-stone-700">
                        {m.insights.ticketCounts(
                          tk.open_count,
                          tk.in_progress_count,
                          tk.done_count,
                        )}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {/* 3. SOP & Training Gaps (Anonymized unanswered questions) */}
          <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
            <div className="flex items-center gap-2">
              <HelpCircle className="h-5 w-5 text-amber-700" aria-hidden="true" />
              <h3 className="text-base font-semibold text-stone-900">{m.insights.sopGapsTitle}</h3>
            </div>
            {overview.sop_gaps.length === 0 ? (
              <p className="mt-3 text-sm text-stone-600">{m.insights.noGaps}</p>
            ) : (
              <ul className="mt-3 divide-y divide-stone-100">
                {overview.sop_gaps.map((gap, idx) => (
                  <li
                    key={`${gap.asked_at}-${idx}`}
                    className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm"
                  >
                    <span className="font-medium text-stone-900">&ldquo;{gap.question}&rdquo;</span>
                    <div className="flex items-center gap-2 text-xs">
                      <span className="rounded-full bg-stone-100 px-2.5 py-0.5 font-medium text-stone-700">
                        {gap.department}
                      </span>
                      <span className="rounded-full bg-amber-50 px-2.5 py-0.5 font-medium text-amber-900">
                        {m.insights.shift(m.shifts[gap.shift])}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}

      {/* 4. Separate Security Audit Log (Paginated & Filterable) */}
      <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold text-stone-900">{m.insights.auditTitle}</h3>
            <p className="text-xs text-stone-500">{m.insights.auditSubtitle}</p>
          </div>

          <select
            aria-label={m.insights.auditFilter}
            value={eventTypeFilter}
            onChange={(e) => {
              setEventTypeFilter(e.target.value);
              setAuditOffset(0);
            }}
            className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs text-stone-900"
          >
            <option value="">{m.insights.allEvents}</option>
            <option value="action.move_guest_room.confirmed">{m.insights.evRoomMove}</option>
            <option value="action.request_upgrade_approval.confirmed">
              {m.insights.evUpgrade}
            </option>
            <option value="action.create_ticket.confirmed">{m.insights.evTicket}</option>
            <option value="document.restricted.accessed">{m.insights.evRestricted}</option>
          </select>
        </div>

        {auditData && auditData.items.length === 0 ? (
          <p className="mt-4 rounded-xl bg-stone-50 p-4 text-center text-sm text-stone-600">
            {m.insights.noEvents}
          </p>
        ) : (
          auditData && (
            <>
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-stone-200 text-stone-500">
                      <th className="py-2 pr-4 font-medium">{m.insights.colWhen}</th>
                      <th className="py-2 pr-4 font-medium">{m.insights.colActor}</th>
                      <th className="py-2 pr-4 font-medium">{m.insights.colEvent}</th>
                      <th className="py-2 font-medium">{m.insights.colTarget}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-stone-100">
                    {auditData.items.map((ev) => (
                      <tr key={ev.id}>
                        <td className="whitespace-nowrap py-2.5 pr-4 text-stone-600">
                          {new Date(ev.created_at).toLocaleString(intlLocale())}
                        </td>
                        <td className="py-2.5 pr-4 font-medium text-stone-900">
                          {ev.actor_name ?? ev.actor_email ?? m.insights.system}
                        </td>
                        <td className="py-2.5 pr-4 font-mono text-[11px] text-stone-800">
                          {ev.event_type}
                        </td>
                        <td className="py-2.5 text-stone-600">
                          {ev.target_type} ({ev.target_id.slice(0, 8)})
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="mt-4 flex items-center justify-between text-xs text-stone-600">
                <span>{m.insights.totalEvents(auditData.total)}</span>
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={auditOffset === 0}
                    onClick={() => setAuditOffset((o) => Math.max(0, o - AUDIT_PAGE_SIZE))}
                  >
                    <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                    {m.insights.prev}
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={auditOffset + AUDIT_PAGE_SIZE >= auditData.total}
                    onClick={() => setAuditOffset((o) => o + AUDIT_PAGE_SIZE)}
                  >
                    {m.insights.next}
                    <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Button>
                </div>
              </div>
            </>
          )
        )}
      </div>
    </section>
  );
}
