"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { BillingOverview, PlanChangeResponse, PlanTier } from "@/lib/billing-types";
import type { MeResponse } from "@/lib/types";
import { CheckoutPanel } from "@/components/billing/checkout-panel";
import { InvoiceTable } from "@/components/billing/invoice-table";
import { PlanGrid } from "@/components/billing/plan-grid";
import { DashboardShell } from "@/components/layout/dashboard-shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

function BillingContent({ me }: { me: MeResponse }) {
  const [overview, setOverview] = useState<BillingOverview | null>(null);
  const [checkoutPlan, setCheckoutPlan] = useState<PlanTier | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadOverview = useCallback(async () => {
    try {
      const data = await apiFetch<BillingOverview>("/billing/overview");
      setOverview(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "โหลดข้อมูลแพ็กเกจไม่สำเร็จ");
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const handlePlanAction = async (plan: PlanTier) => {
    if (!overview) return;
    setError(null);
    setFeedback(null);
    const currentPrice = overview.plans.find((p) => p.name === overview.plan)?.price_thb ?? 0;
    const canInstantSwitch =
      overview.subscription_status === "active" &&
      (plan.price_thb < currentPrice ||
        (overview.payment_method === "card" && overview.has_saved_card));

    if (!canInstantSwitch) {
      setCheckoutPlan(plan);
      return;
    }

    setBusy(true);
    try {
      const res = await apiFetch<PlanChangeResponse>("/billing/plan", {
        method: "POST",
        body: JSON.stringify({ plan: plan.name }),
      });
      setFeedback(
        res.effective === "next_period"
          ? `ตั้งค่าดาวน์เกรดเป็น ${plan.name.toUpperCase()} มีผลรอบบิลถัดไปเรียบร้อยแล้ว`
          : `อัปเกรดเป็น ${plan.name.toUpperCase()} เรียบร้อยแล้ว`,
      );
      await loadOverview();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "เปลี่ยนแพ็กเกจไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  const handleCancelToggle = async (cancel: boolean) => {
    setError(null);
    setFeedback(null);
    setBusy(true);
    try {
      await apiFetch("/billing/cancel", {
        method: "POST",
        body: JSON.stringify({ cancel_at_period_end: cancel }),
      });
      setFeedback(cancel ? "ตั้งค่ายกเลิกเมื่อสิ้นสุดรอบบิลแล้ว" : "เปิดต่ออายุแพ็กเกจอีกครั้งแล้ว");
      await loadOverview();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "อัปเดตสถานะยกเลิกไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  if (!overview) {
    return <div className="text-sm text-slate-500">กำลังโหลดข้อมูลการเงิน...</div>;
  }

  const barTone =
    overview.usage_percent >= 100 ? "bg-rose-600" : overview.usage_percent >= 80 ? "bg-amber-500" : "bg-teal-600";
  const isOwner = me.role === "owner";

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {overview.subscription_status === "past_due" ? (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>
            การตัดชำระเงินรอบล่าสุดไม่สำเร็จ ผ่อนผันถึง{" "}
            {overview.grace_period_ends_at
              ? new Date(overview.grace_period_ends_at).toLocaleDateString("th-TH")
              : "3 วัน"}{" "}
            กรุณาชำระเงินใหม่
          </span>
        </div>
      ) : null}

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>แพ็กเกจปัจจุบัน: {overview.plan.toUpperCase()}</CardTitle>
              {overview.current_period_end ? (
                <p className="mt-1 text-xs text-slate-500">
                  สิ้นสุดรอบบิล:{" "}
                  {new Date(overview.current_period_end).toLocaleDateString("th-TH")}
                  {overview.pending_plan
                    ? ` • จะเปลี่ยนเป็น ${overview.pending_plan.toUpperCase()} รอบถัดไป`
                    : ""}
                </p>
              ) : null}
            </div>
            <div className="flex items-center gap-2">
              <Badge tone={overview.subscription_status === "active" ? "success" : "warning"}>
                {overview.subscription_status}
              </Badge>
              {isOwner && overview.subscription_status === "active" ? (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy}
                  onClick={() => void handleCancelToggle(!overview.cancel_at_period_end)}
                >
                  {overview.cancel_at_period_end ? "กลับมาต่ออายุ" : "ยกเลิกเมื่อสิ้นรอบบิล"}
                </Button>
              ) : null}
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex justify-between text-sm">
            <span className="text-slate-600">โควต้าข้อความเดือนนี้</span>
            <span className="font-semibold text-slate-900">
              {overview.used_messages.toLocaleString()} /{" "}
              {overview.limit_messages.toLocaleString()} ข้อความ ({overview.usage_percent}%)
            </span>
          </div>
          <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
            <div style={{ width: `${overview.usage_percent}%` }} className={`h-full rounded-full ${barTone}`} />
          </div>
        </CardContent>
      </Card>

      {feedback ? (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {feedback}
        </div>
      ) : null}
      {error ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {error}
        </div>
      ) : null}

      {checkoutPlan && isOwner ? (
        <CheckoutPanel
          selectedPlan={checkoutPlan}
          onSuccess={loadOverview}
          onClose={() => setCheckoutPlan(null)}
        />
      ) : null}

      <PlanGrid
        plans={overview.plans}
        currentPlan={overview.plan}
        subscriptionStatus={overview.subscription_status}
        isOwner={isOwner}
        busy={busy}
        onSelectPlan={(plan) => void handlePlanAction(plan)}
      />
      <InvoiceTable invoices={overview.invoices} />
    </div>
  );
}

export default function BillingPage() {
  return (
    <DashboardShell
      title="แพ็กเกจและการเงิน (Billing)"
      subtitle="จัดการแพ็กเกจ ชำระเงินผ่าน Omise (บัตรเครดิต / PromptPay QR) และตรวจสอบใบแจ้งหนี้"
    >
      {(me) => <BillingContent me={me} />}
    </DashboardShell>
  );
}
