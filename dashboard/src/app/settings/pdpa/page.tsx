"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Download, Save, ShieldCheck, Trash2 } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type {
  CustomerDataDeleteResult,
  CustomerDataExport,
  PdpaSettings,
} from "@/lib/admin-pdpa-types";
import { DashboardShell } from "@/components/layout/dashboard-shell";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

function PdpaContent() {
  const [retentionDays, setRetentionDays] = useState(365);
  const [customerId, setCustomerId] = useState("");
  const [exportJson, setExportJson] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    apiFetch<PdpaSettings>("/pdpa/settings")
      .then((res) => setRetentionDays(res.pdpa_retention_days))
      .catch((err) => setError(err instanceof ApiError ? err.message : "โหลดการตั้งค่า PDPA ไม่สำเร็จ"));
  }, []);

  const handleSaveRetention = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setFeedback(null);
    setBusy(true);
    try {
      const res = await apiFetch<PdpaSettings>("/pdpa/settings", {
        method: "PUT",
        body: JSON.stringify({ pdpa_retention_days: retentionDays }),
      });
      setRetentionDays(res.pdpa_retention_days);
      setFeedback(`บันทึกระยะเวลาเก็บข้อมูลอัตโนมัติ ${res.pdpa_retention_days} วันเรียบร้อยแล้ว`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "บันทึกการตั้งค่าไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  const handleExport = async () => {
    const id = customerId.trim();
    if (!id) return;
    setError(null);
    setFeedback(null);
    setBusy(true);
    try {
      const data = await apiFetch<CustomerDataExport>(
        `/pdpa/customers/${encodeURIComponent(id)}/export`,
      );
      setExportJson(JSON.stringify(data, null, 2));
      setFeedback(`ส่งออกข้อมูลลูกค้า ${id} สำเร็จ (${data.conversations.length} ห้องแชท)`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "ส่งออกข้อมูลไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    const id = customerId.trim();
    if (!id) return;
    setError(null);
    setFeedback(null);
    setBusy(true);
    try {
      const res = await apiFetch<CustomerDataDeleteResult>(
        `/pdpa/customers/${encodeURIComponent(id)}`,
        { method: "DELETE" },
      );
      setExportJson(null);
      setFeedback(
        `ลบข้อมูลลูกค้า ${id} ถาวรแล้ว (${res.deleted_conversations} แชท, ${res.deleted_messages} ข้อความ)`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "ลบข้อมูลไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-teal-700" />
            <span>ระยะเวลาเก็บรักษาข้อความลูกค้า (Data Retention)</span>
          </CardTitle>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSaveRetention} className="flex flex-wrap items-end gap-3">
            <div className="w-56">
              <label className="mb-1 block text-xs font-medium text-slate-700">
                ลบข้อความอัตโนมัติหลัง (วัน, 7–3650)
              </label>
              <Input
                type="number"
                min={7}
                max={3650}
                value={retentionDays}
                onChange={(e) => setRetentionDays(Number(e.target.value) || 365)}
              />
            </div>
            <Button type="submit" disabled={busy}>
              <Save className="h-4 w-4" />
              <span>บันทึก</span>
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>คำร้องขอข้อมูลส่วนบุคคลของลูกค้า (Export / ลบถาวร)</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              รหัสลูกค้า (LINE External User ID เช่น U1234567890)
            </label>
            <Input
              placeholder="กรอก external_user_id ของลูกค้า"
              value={customerId}
              onChange={(e) => setCustomerId(e.target.value)}
            />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" disabled={busy || !customerId.trim()} onClick={() => void handleExport()}>
              <Download className="h-4 w-4" />
              <span>ส่งออกข้อมูล (JSON)</span>
            </Button>
            <Button variant="danger" disabled={busy || !customerId.trim()} onClick={() => void handleDelete()}>
              <Trash2 className="h-4 w-4" />
              <span>ลบข้อมูลลูกค้าถาวร</span>
            </Button>
          </div>
          {exportJson ? (
            <pre className="max-h-72 overflow-auto rounded-lg bg-slate-900 p-4 text-xs text-slate-100">
              {exportJson}
            </pre>
          ) : null}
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

      <div className="flex gap-4 text-xs text-teal-700">
        <Link href="/legal/privacy" className="hover:underline">ดูร่างนโยบายความเป็นส่วนตัว (PDPA)</Link>
        <Link href="/legal/terms" className="hover:underline">ดูร่างเงื่อนไขการให้บริการ</Link>
      </div>
    </div>
  );
}

export default function PdpaSettingsPage() {
  return (
    <DashboardShell
      title="ความเป็นส่วนตัวและ PDPA"
      subtitle="ตั้งค่าระยะเวลาลบข้อความอัตโนมัติ ส่งออก และลบข้อมูลลูกค้าตามสิทธิ PDPA"
    >
      {() => <PdpaContent />}
    </DashboardShell>
  );
}
