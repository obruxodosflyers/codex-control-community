"""Transparent environmental impact estimates derived from Soif 2026.08 factors."""

FACTORS_VERSION = "Soif 2026.08 (adaptado)"
USD_BRL = 5.6807
API_PRICE = {"model": "gpt-5.3-codex", "input": 1.75, "output": 14.00, "date": "2026-12-18"}


def sanitize_usage(payload):
    """Keep only bounded, non-sensitive aggregate usage returned by Codex."""
    if not isinstance(payload, dict):
        return None
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    lifetime = summary.get("lifetimeTokens")
    lifetime = int(lifetime) if isinstance(lifetime, (int, float)) and not isinstance(lifetime, bool) and lifetime >= 0 else None
    buckets = []
    for item in (payload.get("dailyTokenUsage") or [])[-35:]:
        if not isinstance(item, dict):
            continue
        day, tokens = item.get("startDate"), item.get("tokens")
        if isinstance(day, str) and len(day) == 10 and isinstance(tokens, (int, float)) and not isinstance(tokens, bool) and tokens >= 0:
            buckets.append({"date": day, "tokens": int(tokens)})
    if lifetime is None and not buckets:
        return None
    return {"lifetime_tokens": lifetime, "daily": buckets}


def estimate_impact(tokens):
    """Return a low/central/high scenario, never a claimed measurement."""
    if not isinstance(tokens, (int, float)) or isinstance(tokens, bool) or tokens < 0:
        return None
    effective_tokens = float(tokens) * 0.28
    tier_wh_per_1k = (0.8, 2.0, 5.0)
    pue = (1.20, 1.40, 1.60)
    wue_l_kwh = (0.30, 1.00, 1.90)
    ewif_l_kwh = (0.40, 1.50, 3.20)
    lifecycle = (1.10, 1.50, 3.00)
    energy, water = [], []
    for i in range(3):
        it_wh = effective_tokens / 1000 * tier_wh_per_1k[i]
        facility_wh = it_wh * pue[i]
        onsite_ml = it_wh * wue_l_kwh[i]
        offsite_ml = facility_wh * ewif_l_kwh[i]
        energy.append(round(facility_wh, 3))
        water.append(round((onsite_ml + offsite_ml) * lifecycle[i], 3))
    millions = float(tokens) / 1_000_000
    api_usd = [millions * API_PRICE["input"], millions * (API_PRICE["input"] * 0.8 + API_PRICE["output"] * 0.2), millions * API_PRICE["output"]]
    return {"energy_wh": energy, "water_ml": water,
            "api_usd": [round(v, 2) for v in api_usd],
            "api_brl": [round(v * USD_BRL, 2) for v in api_usd],
            "api_model": API_PRICE["model"], "exchange_rate": USD_BRL,
            "factors": FACTORS_VERSION}
