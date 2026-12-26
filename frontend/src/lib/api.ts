import axios, { AxiosError } from "axios";
import {
  isAuthFailureError,
  retryOnTransientError,
  type RetryOptions,
} from "@/lib/authResilience";
import type {
  AddressResponse,
  Cart,
  ConversationDetail,
  ConversationSummary,
  CurrentUserResponse,
  DietType,
  Dish,
  HealthResponse,
  HighValueApprovalView,
  HighValueApproveResponse,
  Order,
  OrderPreview,
  ProfileResponse,
  ReadinessResponse,
  RestaurantMenu,
  RestaurantSummary,
} from "@/types/api";

export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined) || "http://localhost:8000";

let activeAccessToken: string | null = null;

export function setApiAccessToken(token: string | null): void {
  activeAccessToken = token;
}

export function getApiAccessToken(): string | null {
  return activeAccessToken;
}

export const API_TIMEOUT_MS = 60000;

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: API_TIMEOUT_MS,
  headers: { "Content-Type": "application/json" },
});

apiClient.interceptors.request.use((config) => {
  if (activeAccessToken) {
    config.headers.Authorization = `Bearer ${activeAccessToken}`;
  }
  return config;
});

export function extractApiError(err: unknown): string {
  if (err instanceof AxiosError) {
    const data = err.response?.data as { detail?: string; code?: string } | undefined;
    if (data?.detail) {
      return data.detail;
    }
    if (err.message) {
      return err.message;
    }
  }
  if (err instanceof Error) {
    return err.message;
  }
  return "An unexpected error occurred.";
}

export async function fetchHealth(): Promise<HealthResponse> {
  const { data } = await apiClient.get<HealthResponse>("/api/health");
  return data;
}

export async function fetchReadiness(): Promise<ReadinessResponse> {
  const { data } = await apiClient.get<ReadinessResponse>("/api/health/ready", {
    validateStatus: (status) => status === 200 || status === 503,
  });
  return data;
}

// Auth
export async function fetchMe(): Promise<CurrentUserResponse> {
  const { data } = await apiClient.get<CurrentUserResponse>("/api/auth/me");
  return data;
}

export async function fetchMeWithRetry(options?: RetryOptions): Promise<CurrentUserResponse> {
  return retryOnTransientError(() => fetchMe(), {
    maxRetries: 2,
    baseDelayMs: 1500,
    slowThresholdMs: 4000,
    ...options,
  });
}

export { isAuthFailureError };

export async function apiLogout(): Promise<void> {
  await apiClient.post("/api/auth/logout");
}

// Profile & Addresses
export async function fetchProfile(): Promise<ProfileResponse> {
  const { data } = await apiClient.get<ProfileResponse>("/api/profile");
  return data;
}

export async function updateProfile(payload: {
  display_name?: string | null;
  diet?: DietType;
  allergens?: string[];
  default_city?: string | null;
  default_budget?: number | null;
}): Promise<ProfileResponse> {
  const { data } = await apiClient.put<ProfileResponse>("/api/profile", payload);
  return data;
}

export async function fetchAddresses(): Promise<AddressResponse[]> {
  const { data } = await apiClient.get<AddressResponse[]>("/api/addresses");
  return data;
}

export async function createAddress(payload: {
  label: string;
  line1: string;
  city: string;
  pincode?: string | null;
  lat: number;
  lng: number;
  is_default?: boolean;
}): Promise<AddressResponse> {
  const { data } = await apiClient.post<AddressResponse>("/api/addresses", payload);
  return data;
}

export async function updateAddress(
  id: string,
  payload: Partial<{
    label: string;
    line1: string;
    city: string;
    pincode: string | null;
    lat: number;
    lng: number;
    is_default: boolean;
  }>
): Promise<AddressResponse> {
  const { data } = await apiClient.put<AddressResponse>(`/api/addresses/${id}`, payload);
  return data;
}

export async function deleteAddress(id: string): Promise<void> {
  await apiClient.delete(`/api/addresses/${id}`);
}

// Catalog
export interface RestaurantQueryParams {
  query?: string;
  city?: string;
  cuisine?: string;
  veg_only?: boolean;
  max_price_band?: number;
  min_rating?: number;
  max_eta_minutes?: number;
  open_only?: boolean;
}

export async function fetchRestaurants(params: RestaurantQueryParams): Promise<RestaurantSummary[]> {
  const cleanParams: Record<string, string | number | boolean> = {};
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== "" && v !== false) {
      cleanParams[k] = v;
    }
  }
  const { data } = await apiClient.get<RestaurantSummary[]>("/api/restaurants", {
    params: cleanParams,
  });
  return data;
}

