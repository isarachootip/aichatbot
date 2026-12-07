export interface PdpaSettings {
  pdpa_retention_days: number;
}

export interface CustomerDataExport {
  tenant_id: string;
  external_user_id: string;
  exported_at: string;
  conversations: Array<{
    id: string;
    external_user_id: string;
    customer_name: string | null;
    mode: string;
    last_message_at: string;
    messages: Array<{ id: string; role: string; content: string; created_at: string }>;
  }>;
  unanswered_questions: string[];
}

export interface CustomerDataDeleteResult {
  external_user_id: string;
  deleted_conversations: number;
  deleted_messages: number;
  deleted_unanswered_questions: number;
}

export interface SuperAdminTenantRow {
  tenant_id: string;
  name: string;
  plan: string;
  status: string;
  created_at: string;
  message_count: number;
  input_tokens: number;
  output_tokens: number;
  estimated_llm_cost_usd: number;
  estimated_llm_cost_thb: number;
  paid_revenue_thb: number;
  gross_margin_thb: number;
}

export interface SuperAdminOverview {
  month: string;
  usd_to_thb_rate: number;
  total_tenants: number;
  active_paying_tenants: number;
  trial_tenants: number;
  total_messages: number;
  total_llm_cost_usd: number;
  total_llm_cost_thb: number;
  total_revenue_thb: number;
  gross_margin_thb: number;
  gross_margin_percent: number;
  tenants: SuperAdminTenantRow[];
}
