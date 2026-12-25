export type DietType = "veg" | "nonveg" | "jain" | "eggetarian";
export type VegType = "veg" | "egg" | "nonveg";
export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
  phase: string;
}

export interface ReadinessResponse {
  status: string;
  database: "connected" | "not_configured" | "unreachable";
  detail: string | null;
  pricing_defaults: {
    delivery_fee_inr: number;
    platform_fee_inr: number;
    tax_rate_percent: number;
    high_value_threshold_inr: number;
  };
}

export interface CurrentUserResponse {
  id: string;
  email: string | null;
  display_name: string | null;
  is_eval_user: boolean;
  auth_method: string;
  diet: DietType;
  allergens: string[];
  default_city: string | null;
  default_budget: number | null;
}

export interface ProfileResponse {
  user_id: string;
  display_name: string | null;
  diet: DietType;
  allergens: string[];
  default_city: string | null;
  default_budget: number | null;
  updated_at: string;
}

export interface AddressResponse {
  id: string;
  user_id: string;
  label: string;
  line1: string;
  city: string;
  pincode: string | null;
  lat: number;
  lng: number;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

export interface PricingBreakdown {
  subtotal: string;
  delivery_fee: string;
  platform_fee: string;
  tax: string;
  total: string;
  currency: string;
  policy_note: string;
}

export interface DeliveryEstimate {
  distance_km: string;
  prep_minutes: number;
  travel_minutes: number;
  dispatch_buffer_minutes: number;
  estimated_eta_minutes: number;
  is_estimate: boolean;
}

export interface DishSafety {
  is_safe: boolean;
  diet_ok: boolean;
  allergen_ok: boolean;
  matched_allergens: string[];
  allergen_info_missing: boolean;
  reasons: string[];
}

export interface RestaurantSummary {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  lat: number;
  lng: number;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: number;
  estimated_eta_minutes: number | null;
  distance_km: number | null;
  eta_is_estimate: boolean;
  untrusted_content_warning: boolean;
  injection_categories: string[];
}

export interface Dish {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[] | null;
  price: string;
  prep_minutes: number;
  rating: number;
  is_available: boolean;
  safety: DishSafety | null;
}

export interface RestaurantMenu {
  restaurant: RestaurantSummary;
  dishes: Dish[];
}

export interface CartItem {
  dish_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[] | null;
  unit_price: string;
  live_unit_price: string;
  quantity: number;
  line_total: string;
  prep_minutes: number;
  is_available: boolean;
  safety: DishSafety;
}

export interface Cart {
  cart_id: string | null;
  version: number;
  restaurant_id: string | null;
  restaurant_name: string | null;
  restaurant_is_open: boolean | null;
  items: CartItem[];
  pricing: PricingBreakdown;
  eta: DeliveryEstimate | null;
  is_valid: boolean;
  validation_errors: string[];
}

export interface OrderPreview {
  confirmation_record_id: string;
  confirmation_id: string;
  expires_at: string;
  cart_id: string;
  cart_version: number;
  cart_snapshot_hash: string;
  restaurant_id: string;
  restaurant_name: string;
  delivery_address: Record<string, unknown>;
  items: CartItem[];
  pricing: PricingBreakdown;
  eta: DeliveryEstimate;
  within_budget: boolean;
  budget_limit: string | null;
  budget_exceeded_by: string;
  requires_high_value_confirm: boolean;
  high_value_threshold_inr: string;
  high_value_approval_url: string | null;
  warnings: string[];
}

export interface HighValueApprovalView {
  confirmation_record_id: string;
  status: string;
  cart_snapshot_hash: string;
  restaurant_id: string;
  restaurant_name: string;
  delivery_address: Record<string, unknown>;
  items: CartItem[];
  pricing: PricingBreakdown;
  eta: DeliveryEstimate;
  expires_at: string;
  already_approved: boolean;
  approved_at: string | null;
  warnings: string[];
}

export interface HighValueApproveResponse {
  confirmation_record_id: string;
  approved: boolean;
  approved_at: string;
  approval_method: string;
  approval_expires_at: string;
}

export interface OrderItem {
  dish_id: string | null;
  dish_name_snapshot: string;
  veg_type_snapshot: VegType;
  allergens_snapshot: string[];
  unit_price_snapshot: string;
  quantity: number;
  line_total: string;
}

export interface OrderEvent {
  from_status: OrderStatus | null;
  to_status: OrderStatus;
  message: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface Order {
  id: string;
  order_number: string;
  user_id: string;
  restaurant_id: string;
  delivery_address_snapshot: Record<string, unknown>;
  status: OrderStatus;
  pricing: PricingBreakdown;
  pricing_policy_snapshot: Record<string, unknown>;
  estimated_eta_minutes: number;
  eta_is_estimate: boolean;
  distance_km: string;
  next_transition_at: string | null;
  cancelled_reason: string | null;
  items: OrderItem[];
  events: OrderEvent[];
  created_at: string;
  updated_at: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface GenieMessageRecord {
  id: string;
  role: "user" | "assistant" | "system" | "tool";
  content: string;
  tool_calls: Array<{ id: string; name: string; arguments: Record<string, unknown> }> | null;
  tool_name: string | null;
  tool_result: Record<string, unknown> | null;
  tokens_in: number | null;
  tokens_out: number | null;
  latency_ms: number | null;
  created_at: string;
}

export interface ConversationDetail {
  conversation: ConversationSummary;
  messages: GenieMessageRecord[];
}
