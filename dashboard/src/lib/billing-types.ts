export type PaidPlanName = "starter" | "pro" | "business";
export type PaymentMethod = "card" | "promptpay";
export type InvoiceStatus = "pending" | "paid" | "failed" | "expired";

export interface PlanTier {
  name: PaidPlanName;
  monthly_messages: number;
  max_channels: number;
  max_documents: number;
  price_thb: number;
}

export interface InvoiceItem {
  id: string;
  plan: string;
  amount_thb: number;
  currency: string;
  payment_method: PaymentMethod;
  status: InvoiceStatus;
  omise_charge_id: string | null;
  qr_image_url: string | null;
  expires_at: string | null;
  paid_at: string | null;
  created_at: string;
}

export interface BillingOverview {
  plan: string;
  tenant_status: string;
  subscription_status: string;
  payment_method: string | null;
  has_saved_card: boolean;
  cancel_at_period_end: boolean;
  pending_plan: string | null;
  trial_ends_at: string | null;
  current_period_end: string | null;
  grace_period_ends_at: string | null;
  used_messages: number;
  limit_messages: number;
  usage_percent: number;
  omise_public_key: string;
  plans: PlanTier[];
  invoices: InvoiceItem[];
}

export interface CheckoutResponse {
  invoice: InvoiceItem;
  subscription_status: string;
  tenant_status: string;
  authorize_uri: string | null;
}

export interface PlanChangeResponse {
  plan: string;
  pending_plan: string | null;
  effective: "immediate" | "next_period";
  invoice: InvoiceItem | null;
}
