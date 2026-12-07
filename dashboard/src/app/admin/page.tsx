"use client";

import { useEffect, useState } from "react";
import { apiFetch, ApiError } from "@/lib/api";
import type { SuperAdminOverview } from "@/lib/admin-pdpa-types";
import { DashboardShell } from "@/components/layout/dashboard-shell";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

function SuperAdminContent() {
  const [data, setData] = useState<SuperAdminOverview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<SuperAdminOverview>("/admin/overview")
      .then(setData)
      .catch((err) => setError(err instanceof ApiError ? err.message : "ไม่มีสิทธิ์เข้าถึงหน้าผู้ดูแลระบบ"));
  }, []);

  if (error) {
    return (
      <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
        {error}
      </div>
    );
  }
  if (!data) {
    return <div className="text-sm text-slate-500">กำลังโหลดข้อมูลแพลตฟอร์ม...</div>;
  }

  const kpis = [
    { label: "ร้านค้าทั้งหมด", value: `${data.total_tenants} (จ่ายเงิน ${data.active_paying_tenants})` },
    { label: `ข้อความเดือน ${data.month}`, value: data.total_messages.toLocaleString() },
    { label: "รายได้เดือนนี้ (THB)", value: `฿${data.total_revenue_thb.toLocaleString()}` },
    {
      label: "ต้นทุน LLM โดยประมาณ",
      value: `฿${data.total_llm_cost_thb.toFixed(2)} ($${data.total_llm_cost_usd.toFixed(4)})`,
    },
    {
      label: "กำไรขั้นต้น (Gross Margin)",
      value: `฿${data.gross_margin_thb.toLocaleString()} (${data.gross_margin_percent}%)`,
    },
  ];

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {kpis.map((k) => (
          <Card key={k.label}>
            <CardContent>
              <div className="text-xs font-medium text-slate-500">{k.label}</div>
              <div className="mt-1.5 text-lg font-bold text-slate-900">{k.value}</div>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader>
          <CardTitle>รายละเอียดร้านค้า ต้นทุน LLM vs รายได้ ({data.month})</CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-100 bg-slate-50 text-xs text-slate-500">
                <tr>
                  <th className="px-4 py-3">ร้านค้า</th>
                  <th className="px-4 py-3">แพ็กเกจ / สถานะ</th>
                  <th className="px-4 py-3 text-right">ข้อความ</th>
                  <th className="px-4 py-3 text-right">Tokens (In/Out)</th>
                  <th className="px-4 py-3 text-right">ต้นทุน LLM (฿)</th>
                  <th className="px-4 py-3 text-right">รายได้ (฿)</th>
                  <th className="px-4 py-3 text-right">กำไรขั้นต้น (฿)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.tenants.map((t) => (
                  <tr key={t.tenant_id}>
                    <td className="px-4 py-3 font-medium text-slate-900">{t.name}</td>
                    <td className="px-4 py-3">
                      <Badge tone={t.status === "active" ? "success" : "warning"}>
                        {t.plan} • {t.status}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 text-right">{t.message_count.toLocaleString()}</td>
                    <td className="px-4 py-3 text-right text-xs text-slate-500">
                      {t.input_tokens.toLocaleString()} / {t.output_tokens.toLocaleString()}
                    </td>
                    <td className="px-4 py-3 text-right text-rose-700">
                      ฿{t.estimated_llm_cost_thb.toFixed(2)}
                    </td>
                    <td className="px-4 py-3 text-right font-medium text-emerald-700">
                      ฿{t.paid_revenue_thb.toLocaleString()}
                    </td>
                    <td className="px-4 py-3 text-right font-semibold text-slate-900">
                      ฿{t.gross_margin_thb.toFixed(2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

export default function SuperAdminPage() {
  return (
    <DashboardShell
      title="Super-Admin — ภาพรวมแพลตฟอร์ม"
      subtitle="ตรวจสอบจำนวนร้านค้า ปริมาณการใช้งาน ต้นทุน LLM และรายได้รวมรายเดือน"
    >
      {() => <SuperAdminContent />}
    </DashboardShell>
  );
}
