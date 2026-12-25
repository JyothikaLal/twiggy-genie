import { useState } from "react";
import { type Cart, type Preview, type Pending, type ChatMessage, type Order, type ToolTrace, money, diets, allergens, orderStatus } from "./types";

const toolNames: Record<string, string> = { search_restaurants: "Find restaurants", get_menu: "Check menu", add_to_cart: "Update cart", view_cart: "Read cart", preview_order: "Verify checkout", place_order: "Place order", track_order: "Track order", cancel_order: "Cancel order" };
function ToolRow({ trace }: { trace: ToolTrace }) {
  return <details className="tool-row"><summary><span className={`tool-icon ${trace.ok === false ? "blocked" : trace.ok ? "ok" : "working"}`}>{trace.ok === false ? "!" : trace.ok ? "✓" : "·"}</span><span>{toolNames[trace.name] ?? trace.name}<small>{trace.name}</small></span><span className="tool-time">{trace.ok === undefined ? "Running…" : trace.ok ? `${trace.latency_ms ?? 0} ms` : "Blocked"}</span></summary><div className="tool-json"><b>Arguments</b><pre>{JSON.stringify(trace.arguments ?? {}, null, 2)}</pre>{trace.summary !== undefined && <><b>Result</b><pre>{JSON.stringify(trace.summary, null, 2)}</pre></>}</div></details>;
}
export function Message({ message, active }: { message: ChatMessage; active: boolean }) {
  const [expanded, setExpanded] = useState(true);
  const m = message.result?.metrics;
  const mode = m?.mode === "groq" ? "Groq AI" : m?.mode === "groq_fallback" ? "Local fallback" : "Local ordering";
  return <article className={`message ${message.role}`}>
    {message.role === "assistant" && <span className="genie-avatar" aria-hidden="true">✦</span>}
    <div className="message-body">
      {message.role === "assistant" && <div className="message-byline">Genie {active && <span className="busy-dot" aria-label="Responding" />}</div>}
      {Boolean(message.traces?.length) && <div className="trace"><button className="trace-toggle" aria-expanded={expanded} onClick={() => setExpanded(v => !v)}><span>⚡ Tool activity · {message.traces!.length}</span><span>{expanded ? "−" : "+"}</span></button>{expanded && <div>{message.traces!.map(t => <ToolRow key={t.call_id} trace={t} />)}</div>}</div>}
      {message.notices?.map((notice, i) => <p className="notice" key={i}>{notice}</p>)}
      {message.text ? <div className="message-text">{message.text}</div> : active ? <p className="thinking">Checking your request<span className="dots">…</span></p> : null}
      {message.failed && <p className="small muted">Refresh your cart or orders before trying again. No automatic retry was made.</p>}
      {m && <div className="message-metrics"><span className={m.mode === "groq_fallback" ? "mode-fallback" : ""}>{mode}</span><span>{m.tool_calls} tools</span><span>{(m.latency_ms / 1000).toFixed(1)}s</span></div>}
    </div>
  </article>;
}

