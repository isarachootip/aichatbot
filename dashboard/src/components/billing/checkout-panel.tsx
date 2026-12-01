"use client";

import { useState } from "react";
import { CreditCard, QrCode, RefreshCw } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { CheckoutResponse, PaidPlanName, PlanTier } from "@/lib/billing-types";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

interface CheckoutPanelProps {
  selectedPlan: PlanTier;
  onSuccess: () => Promise<void>;
  onClose: () => void;
}

export function CheckoutPanel({ selectedPlan, onSuccess, onClose }: CheckoutPanelProps) {
  const [method, setMethod] = useState<"promptpay" | "card">("promptpay");
  const [cardToken, setCardToken] = useState("tokn_test_dev_card");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [promptPayResult, setPromptPayResult] = useState<CheckoutResponse | null>(null);

  const handleCardCheckout = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await apiFetch<CheckoutResponse>("/billing/checkout/card", {
        method: "POST",
        body: JSON.stringify({
          plan: selectedPlan.name as PaidPlanName,
          card_token: cardToken,
        }),
      });
      await onSuccess();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "ชำระเงินด้วยบัตรไม่สำเร็จ");
    } finally {
      setSubmitting(false);
    }
  };

  const handleGeneratePromptPay = async () => {
    setError(null);
    setSubmitting(true);
    try {
      const res = await apiFetch<CheckoutResponse>("/billing/checkout/promptpay", {
        method: "POST",
        body: JSON.stringify({ plan: selectedPlan.name as PaidPlanName }),
      });
      setPromptPayResult(res);
      await onSuccess();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "สร้าง PromptPay QR ไม่สำเร็จ");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Card className="border-teal-300 bg-teal-50/30">
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>
          ชำระเงินแพ็กเกจ {selectedPlan.name.toUpperCase()} — ฿
          {selectedPlan.price_thb.toLocaleString()}/เดือน
        </CardTitle>
        <Button size="sm" variant="ghost" onClick={onClose}>
          ปิด
        </Button>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex gap-2">
          <Button
            size="sm"
            variant={method === "promptpay" ? "primary" : "outline"}
            onClick={() => setMethod("promptpay")}
          >
            <QrCode className="h-4 w-4" />
            <span>PromptPay QR (รายเดือน)</span>
          </Button>
          <Button
            size="sm"
            variant={method === "card" ? "primary" : "outline"}
            onClick={() => setMethod("card")}
          >
            <CreditCard className="h-4 w-4" />
            <span>บัตรเครดิต/เดบิต (ต่ออายุอัตโนมัติ)</span>
          </Button>
        </div>

        {method === "promptpay" ? (
          <div className="space-y-3">
            <p className="text-xs text-slate-600">
              สร้างรหัส QR พร้อมเพย์ผ่าน Omise หลังสแกนชำระสำเร็จระบบจะเปิดใช้งานแพ็กเกจให้อัตโนมัติ
            </p>
            <Button onClick={() => void handleGeneratePromptPay()} disabled={submitting}>
              <QrCode className="h-4 w-4" />
              <span>{submitting ? "กำลังสร้าง QR..." : "สร้าง QR PromptPay"}</span>
            </Button>
            {promptPayResult?.invoice.qr_image_url ? (
              <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-4 text-xs">
                <div className="font-semibold text-slate-800">
                  รหัสใบแจ้งหนี้: {promptPayResult.invoice.omise_charge_id}
                </div>
                <a
                  href={promptPayResult.invoice.qr_image_url}
                  target="_blank"
                  rel="noreferrer"
                  className="block break-all text-teal-700 underline"
                >
                  เปิดรูป PromptPay QR ({promptPayResult.invoice.qr_image_url})
                </a>
                <Button size="sm" variant="outline" onClick={() => void onSuccess()}>
                  <RefreshCw className="h-3.5 w-3.5" />
                  <span>ตรวจสอบสถานะการชำระเงิน</span>
                </Button>
              </div>
            ) : null}
          </div>
        ) : (
          <form onSubmit={handleCardCheckout} className="space-y-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Omise Card Token (ใช้ Omise.js ใน Production หรือค่าทดสอบใน Local Dev)
              </label>
              <Input
                required
                value={cardToken}
                onChange={(e) => setCardToken(e.target.value)}
                placeholder="tokn_..."
              />
            </div>
            <Button type="submit" disabled={submitting}>
              <CreditCard className="h-4 w-4" />
              <span>
                {submitting
                  ? "กำลังตัดชำระ..."
                  : `ยืนยันชำระเงิน ฿${selectedPlan.price_thb.toLocaleString()}`}
              </span>
            </Button>
          </form>
        )}

        {error ? (
          <div className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</div>
        ) : null}
      </CardContent>
    </Card>
  );
}
