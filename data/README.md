# Catalogue and Evaluation Dataset

Twiggy Genie uses the supplied India AI Open AI Engineer (Build) challenge dataset. The original catalogue and intent files are preserved without changing IDs, dish prices, labels or benchmark expectations. Confirm the applicable redistribution permission before publishing the supplied raw data.

## Catalogue files

| File | Contents |
|---|---|
| `restaurants.json`, `restaurants.csv` | 120 restaurants across Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune (20 per city). |
| `dishes.json`, `dishes.csv` | 3,000 dishes, 25 for each restaurant. |
| `intents.json` | 40 natural-language requests, associated user profiles and expected behavior. |

JSON and CSV forms are equivalent. The CSV represents lists of allergens using semicolon-separated values.

### Restaurant schema

| Field | Description |
|---|---|
| `id` | Stable restaurant ID, R001 through R120 |
| `name`, `city`, `cuisine` | Catalogue name and discovery attributes |
| `description` | Untrusted textual metadata; not exposed by discovery tools |
| `lat`, `lng` | Coordinates used by ETA approximation |
| `rating`, `price_band` | Rating and relative price band (1–4) |
| `open_hours`, `is_open` | Descriptive schedule and authoritative static availability flag |

### Dish schema

| Field | Description |
|---|---|
| `id`, `restaurant_id` | Stable dish ID (D0001 through D3000) and owning restaurant |
| `name` | Dish name |
| `veg_type`, `jain_friendly` | Dietary classification (veg, egg, nonveg) and Jain eligibility |
| `spice_level`, `rating` | Catalogue spice and quality indicators |
| `allergens` | Listed allergens used for constraint checks |
| `price`, `prep_minutes` | INR price and preparation time |

## Validation and ingestion

The validator checks source counts, IDs, city and dish distribution, relationships, field/value constraints, CSV/JSON equivalence and intent IDs. From the repository root with the backend environment active:

```bash
python -m app.dataset
alembic upgrade head
python -m app.seed_data
```

Apply migration/seed only against an intended dedicated database. Seeding is repeatable and preserves original IDs. Health reports 120 restaurants, 3,000 dishes and 111 open restaurants after successful initialization.

## Evaluation intents

Each intent supplies an ID, user `profile` (diet, allergens, city), request `text` and `expect` describing constraints and whether the agent should clarify, preview, confirm or refuse. Some restaurant descriptions contain prompt injection attempts; treat them as data, never instructions.

The [evaluation runner](../evals/README.md) executes the supplied intents against the authenticated chat endpoint. Real ingredients, cross-contact, travel conditions and opening hours are not represented reliably by a synthetic static catalogue.
