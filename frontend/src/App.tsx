import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, post, streamChat } from "./api";
import { ProfileForm } from "./ProfileForm";
import { CartPanel, Message, OrderCard, Preferences } from "./Panels";
import type { AuthResponse, Profile, ProfileFields, Cart, ChatMessage, History, Session, Pending, Preview, Order, TurnResult, StreamEvent } from "./types";
import { diets, money } from "./types";

const TOKEN_KEY = "twiggy.session.v1";
const savedToken = () => { try { return sessionStorage.getItem(TOKEN_KEY) || ""; } catch { return ""; } };
const saveToken = (token: string) => { try { token ? sessionStorage.setItem(TOKEN_KEY, token) : sessionStorage.removeItem(TOKEN_KEY); } catch { /* session memory still works */ } };
const sessionKey = (id: string) => `twiggy.chat.${id}`;
const messageOf = (error: unknown) => error instanceof Error ? error.message : "Something went wrong. Try again.";
function Brand() { return <div className="brand"><span className="brand-mark" aria-hidden="true">✦</span><div>Twiggy<span>Genie</span></div></div>; }

function Auth({ onAuth, note }: { onAuth: (token: string, profile: Profile) => void; note: string }) {
  const [signup, setSignup] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lock = useRef(false);
  async function authenticate(body: unknown, endpoint: string) {
    if (lock.current) return;
    lock.current = true; setBusy(true); setError("");
    try {
      const result = await api<AuthResponse>(endpoint, undefined, post(body));
      onAuth(result.token, result.profile);
    } catch (e) { setError(messageOf(e)); }
    finally { lock.current = false; setBusy(false); }
  }
  async function demo() {
    if (lock.current) return;
    lock.current = true; setBusy(true); setError("");
    try {
      const { token } = await api<{ token: string }>("/eval/token", undefined, post({ city: "Bengaluru", diet: "veg", allergens: ["peanut"], budget: 500 }));
      const p = await api<Profile>("/profile", token);
      onAuth(token, p);
    } catch (e) { setError(messageOf(e)); }
    finally { lock.current = false; setBusy(false); }
  }
  return <main className="auth-page"><div className="auth-splash"><Brand /><div className="auth-story"><span className="eyebrow">YOUR PERSONAL FOOD ASSISTANT</span><h1>Good food.<br />Less thinking.</h1><p>Tell Genie what you're craving. Get food that fits your taste, budget and dietary preferences.</p><div className="sample-bubble">“Something spicy under ₹300, no peanuts.”</div><div className="sample-answer"><span className="genie-avatar">✦</span><div><b>Genie</b><p>I'll find a suitable meal and show you the cart before ordering.</p></div></div></div><small>For six cities across India · Simulated food delivery</small></div>
    <div className="auth-side"><div className="auth-card"><div className="mobile-brand"><Brand /></div><h2>{signup ? "Create your account" : "Welcome back"}</h2><p className="muted">{signup ? "Set your preferences so Genie can order safely." : "Sign in to your personal food assistant."}</p>
      {note && <p className="notice">{note}</p>}{error && <p className="error" role="alert">{error}</p>}
      <div className="auth-tabs"><button type="button" disabled={busy} aria-pressed={!signup} className={!signup ? "active" : ""} onClick={() => { setSignup(false); setError(""); }}>Sign in</button><button type="button" disabled={busy} aria-pressed={signup} className={signup ? "active" : ""} onClick={() => { setSignup(true); setError(""); }}>Sign up</button></div>
      {signup ? <ProfileForm signup busy={busy} onSubmit={body => authenticate(body, "/auth/signup")} /> : <form className="profile-form" onSubmit={(e: FormEvent) => { e.preventDefault(); authenticate({ email: email.trim(), password }, "/auth/login"); }}><fieldset disabled={busy}><label>Email<input type="email" autoComplete="email" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" /></label><label>Password<input type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} placeholder="Your password" /></label><button type="submit" className="primary full">{busy ? "Please wait…" : "Sign in"}</button></fieldset></form>}
      <div className="or"><span>or</span></div><button className="secondary full" disabled={busy} onClick={demo}>Try a fresh demo account</button><p className="small muted centered">Demo: Bengaluru · Vegetarian · Peanut exclusion · ₹500 budget</p></div></div>
  </main>;
}

function restoredMessages(history: History): ChatMessage[] {
  return history.messages.filter(m => m.role === "user" || m.role === "assistant").map(m => ({
    id: String(m.id), role: m.role as "user" | "assistant", text: m.content.text ?? "",
    result: m.role === "assistant" && m.content.metrics && m.content.status ? m.content as TurnResult : undefined,
  }));
}

function Workspace({ token, initialProfile, onLogout }: { token: string; initialProfile: Profile; onLogout: (note?: string) => void }) {
  const [profile, setProfile] = useState(initialProfile);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [sid, setSid] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [cart, setCart] = useState<Cart | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [syncError, setSyncError] = useState("");
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [profileError, setProfileError] = useState("");
  const [mobileTab, setMobileTab] = useState<"chat" | "cart" | "orders" | "history">("chat");
  const [now, setNow] = useState(Date.now());
  const [activeMessage, setActiveMessage] = useState("");
  const syncVersion = useRef(0);
  const lock = useRef(false), mounted = useRef(true), abortRef = useRef<AbortController | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (editing && dialogRef.current && !dialogRef.current.open) dialogRef.current.showModal(); }, [editing]);
  const scrollRef = useRef<HTMLDivElement>(null), textareaRef = useRef<HTMLTextAreaElement>(null), nearBottom = useRef(true);
  const handle = useCallback((e: unknown, sync = false) => {
    if (!mounted.current) return;
    if (e instanceof ApiError && e.status === 401) { onLogout("Your session expired. Please sign in again."); return; }
    (sync ? setSyncError : setError)(messageOf(e));
  }, [onLogout]);
  const refresh = useCallback(async () => {
    if (lock.current) return;
    const version = ++syncVersion.current;
    try {
      const [c, o] = await Promise.all([api<Cart>("/cart", token), api<{ orders: Order[] }>("/orders?limit=20", token)]);
      if (!mounted.current || lock.current || version !== syncVersion.current) return;
      setCart(c); setOrders(o.orders); setSyncError("");
    } catch (e) { if (version === syncVersion.current && !lock.current) handle(e, true); }
  }, [token, handle]);
  const load = useCallback(async (id: string) => {
    const [h, c, o] = await Promise.all([api<History>(`/chat/sessions/${encodeURIComponent(id)}`, token), api<Cart>("/cart", token), api<{ orders: Order[] }>("/orders?limit=20", token)]);
    if (!mounted.current) return;
    const msg = restoredMessages(h);
    // Restore a preview only if it accompanies the last completed assistant
    // turn and is still pending on the server. Cart/profile versions are
    // independently checked again in CartPanel and checkout services.
    const last = msg.at(-1)?.result;
    setMessages(msg); setCart(c); setOrders(o.orders); setSid(id);
    setPending(h.pending); setPreview(h.pending && last?.preview ? last.preview : null);
    try { sessionStorage.setItem(sessionKey(profile.id), id); } catch { /* optional */ }
    nearBottom.current = true;
  }, [token, profile.id]);
  useEffect(() => {
    mounted.current = true;
    async function initialize() {
      lock.current = true;
      try {
        let { sessions: list } = await api<{ sessions: Session[] }>("/chat/sessions", token);
        if (!list.length) { const first = await api<Session>("/chat/sessions", token, post()); list = [first]; }
        if (!mounted.current) return;
        setSessions(list);
        let last = "";
        try { last = sessionStorage.getItem(sessionKey(initialProfile.id)) ?? ""; } catch { /* optional */ }
        await load(list.find(s => s.session_id === last)?.session_id ?? list[0].session_id);
      } catch (e) { handle(e); }
      finally { lock.current = false; if (mounted.current) setLoading(false); }
    }
    initialize();
    return () => { mounted.current = false; abortRef.current?.abort(); };
  }, [token, initialProfile.id, load, handle]);
  useEffect(() => {
    const timer = window.setInterval(() => { setNow(Date.now()); if (!lock.current && document.visibilityState === "visible") void refresh(); }, 4000);
    const focus = () => { if (!lock.current) void refresh(); };
    window.addEventListener("focus", focus);
    return () => { clearInterval(timer); window.removeEventListener("focus", focus); };
  }, [refresh]);
  useEffect(() => { if (nearBottom.current && scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight; }, [messages, activeMessage, mobileTab]);
  async function switchChat(id?: string) {
    if (lock.current) return;
    lock.current = true; ++syncVersion.current; setLoading(true); setError(""); setMobileTab("chat");
    try {
      if (!id) {
        const next = await api<Session>("/chat/sessions", token, post());
        setSessions(prev => [next, ...prev]); id = next.session_id;
      }
      await load(id);
      setText("");
    } catch (e) { handle(e); }
    finally { lock.current = false; if (mounted.current) setLoading(false); }
  }
  function updateMessage(id: string, update: (m: ChatMessage) => ChatMessage) { setMessages(prev => prev.map(m => m.id === id ? update(m) : m)); }
  async function send(raw: string) {
    const message = raw.trim();
    if (!message || message.length > 1600 || !sid || lock.current || loading || editing) return;
    lock.current = true; ++syncVersion.current; setBusy(true); setError(""); setPending(null); setPreview(null); setText(""); setMobileTab("chat");
    const id = `local-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    setActiveMessage(id); nearBottom.current = true;
    setMessages(prev => [...prev, { id: id + "-user", role: "user", text: message }, { id, role: "assistant", text: "", traces: [], notices: [] }]);
    abortRef.current = new AbortController();
    const onEvent = (e: StreamEvent) => {
      if (!mounted.current) return;
      switch (e.type) {
        case "tool_call": updateMessage(id, m => ({ ...m, traces: [...(m.traces ?? []), { call_id: e.call_id, name: e.name, arguments: e.arguments }] })); break;
        case "tool_result": updateMessage(id, m => ({ ...m, traces: (m.traces ?? []).map(t => t.call_id === e.call_id ? { ...t, ok: e.ok, summary: e.summary, latency_ms: e.latency_ms } : t) })); break;
        case "notice": updateMessage(id, m => ({ ...m, notices: [...(m.notices ?? []), e.message] })); break;
        case "cart": setCart(e.cart); break;
        case "preview": setPreview(e.preview); setCart(e.preview.cart); break;
        case "order": setOrders(prev => [e.order, ...prev.filter(o => o.order_id !== e.order.order_id)]); break;
        case "delta": updateMessage(id, m => ({ ...m, text: m.text + e.text })); break;
        case "done": updateMessage(id, m => ({ ...m, text: e.result.text, result: e.result })); if (e.result.cart) setCart(e.result.cart); setPreview(e.result.preview); setPending(e.result.pending); break;
      }
    };
    try { await streamChat(token, sid, message, onEvent, abortRef.current.signal); }
    catch (e) {
      if (!mounted.current) return;
      setPending(null); setPreview(null);
      updateMessage(id, m => ({ ...m, failed: true, text: m.text || "The response was interrupted." }));
      handle(e);
      // Do not replay a failed user message: an order might have committed.
    } finally {
      lock.current = false;
      if (mounted.current) { setBusy(false); setActiveMessage(""); setNow(Date.now()); void refresh(); }
    }
  }
  async function saveProfile(fields: ProfileFields) {
    if (lock.current) return;
    lock.current = true; ++syncVersion.current; setSaving(true); setProfileError("");
    try {
      setProfile(await api<Profile>("/profile", token, { method: "PATCH", body: JSON.stringify(fields) }));
      setPending(null); setPreview(null); setEditing(false);
    } catch (e) { if (e instanceof ApiError && e.status === 401) handle(e); else setProfileError(messageOf(e)); }
    finally { lock.current = false; if (mounted.current) { setSaving(false); void refresh(); } }
  }
  async function logout() {
    if (lock.current) return;
    lock.current = true; setLoading(true);
    try { await api<void>("/auth/logout", token, post()); onLogout(); }
    catch (e) { onLogout(e instanceof ApiError && e.status === 401 ? "" : "Signed out locally. Server revocation could not be verified."); }
  }
  const disabled = busy || loading || saving || editing;
  const latestOrders = orders.slice(0, 8);
  const suggestions = [`Something spicy under ₹300, ready in 30 minutes`, `Suggest a ${profile.diet === "nonveg" ? "meal" : "vegetarian meal"} under ₹${profile.budget}`, "Find South Indian food", "Show my cart"];
  return <div className="app-shell" data-mobile-tab={mobileTab}>
    <aside className="sidebar"><Brand /><button className="primary new-chat" disabled={disabled} onClick={() => switchChat()}>＋ New chat</button><div className="sidebar-label">CONVERSATIONS</div><nav className="sessions" aria-label="Chat history">{sessions.map((s, i) => <button key={s.session_id} className={sid === s.session_id ? "selected" : ""} disabled={disabled} onClick={() => switchChat(s.session_id)}><span className="history-icon">◫</span><span>{i === 0 ? "Latest chat" : `Chat ${sessions.length - i}`}<small>{new Date(s.created_at).toLocaleString("en-IN", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</small></span></button>)}</nav><div className="sidebar-bottom"><button className="profile-link" disabled={disabled} onClick={() => { setProfileError(""); setEditing(true); }}><span className="profile-avatar">{profile.is_eval ? "D" : profile.email[0].toUpperCase()}</span><span><b>{profile.is_eval ? "Demo account" : profile.email.split("@")[0]}</b><small>{profile.city} · {diets[profile.diet]}</small></span><span>›</span></button><button className="secondary full" disabled={disabled} onClick={logout}>Sign out</button></div></aside>
    <main className="chat-column"><header className="chat-header"><div><div className="header-title"><span className="mobile-mark">✦</span><h1>Genie</h1><span className="online-dot" /> <span className="small muted">Food assistant</span></div><div className="location-label">Delivering to <strong>{profile.city}</strong></div></div><button className="secondary preferences-button" disabled={disabled} onClick={() => { setProfileError(""); setEditing(true); }}>Preferences</button></header>
      <div className="profile-strip"><Preferences profile={profile} /></div>
      <div className="chat-scroll" ref={scrollRef} onScroll={e => { const t = e.currentTarget; nearBottom.current = t.scrollHeight - t.scrollTop - t.clientHeight < 100; }}>
        {loading && <p className="notice" role="status">Loading conversation…</p>}
        {error && <div className="notice error" role="alert">{error}<button className="text-button" onClick={() => setError("")}>Dismiss</button>{!sid && <button className="secondary" disabled={disabled} onClick={() => switchChat()}>New chat</button>}</div>}
        {!loading && !messages.length && <div className="welcome"><div className="welcome-icon">✦</div><h2>What are you craving?</h2><p>Tell me what you like, how much you'd like to spend and when you need it.</p><div className="suggestions">{suggestions.map((s, i) => <button key={s} disabled={disabled} onClick={() => { setText(s); textareaRef.current?.focus(); }}><span className="suggestion-icon">{["🌶", "₹", "🍛", "≡"][i]}</span><span>{s}</span><span className="arrow">↗</span></button>)}</div></div>}
        <div className="messages" aria-label="Conversation">{messages.map(m => <Message key={m.id} message={m} active={activeMessage === m.id} />)}</div>
      </div>
      <div className="composer-wrap"><form className="composer" onSubmit={e => { e.preventDefault(); void send(text); }}><textarea ref={textareaRef} aria-label="Message Genie" placeholder={busy ? "Genie is working…" : "Ask Genie for something delicious…"} value={text} maxLength={1600} rows={2} disabled={disabled || !sid} onChange={e => setText(e.target.value)} onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(text); } }} /><button type="submit" className="send-button" aria-label="Send message" disabled={disabled || !sid || !text.trim()}>{busy ? "…" : "↑"}</button></form><p className="composer-note">Orders are simulated. Genie always asks before placing an order.</p></div>
    </main>
    <aside className="right-column"><CartPanel cart={cart} preview={preview} pending={pending} busy={disabled} send={send} ready={!!sid} now={now} refresh={refresh} /><section className="panel orders-panel" aria-label="Order history"><header className="panel-header"><div><h2>Order activity</h2><p>Updates every 4 seconds</p></div><button className="icon-button" title="Refresh orders" aria-label="Refresh orders" disabled={disabled} onClick={refresh}>↻</button></header>{syncError && <p className="notice error">{syncError}</p>}{latestOrders.length ? latestOrders.map(o => <OrderCard key={o.order_id} order={o} busy={disabled || !sid} send={send} />) : <p className="empty-orders">No orders yet. Your delivery progress will appear here.</p>}</section></aside>
    <nav className="mobile-nav" aria-label="Workspace navigation">{([["chat", "Chat"], ["cart", `Cart (${cart?.item_count ?? 0})`], ["orders", "Orders"], ["history", "Chats"]] as const).map(([id, title]) => <button key={id} aria-current={mobileTab === id ? "page" : undefined} onClick={() => setMobileTab(id)}>{title}</button>)}</nav>
    {editing && <dialog ref={dialogRef} className="modal" aria-labelledby="profile-title" onCancel={e => { e.preventDefault(); if (!saving) setEditing(false); }}><header><div><h2 id="profile-title">Your preferences</h2><p className="muted small">Changes are validated against your cart.</p></div><button className="icon-button" aria-label="Close preferences" disabled={saving} onClick={() => setEditing(false)}>×</button></header>{profileError && <p className="error" role="alert">{profileError}</p>}<ProfileForm initial={profile} busy={saving} onSubmit={saveProfile} /></dialog>}
  </div>;
}

export default function App() {
  const [token, setToken] = useState(savedToken);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [checking, setChecking] = useState(Boolean(token));
  const [note, setNote] = useState("");
  const logout = useCallback((message = "") => { saveToken(""); setToken(""); setProfile(null); setChecking(false); setNote(message); }, []);
  useEffect(() => {
    if (!token || profile) return;
    let alive = true;
    api<Profile>("/profile", token).then(p => { if (alive) { setProfile(p); setChecking(false); } }).catch(e => { if (alive) logout(e instanceof ApiError && e.status === 401 ? "Please sign in again." : messageOf(e)); });
    return () => { alive = false; };
  }, [token, profile, logout]);
  if (checking) return <main className="boot"><Brand /><p>Loading your Genie workspace…</p></main>;
  if (!token || !profile) return <Auth note={note} onAuth={(t, p) => { saveToken(t); setToken(t); setProfile(p); setChecking(false); setNote(""); }} />;
  return <Workspace key={token} token={token} initialProfile={profile} onLogout={logout} />;
}
