import { useState, type FormEvent } from "react";
import { type Profile, type ProfileFields, type Diet, cities, diets, allergens } from "./types";

export function ProfileForm({ initial, onSubmit, busy, signup = false }: {
  initial?: Profile; onSubmit: (fields: ProfileFields & { email?: string; password?: string }) => void; busy: boolean; signup?: boolean;
}) {
  const [city, setCity] = useState(initial?.city ?? "Bengaluru");
  const [address, setAddress] = useState(initial?.address ?? "");
  const [diet, setDiet] = useState<Diet>(initial?.diet ?? "veg");
  const [budget, setBudget] = useState(String(initial?.budget ?? 500));
  const [blocked, setBlocked] = useState<string[]>(initial?.allergens ?? []);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [lat, setLat] = useState("");
  const [lng, setLng] = useState("");
  const [showCoordinates, setShowCoordinates] = useState(false);
  const [error, setError] = useState("");
  function submit(e: FormEvent) {
    e.preventDefault(); setError("");
    if (Boolean(lat.trim()) !== Boolean(lng.trim())) { setError("Enter both latitude and longitude, or leave both blank."); return; }
    const data: ProfileFields = { city, address: address.trim(), diet, allergens: blocked, budget: Number(budget) };
    if (!data.address || !Number.isInteger(data.budget) || data.budget < 1 || data.budget > 1000000) { setError("Enter a delivery address and valid whole-rupee budget."); return; }
    if (lat.trim() && lng.trim()) {
      const a = Number(lat), b = Number(lng);
      if (!Number.isFinite(a) || !Number.isFinite(b) || Math.abs(a) > 90 || Math.abs(b) > 180) { setError("Enter valid coordinates."); return; }
      data.lat = a; data.lng = b;
    }
    onSubmit(signup ? { ...data, email: email.trim(), password } : data);
  }
  return <form onSubmit={submit} className="profile-form">
    <fieldset disabled={busy}>
      {signup && <div className="form-grid"><label>Email<input autoComplete="email" required type="email" value={email} onChange={e => setEmail(e.target.value)} maxLength={254} placeholder="you@example.com" /></label><label>Password<input required type="password" autoComplete="new-password" minLength={8} maxLength={128} value={password} onChange={e => setPassword(e.target.value)} placeholder="At least 8 characters" /></label></div>}
      <div className="form-grid"><label>Delivery city<select value={city} onChange={e => setCity(e.target.value)}>{cities.map(c => <option key={c}>{c}</option>)}</select></label><label>Default budget (₹)<input type="number" min={1} max={1000000} step={1} value={budget} onChange={e => setBudget(e.target.value)} required /></label></div>
      <label>Delivery address<textarea required rows={2} maxLength={500} value={address} onChange={e => setAddress(e.target.value)} placeholder="Street, building, neighbourhood" /></label>
      <label>Diet<select value={diet} onChange={e => setDiet(e.target.value as Diet)}>{Object.entries(diets).map(([id, text]) => <option key={id} value={id}>{text}</option>)}</select></label>
      <div><div className="field-label">Allergens to exclude</div><div className="allergy-options">{Object.entries(allergens).map(([id, text]) => <label key={id} className={`choice ${blocked.includes(id) ? "selected" : ""}`}><input type="checkbox" checked={blocked.includes(id)} onChange={e => setBlocked(prev => e.target.checked ? [...prev, id] : prev.filter(x => x !== id))} />{text}</label>)}</div><p className="muted small">Based on catalogue labels; real-world cross-contact cannot be guaranteed.</p></div>
      <button type="button" className="text-button" aria-expanded={showCoordinates} onClick={() => setShowCoordinates(v => !v)}>{showCoordinates ? "Hide" : "Add"} exact delivery coordinates (optional)</button>
      {showCoordinates && <div className="form-grid"><label>Latitude<input type="number" step="any" min={-90} max={90} value={lat} onChange={e => setLat(e.target.value)} /></label><label>Longitude<input type="number" step="any" min={-180} max={180} value={lng} onChange={e => setLng(e.target.value)} /></label></div>}
      <p className="small muted">Without coordinates, new or changed addresses use the dataset city-centre estimate.</p>
      {error && <p role="alert" className="error">{error}</p>}
      <button className="primary full" type="submit">{busy ? "Saving…" : signup ? "Create account" : "Save preferences"}</button>
    </fieldset>
  </form>;
}
