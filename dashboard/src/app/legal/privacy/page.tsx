import Link from "next/link";
import { AlertTriangle } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function PrivacyPolicyDraftPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6 px-4 py-10">
      <div className="flex items-start gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" />
        <div>
          <strong>เอกสารฉบับร่าง (Draft — ต้องให้ที่ปรึกษากฎหมายตรวจสอบก่อนใช้งานจริง)</strong>
          <p className="mt-1 text-xs">
            เทมเพลตนโยบายความเป็นส่วนตัวฉบับนี้จัดทำขึ้นเป็นจุดเริ่มต้นตาม พ.ร.บ. คุ้มครองข้อมูลส่วนบุคคล
            พ.ศ. 2562 (PDPA) กรุณาให้ทนายความหรือเจ้าหน้าที่ DPO ตรวจสอบและปรับแก้ชื่อนิติบุคคล
            ที่อยู่ และช่องทางติดต่อก่อนเผยแพร่จริง
          </p>
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-xl">นโยบายความเป็นส่วนตัว (Privacy Policy — ฉบับร่าง)</CardTitle>
          <p className="mt-1 text-xs text-slate-500">ปรับปรุงล่าสุด: ฉบับร่างเตรียมตรวจสอบทางกฎหมาย</p>
        </CardHeader>
        <CardContent className="space-y-5 text-sm leading-relaxed text-slate-700">
          <section>
            <h3 className="font-semibold text-slate-900">1. บทบาทตามกฎหมาย PDPA</h3>
            <p className="mt-1">
              ผู้ให้บริการแพลตฟอร์ม ShopAI (&quot;ผู้ประมวลผลข้อมูลส่วนบุคคล&quot;) ให้บริการระบบ AI
              ช่วยตอบแชทแก่ร้านค้าออนไลน์ (&quot;ผู้ควบคุมข้อมูลส่วนบุคคล&quot;) โดยแยกฐานข้อมูลของแต่ละร้านค้าอย่างเด็ดขาดด้วย
              PostgreSQL Row Level Security (RLS)
            </p>
          </section>
          <section>
            <h3 className="font-semibold text-slate-900">2. ข้อมูลส่วนบุคคลที่จัดเก็บ</h3>
            <ul className="mt-1 list-disc space-y-1 pl-5">
              <li>ข้อมูลบัญชีร้านค้า: ชื่อร้าน อีเมล สิทธิ์ผู้ใช้งาน และประวัติการชำระเงินผ่าน Omise (ไม่เก็บเลขบัตรเครดิตบนเซิร์ฟเวอร์ของเรา)</li>
              <li>ข้อมูลลูกค้าปลายทาง: รหัสผู้ใช้จากช่องทางแชท (เช่น LINE User ID), ชื่อแสดงผล และข้อความสนทนา</li>
              <li>เอกสารคลังความรู้ที่ร้านค้าอัปโหลดเพื่อให้ AI ใช้อ้างอิงในการตอบคำถาม</li>
            </ul>
          </section>
          <section>
            <h3 className="font-semibold text-slate-900">3. ระยะเวลาการจัดเก็บและการลบข้อมูลอัตโนมัติ</h3>
            <p className="mt-1">
              ร้านค้าสามารถกำหนดระยะเวลาการเก็บรักษาประวัติข้อความ (ค่าเริ่มต้น 365 วัน) ได้ที่หน้าตั้งค่า PDPA
              ระบบจะลบข้อความและคำถามค้างตอบที่เกินกำหนดโดยอัตโนมัติทุกวัน
            </p>
          </section>
          <section>
            <h3 className="font-semibold text-slate-900">4. สิทธิของเจ้าของข้อมูลส่วนบุคคล</h3>
            <p className="mt-1">
              เจ้าของข้อมูลสามารถขอเข้าถึง ขอรับสำเนาข้อมูล (Export JSON) หรือขอให้ลบข้อมูลส่วนบุคคล (Right to Erasure)
              ผ่านเจ้าของร้านค้าได้ตลอดเวลา โดยร้านค้าสามารถดำเนินการได้ทันทีผ่านหน้าตั้งค่า PDPA
            </p>
          </section>
          <section>
            <h3 className="font-semibold text-slate-900">5. การส่งต่อข้อมูลไปยังผู้ให้บริการภายนอก</h3>
            <p className="mt-1">
              ระบบประมวลผลข้อความผ่านผู้ให้บริการโมเดลภาษา (Google Gemini / Anthropic Claude),
              ระบบรับส่งข้อความ (LINE Messaging API) และผู้ให้บริการชำระเงิน (Omise)
              เท่าที่จำเป็นต่อการให้บริการเท่านั้น
            </p>
          </section>
          <section>
            <h3 className="font-semibold text-slate-900">6. ช่องทางติดต่อเจ้าหน้าที่คุ้มครองข้อมูล (DPO)</h3>
            <p className="mt-1">
              [กรอกชื่อบริษัท / นิติบุคคล] • อีเมล: [dpo@yourdomain.th] • ที่อยู่: [กรอกที่อยู่บริษัท]
            </p>
          </section>
        </CardContent>
      </Card>

      <div className="flex gap-4 text-xs text-teal-700">
        <Link href="/legal/terms" className="hover:underline">อ่านเงื่อนไขการให้บริการ</Link>
        <Link href="/signup" className="hover:underline">กลับไปหน้าสมัครใช้งาน</Link>
      </div>
    </div>
  );
}
