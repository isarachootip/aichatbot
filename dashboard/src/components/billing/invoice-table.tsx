"use client";

import type { InvoiceItem, InvoiceStatus } from "@/lib/billing-types";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const INVOICE_BADGE: Record<
  InvoiceStatus,
  { label: string; tone: "neutral" | "success" | "warning" | "danger" }
> = {
  pending: { label: "รอชำระ", tone: "warning" },
  paid: { label: "ชำระแล้ว", tone: "success" },
  failed: { label: "ไม่สำเร็จ", tone: "danger" },
  expired: { label: "หมดอายุ", tone: "neutral" },
};

interface InvoiceTableProps {
  invoices: InvoiceItem[];
}

export function InvoiceTable({ invoices }: InvoiceTableProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>ประวัติใบแจ้งหนี้ ({invoices.length})</CardTitle>
      </CardHeader>
      <CardContent className="p-0">
        {invoices.length === 0 ? (
          <div className="p-5 text-sm text-slate-500">ยังไม่มีประวัติการชำระเงิน</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-100 bg-slate-50 text-xs text-slate-500">
                <tr>
                  <th className="px-5 py-3">วันที่</th>
                  <th className="px-5 py-3">แพ็กเกจ</th>
                  <th className="px-5 py-3">วิธีชำระ</th>
                  <th className="px-5 py-3">ยอดชำระ</th>
                  <th className="px-5 py-3">สถานะ</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {invoices.map((inv) => {
                  const st = INVOICE_BADGE[inv.status];
                  return (
                    <tr key={inv.id}>
                      <td className="px-5 py-3 text-slate-600">
                        {new Date(inv.created_at).toLocaleDateString("th-TH")}
                      </td>
                      <td className="px-5 py-3 font-medium uppercase text-slate-900">{inv.plan}</td>
                      <td className="px-5 py-3 text-slate-600">
                        {inv.payment_method === "promptpay" ? "PromptPay QR" : "บัตรเครดิต/เดบิต"}
                      </td>
                      <td className="px-5 py-3 font-medium text-slate-900">
                        ฿{inv.amount_thb.toLocaleString()}
                      </td>
                      <td className="px-5 py-3">
                        <Badge tone={st.tone}>{st.label}</Badge>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
