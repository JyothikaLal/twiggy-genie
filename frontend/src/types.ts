export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";
export type Profile = { id: string; email: string; address: string; city: string; lat: number; lng: number; diet: Diet; allergens: string[]; budget: number; profile_version: number; is_eval: boolean };
export type ProfileFields = Pick<Profile, "address" | "city" | "diet" | "allergens" | "budget"> & { lat?: number; lng?: number };
export type AuthResponse = { token: string; expires_at: string; profile: Profile };
export type Issue = { code: string; message: string; dish_id?: string | null };
export type Constraints = { diet: Diet | null; exclude_allergens: string[]; max_total: number | null; max_eta_minutes: number | null };
export type Dish = { id: string; name: string; veg_type: "veg" | "egg" | "nonveg"; jain_friendly: boolean; spice_level: number; allergens: string[]; price: number; prep_minutes: number; eta_minutes: number; rating: number; eligible: boolean; issues: Issue[] };
export type Cart = { cart_id: string; version: number; profile_version: number; restaurant_id: string | null; restaurant_name: string | null; items: { dish: Dish; quantity: number; line_total: number }[]; item_count: number; total: number; eta_minutes: number | null; constraints: Constraints; effective_constraints: Constraints; profile_budget: number; requires_budget_approval: boolean; requires_large_order_approval: boolean; ready_for_preview: boolean; issues: Issue[] };
export type OrderStatus = "PLACED" | "ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED" | "CANCELLED";
export type Order = { order_id: string; restaurant_name: string; status: OrderStatus; total: number; eta_minutes: number; remaining_eta_minutes: number; address: string; city: string; created_at: string; can_cancel: boolean; items: { dish_id: string; name: string; unit_price: number; quantity: number; line_total: number }[] };
export type ApprovalStatus = "ADDITIONAL_APPROVAL_REQUIRED" | "CONFIRMATION_REQUIRED";
export type Pending = { status: ApprovalStatus; total: number; expires_at: string };
export type Preview = Pending & { cart: Cart; message: string; delivery_city: string; delivery_address: string; eta_minutes: number; review_reasons: string[]; review_acknowledged: boolean };
export type Metrics = { mode: "rules" | "groq" | "groq_fallback"; model: string | null; tool_calls: number; model_calls: number; latency_ms: number; cost_usd: number | null };
export type TurnResult = { turn_id: string; session_id: string; text: string; status: string; cart: Cart | null; preview: Preview | null; order: Order | null; pending: Pending | null; metrics: Metrics };
export type Session = { session_id: string; created_at: string; pending: Pending | null };
export type History = { session_id: string; pending: Pending | null; messages: { id: number | string; role: string; content: { text?: string; turn_id?: string } & Partial<TurnResult>; created_at: string }[] };
export type ToolTrace = { call_id: string; name: string; arguments?: unknown; ok?: boolean; summary?: unknown; latency_ms?: number };
export type ChatMessage = { id: string; role: "user" | "assistant"; text: string; traces?: ToolTrace[]; notices?: string[]; result?: TurnResult; failed?: boolean };
export type StreamEvent =
  | { type: "meta"; session_id: string; turn_id: string }
  | ({ type: "tool_call" } & Pick<ToolTrace, "call_id" | "name" | "arguments">)
  | ({ type: "tool_result" } & Required<Pick<ToolTrace, "call_id" | "name" | "ok" | "summary" | "latency_ms">>)
  | { type: "cart"; cart: Cart }
  | { type: "preview"; preview: Preview }
  | { type: "order"; order: Order }
  | { type: "notice"; message: string }
  | { type: "delta"; text: string }
  | { type: "done"; result: TurnResult }
  | { type: "error"; message: string };
export const cities = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
export const diets: Record<Diet, string> = { veg: "Vegetarian", jain: "Jain", eggetarian: "Eggetarian", nonveg: "Non-vegetarian" };
export const allergens: Record<string, string> = { peanut: "Peanuts", tree_nut: "Tree nuts", dairy: "Dairy", gluten: "Gluten", soy: "Soy", egg: "Egg", shellfish: "Shellfish" };
export const money = (n: number) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(n);
export const orderStatus: Record<OrderStatus, string> = { PLACED: "Order placed", ACCEPTED: "Accepted", PREPARING: "Preparing", OUT_FOR_DELIVERY: "Out for delivery", DELIVERED: "Delivered", CANCELLED: "Cancelled" };
