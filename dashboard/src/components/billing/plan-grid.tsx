"use client";

import type { PlanTier } from "@/lib/billing-types";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

interface PlanGridProps {
  plans: PlanTier[];
  currentPlan: string;
  subscriptionStatus: string;
  isOwner: boolean;
  busy: boolean;
  onSelectPlan: (plan: PlanTier) => void;
}

export function PlanGrid({
  plans,
  currentPlan,
  subscriptionStatus,
  isOwner,
  busy,
  onSelectPlan,
}: PlanGridProps) {
  return (
    <div className="grid gap-4 md:grid-cols-3">
      {plans.map((plan) => {
        const isCurrent = currentPlan === plan.name && subscriptionStatus === "active";
        return (
          <Card
            key={plan.name}
            className={isCurrent ? "border-teal-600 ring-1 ring-teal-200" : ""}
          >
            <CardHeader>
              <CardTitle className="uppercase">{plan.name}</CardTitle>
              <div className="mt-1 text-xl font-bold text-teal-700">
                ฿{plan.price_thb.toLocaleString()} / เดือน
              </div>
            </CardHeader>
            <CardContent className="space-y-3 text-sm text-slate-600">
              <div>• {plan.monthly_messages.toLocaleString()} ข้อความ/เดือน</div>
              <div>• สูงสุด {plan.max_channels} ช่องทางแชท</div>
              <div>• คลังความรู้สูงสุด {plan.max_documents} ไฟล์</div>
              {isOwner ? (
                <Button
                  className="mt-2 w-full"
                  variant={isCurrent ? "outline" : "primary"}
                  disabled={busy || isCurrent}
                  onClick={() => onSelectPlan(plan)}
                >
                  {isCurrent ? "แพ็กเกจปัจจุบัน" : "เลือกแพ็กเกจนี้"}
                </Button>
              ) : null}
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
