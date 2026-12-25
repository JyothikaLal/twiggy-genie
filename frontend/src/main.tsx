import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";

type Health = { status: string; restaurants: number; dishes: number; open_restaurants: number };

function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    fetch("/api/health").then(async (r) => {
      if (!r.ok) throw new Error("Backend database unavailable");
      return r.json() as Promise<Health>;
    }).then(setHealth).catch((e: Error) => setError(e.message));
  }, []);
  return <main className="min-h-screen bg-[#faf7f2] px-6 py-16 text-[#28251f]">
    <section className="mx-auto max-w-2xl">
      <p className="font-semibold text-[#ad592b]">Twiggy Genie</p>
      <h1 className="mt-3 text-4xl font-semibold tracking-tight">Commerce foundation</h1>
      <p className="mt-3 text-stone-600">Development health check. Sign-in and ordering will be added in later phases.</p>
      <div className="mt-8 rounded-2xl border border-stone-200 bg-white p-6">
        {error ? <p role="alert" className="text-red-700">{error}</p> : health ? <>
          <p className="mb-4 font-medium text-green-800">Database connected</p>
          <dl className="grid grid-cols-2 gap-4">
            <div><dt>Restaurants</dt><dd className="text-3xl font-semibold">{health.restaurants}</dd></div>
            <div><dt>Dishes</dt><dd className="text-3xl font-semibold">{health.dishes}</dd></div>
            <div><dt>Open restaurants</dt><dd className="text-3xl font-semibold">{health.open_restaurants}</dd></div>
          </dl>
        </> : <p>Checking backend…</p>}
      </div>
    </section>
  </main>;
}
createRoot(document.getElementById("root")!).render(<React.StrictMode><App /></React.StrictMode>);