export function CartPanel({ cart, preview, pending, busy, send, ready, now, refresh }: {
  cart: Cart | null; preview: Preview | null; pending: Pending | null; busy: boolean; send: (s: string) => void; ready: boolean; now: number; refresh: () => void;
}) {
  const same = preview && cart && preview.cart.version === cart.version && preview.cart.profile_version === cart.profile_version && preview.total === cart.total;
  const expiry = pending ? Date.parse(pending.expires_at) : 0;
  const valid = Boolean(pending && preview && same && Number.isFinite(expiry) && expiry > now && pending.status === preview.status && pending.total === preview.total);
  const canAct = ready && !busy;
  const isReview = pending?.status === "ADDITIONAL_APPROVAL_REQUIRED";
  return <section className="panel cart-panel" aria-label="Live cart">
    <header className="panel-header"><div><h2>Your cart <span className="count">{cart?.item_count ?? 0}</span></h2><p>{cart?.restaurant_name || "Your meal starts here"}</p></div><button className="icon-button" title="Refresh cart" aria-label="Refresh cart" disabled={busy} onClick={refresh}>↻</button></header>
    {cart === null ? <div className="empty-box"><p>Loading cart…</p></div> : cart.items.length === 0 ? <div className="cart-empty"><span className="bag-icon" aria-hidden="true">♧</span><strong>Your cart is empty</strong><p>Ask Genie to find something delicious.</p></div> : <>
      <div className="cart-lines">{cart.items.map(item => <div className="cart-line" key={item.dish.id}>
        <div className={`food-mark ${item.dish.veg_type}`} title={item.dish.veg_type}><i /></div>
        <div className="line-info"><strong>{item.dish.name}</strong><span>{money(item.dish.price)} each · Spice {item.dish.spice_level}/5</span><span className="small">Allergens: {item.dish.allergens.map(a => allergens[a] ?? a).join(", ") || "None listed"}</span>
          <div className="line-actions">{cart.items.length === 1 && <div className="quantity"><button disabled={!canAct || item.quantity <= 1} aria-label="Decrease quantity" onClick={() => send(`make it ${item.quantity - 1}`)}>−</button><b>{item.quantity}</b><button disabled={!canAct || item.quantity >= 99} aria-label="Increase quantity" onClick={() => send(`make it ${item.quantity + 1}`)}>+</button></div>}{cart.items.length !== 1 && <span>Qty {item.quantity}</span>}<button type="button" className="text-button subtle" disabled={!canAct} onClick={() => send(`remove ${item.dish.id}`)}>Remove</button></div>
        </div><strong className="line-price">{money(item.line_total)}</strong>
      </div>)}</div>
      {cart.issues.length > 0 && <div className="notice warning" role="status">{cart.issues.map((issue, i) => <p key={i}>{issue.message}</p>)}</div>}
      <div className="cart-totals"><div><span>Estimated delivery</span><strong>{cart.eta_minutes ?? "—"} min</strong></div><div><span>Saved budget</span><strong>{money(cart.profile_budget)}</strong></div><div className="total"><span>Total</span><strong>{money(cart.total)}</strong></div></div>
      {(cart.requires_budget_approval || cart.requires_large_order_approval) && <p className="notice warning">Additional spending approval required.</p>}
      {cart.effective_constraints?.max_total && <p className="small muted">Request limit: {money(cart.effective_constraints.max_total)}</p>}
      {cart.effective_constraints?.max_eta_minutes && <p className="small muted">Delivery limit: {cart.effective_constraints.max_eta_minutes} min</p>}
      <div className="checkout">
        {valid && preview ? <><div className={`approval ${isReview ? "spending" : ""}`}><strong>{isReview ? "Review additional spending" : "Ready to confirm"}</strong><p>{preview.delivery_address} · {preview.eta_minutes} min</p><p>{isReview ? "This is a separate approval; ordering requires another confirmation." : "Only confirm if the items, total and delivery address look right."}</p><small>Review expires in {Math.max(0, Math.ceil((expiry - now) / 1000))}s</small></div><button className="primary full" disabled={!canAct} onClick={() => send("yes")}>{isReview ? `Approve spending · ${money(preview.total)}` : `Confirm simulated order · ${money(preview.total)}`}</button><button className="secondary full" disabled={!canAct} onClick={() => send("no")}>Not now</button></> :
          <><button className="primary full" disabled={!canAct || !cart.ready_for_preview} onClick={() => send("preview cart")}>Review cart</button>{pending && <p className="small muted">This preview may be stale or expired. Request a fresh review.</p>}</>}
        <button className="text-button" disabled={!canAct} onClick={() => { if (window.confirm("Clear all items from your cart?")) send("clear cart"); }}>Clear cart</button>
      </div>
    </>}
    <footer className="panel-footer">Simulated orders only · No real payment</footer>
  </section>;
}
const steps: Order["status"][] = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
export function OrderCard({ order, busy, send }: { order: Order; busy: boolean; send: (s: string) => void }) {
  const position = steps.indexOf(order.status);
  const terminal = order.status === "DELIVERED" || order.status === "CANCELLED";
  return <article className="order-card"><div className="order-top"><strong>{order.restaurant_name}</strong><span className={`status-pill ${order.status === "CANCELLED" ? "cancelled" : ""}`}>{orderStatus[order.status]}</span></div><div className="small muted">{order.items.map(i => `${i.quantity} × ${i.name}`).join(" · ")}</div><div className="order-meta"><strong>{money(order.total)}</strong><span>{terminal ? new Date(order.created_at).toLocaleDateString("en-IN") : `${order.remaining_eta_minutes} min remaining`}</span></div>
    {position >= 0 && <div className="timeline" role="list" aria-label="Order status">{steps.map((s, i) => <div key={s} className={i <= position ? "reached" : ""} role="listitem" aria-current={i === position ? "step" : undefined}><span>{i <= position ? "✓" : ""}</span><small>{["Placed", "Accepted", "Preparing", "On the way", "Delivered"][i]}</small></div>)}</div>}
    <details><summary className="small muted">Order details</summary><p className="small">{order.address}</p><p className="order-id small">{order.order_id}</p></details>
    {order.can_cancel && <button className="text-button danger" disabled={busy} onClick={() => { if (window.confirm("Cancel this simulated order?")) send(`cancel order ${order.order_id}`); }}>Cancel order</button>}
  </article>;
}
export function Preferences({ profile }: { profile: { diet: keyof typeof diets; allergens: string[]; budget: number; city: string } }) {
  return <div className="preference-chips"><span className="diet-chip">{diets[profile.diet]}</span><span>{money(profile.budget)} budget</span>{profile.allergens.length > 0 && <span className="allergy-chip">No {profile.allergens.map(a => allergens[a] ?? a).join(", ")}</span>}</div>;
}
