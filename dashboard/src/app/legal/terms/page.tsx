import Link from "next/link";
import { AlertTriangle } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function TermsOfServiceDraftPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6 px-4 py-10">
      <div className="flex items-start gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" />
        <div>
          <strong>เอกสารฉบับร่าง (Draft — ต้องให้ที่ปรึกษากฎหมายตรวจสอบก่อนใช้งานจริง)</strong>
          <p className="mt-1 text-xs">
            ข้อตกลงและเงื่อนไขการใช้บริการฉบับนี้เป็นแม่แบบเบื้องต้น กรุณาให้ทนายความตรวจสอบขอบเขตความรับผิด
            การคืนเงิน และข้อพิพาทตามกฎหมายไทยก่อนเปิดใช้งานเชิงพาณิชย์
          </p>
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-xl">เงื่อนไขการให้บริการ (Terms of Service — ฉบับร่าง)</CardTitle>
          <p className="mt-1 text-xs text-slate-500">ปรับปรุงล่าสุด: ฉบับร่างเตรียมตรวจสอบทางกฎหมาย</p>
        </CardHeader>
        <CardContent className="space-y-5 text-sm leading-relaxed text-slate-700">
          <section>
            <h3 className="font-semibold text-slate-900">1. ขอบเขตการให้บริการ</h3>
            <p className="mt-1">
              ShopAI ให้บริการแพลตฟอร์มซอฟต์แวร์ตอบแชทอัตโนมัติ (SaaS) ที่ตอบคำถามลูกค้าโดยอ้างอิงจากเอกสารคลังความรู้ที่ร้านค้าอัปโหลดเอง
              ร้านค้าเป็นผู้รับผิดชอบความถูกต้องและสิทธิในเอกสารทั้งหมดที่นำเข้าสู่ระบบ
            </p>
          </section>
          <section>
            <h3 className="font-semibold text-slate-900">2. การทดลองใช้ฟรี แพ็กเกจ และการชำระเงิน</h3>
            <ul className="mt-1 list-disc space-y-1 pl-5">
              <li>ร้านค้าใหม่ได้รับสิทธิ์ทดลองใช้ฟรี 7 วัน (จำกัดโควต้าตามแพ็กเกจ Trial) โดยไม่ต้องผูกบัตรเครดิต</li>
              <li>การชำระเงินรายเดือนดำเนินการผ่าน Omise รองรับบัตรเครดิต/เดบิต (ต่ออายุอัตโนมัติ) และ PromptPay QR</li>
              <li>หากตัดบัตรต่ออายุไม่สำเร็จ ระบบมีช่วงผ่อนผัน 3 วันก่อนระงับการทำงานอัตโนมัติชั่วคราว</li>
              <li>ร้านค้าสามารถยกเลิกแพ็กเกจได้ทุกเมื่อ โดยจะมีผลเมื่อสิ้นสุดรอบบิลปัจจุบัน</li>
            </ul>
          </section>
          <section>
            <h3 className="font-semibold text-slate-900">3. ข้อจำกัดความรับผิดต่อคำตอบของ AI</h3>
            <p className="mt-1">
              แม้ว่าระบบจะออกแบบให้ตอบเฉพาะจากเอกสารที่ร้านค้าอัปโหลดและส่งต่อแอดมินเมื่อไม่แน่ใจ
              ร้านค้าควรตรวจสอบความถูกต้องของเอกสารและการตั้งค่าบอทอย่างสม่ำเสมอ
              ผู้ให้บริการไม่รับผิดชอบต่อความเสียหายทางอ้อมหรือข้อตกลงทางการค้าระหว่างร้านค้ากับลูกค้าปลายทาง
            </p>
          </section>
          <section>
            <h3 className="font-semibold text-slate-900">4. การใช้งานที่ต้องห้าม</h3>
            <p className="mt-1">
              ห้ามใช้ระบบเพื่อส่งสแปม เนื้อหาผิดกฎหมาย ละเมิดลิขสิทธิ์ หรือพยายามโจมตี/เจาะระบบ (Prompt Injection / Abuse)
              ผู้ให้บริการสงวนสิทธิ์ในการจำกัดอัตราการใช้งานหรือระงับบัญชีที่ละเมิดเงื่อนไข
            </p>
          </section>
          <section>
            <h3 className="font-semibold text-slate-900">5. กฎหมายที่ใช้บังคับ</h3>
            <p className="mt-1">
              เงื่อนไขนี้อยู่ภายใต้บังคับของกฎหมายแห่งราชอาณาจักรไทย • ติดต่อ: [legal@yourdomain.th]
            </p>
          </section>
        </CardContent>
      </Card>

      <div className="flex gap-4 text-xs text-teal-700">
        <Link href="/legal/privacy" className="hover:underline">อ่านนโยบายความเป็นส่วนตัว (PDPA)</Link>
        <Link href="/signup" className="hover:underline">กลับไปหน้าสมัครใช้งาน</Link>
      </div>
    </div>
  );
}