export async function fetchRestaurantMenu(
  restaurantId: string,
  params?: {
    query?: string;
    veg_type?: string;
    jain_only?: boolean;
    min_spice?: number;
    max_spice?: number;
    max_price?: number;
    apply_profile_safety?: boolean;
  }
): Promise<RestaurantMenu> {
  const { data } = await apiClient.get<RestaurantMenu>(`/api/restaurants/${restaurantId}/menu`, {
    params,
  });
  return data;
}

export async function fetchDish(dishId: string): Promise<Dish> {
  const { data } = await apiClient.get<Dish>(`/api/dishes/${dishId}`);
  return data;
}

// Cart
export async function fetchCart(): Promise<Cart> {
  const { data } = await apiClient.get<Cart>("/api/cart");
  return data;
}

export async function addCartItem(dish_id: string, quantity = 1): Promise<Cart> {
  const { data } = await apiClient.post<Cart>("/api/cart/items", { dish_id, quantity });
  return data;
}

export async function updateCartItem(dish_id: string, quantity: number): Promise<Cart> {
  const { data } = await apiClient.put<Cart>(`/api/cart/items/${dish_id}`, { quantity });
  return data;
}

export async function removeCartItem(dish_id: string): Promise<Cart> {
  const { data } = await apiClient.delete<Cart>(`/api/cart/items/${dish_id}`);
  return data;
}

export async function clearCart(): Promise<Cart> {
  const { data } = await apiClient.delete<Cart>("/api/cart");
  return data;
}

// Orders & High-Value Approval
export async function previewOrder(payload?: {
  address_id?: string | null;
  budget_limit?: number | null;
}): Promise<OrderPreview> {
  const { data } = await apiClient.post<OrderPreview>("/api/orders/preview", payload ?? {});
  return data;
}

export async function fetchHighValueApprovalView(confirmationRecordId: string): Promise<{
  view: HighValueApprovalView;
  csrfToken: string;
}> {
  const resp = await apiClient.get<HighValueApprovalView>(
    `/api/orders/high-value/${confirmationRecordId}`,
    { withCredentials: true }
  );
  const csrfToken = (resp.headers["x-csrf-token"] as string | undefined) || "";
  return { view: resp.data, csrfToken };
}

export async function approveHighValueOrder(payload: {
  confirmation_record_id: string;
  cart_snapshot_hash: string;
  csrfToken: string;
}): Promise<HighValueApproveResponse> {
  const { data } = await apiClient.post<HighValueApproveResponse>(
    "/api/orders/high-value/approve",
    {
      confirmation_record_id: payload.confirmation_record_id,
      cart_snapshot_hash: payload.cart_snapshot_hash,
    },
    {
      withCredentials: true,
      headers: { "X-CSRF-Token": payload.csrfToken },
    }
  );
  return data;
}

export async function placeOrder(confirmation_id: string): Promise<Order> {
  const { data } = await apiClient.post<Order>("/api/orders", { confirmation_id });
  return data;
}

export async function fetchOrders(): Promise<Order[]> {
  const { data } = await apiClient.get<Order[]>("/api/orders");
  return data;
}

export async function fetchOrder(orderId: string): Promise<Order> {
  const { data } = await apiClient.get<Order>(`/api/orders/${orderId}`);
  return data;
}

export async function trackOrder(orderId: string): Promise<Order> {
  const { data } = await apiClient.get<Order>(`/api/orders/${orderId}/track`);
  return data;
}

export async function cancelOrder(orderId: string, reason?: string): Promise<Order> {
  const { data } = await apiClient.post<Order>(`/api/orders/${orderId}/cancel`, { reason });
  return data;
}

// Genie conversations & preferences
export async function fetchConversations(): Promise<ConversationSummary[]> {
  const { data } = await apiClient.get<ConversationSummary[]>("/api/genie/conversations");
  return data;
}

export async function fetchConversationDetail(id: string): Promise<ConversationDetail> {
  const { data } = await apiClient.get<ConversationDetail>(`/api/genie/conversations/${id}`);
  return data;
}

export async function deleteConversation(id: string): Promise<void> {
  await apiClient.delete(`/api/genie/conversations/${id}`);
}

export async function fetchPreferences(): Promise<Record<string, unknown>> {
  const { data } = await apiClient.get<Record<string, unknown>>("/api/genie/preferences");
  return data;
}

export async function updatePreference(
  key: string,
  value: unknown
): Promise<Record<string, unknown>> {
  const { data } = await apiClient.put<Record<string, unknown>>("/api/genie/preferences", {
    key,
    value,
  });
  return data;
}
