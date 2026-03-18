# cs2-skin-price-updater

Production-ready, zero-cost CS2 skin price updater for Supabase using GitHub Actions and community-maintained bulk data sources.

This project:

- avoids direct Steam requests
- stays within free GitHub Actions usage
- updates 1400+ skins efficiently
- can insert newly discovered skins from metadata
- preserves your existing `skins` table shape

## Data Sources

Metadata source:

- https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/skins_not_grouped.json

Price source:

- https://github.com/eovacius/csgodatabase-scraper

The workflow clones the scraper repo, runs `go run . --stealth`, then parses the generated JSON and syncs prices to Supabase.

## Matching Strategy

Because your table has no `market_hash_name` or wear column, the updater groups metadata and matches prices using:

```text
(weapon_name, skin_name, stat_trak, souvenir)
```

It also falls back to parsing `name` if `skin_name` is missing in an existing row.

## Price Field Mapping

The implementation writes the scraper's lowest matched market price into:

```text
steam_price
```

This is the safest non-destructive choice with your current schema. `skinport_price` and `cs_money_price` are left untouched.

Long-term, a neutral price column such as `lowest_price` would be cleaner. See [supabase_schema_suggestions.sql](/c:/Users/koray/OneDrive/Belgeler/Csvalueskin/Skin-Database/artifacts/csvalue/cs2-skin-price-updater/supabase_schema_suggestions.sql).

## GitHub Setup

Required repository secrets:

- `SUPABASE_URL`
- `SUPABASE_SERVICE_KEY`

Optional repository variables:

- `CRON_SCHEDULE`
- `ENABLE_METADATA_SYNC`
- `SUPABASE_TABLE`
- `PRICE_FIELD`

Recommended values:

```text
CRON_SCHEDULE=0 */12 * * *
ENABLE_METADATA_SYNC=true
SUPABASE_TABLE=skins
PRICE_FIELD=steam_price
```

## Important Cron Note

GitHub Actions cannot read repository variables directly inside `on.schedule.cron`.

So this project uses:

- a fixed workflow wake-up every 30 minutes
- a runtime gate that checks `CRON_SCHEDULE`

That means:

- `CRON_SCHEDULE=*/30 * * * *` works for testing
- `CRON_SCHEDULE=0 */12 * * *` is recommended for production

## Files

- [update_prices.py](/c:/Users/koray/OneDrive/Belgeler/Csvalueskin/Skin-Database/artifacts/csvalue/cs2-skin-price-updater/update_prices.py)
- [.github/workflows/update-cs2-prices.yml](/c:/Users/koray/OneDrive/Belgeler/Csvalueskin/Skin-Database/artifacts/csvalue/cs2-skin-price-updater/.github/workflows/update-cs2-prices.yml)
- [requirements.txt](/c:/Users/koray/OneDrive/Belgeler/Csvalueskin/Skin-Database/artifacts/csvalue/cs2-skin-price-updater/requirements.txt)
- [supabase_schema_suggestions.sql](/c:/Users/koray/OneDrive/Belgeler/Csvalueskin/Skin-Database/artifacts/csvalue/cs2-skin-price-updater/supabase_schema_suggestions.sql)

## Manual Run

From GitHub:

1. Open the Actions tab.
2. Open `Update CS2 Prices`.
3. Click `Run workflow`.

Local run:

```bash
pip install -r requirements.txt
python update_prices.py
```

Required environment variables:

```text
SUPABASE_URL=...
SUPABASE_SERVICE_KEY=...
```

Optional environment variables:

```text
ENABLE_METADATA_SYNC=true
SUPABASE_TABLE=skins
SUPABASE_SCHEMA=public
PRICE_FIELD=steam_price
SCRAPER_OUTPUT_DIR=./scraper_workspace
```

## New Skin Sync

When `ENABLE_METADATA_SYNC=true`, the updater may insert missing grouped skins and set:

- `ticker_active=true`
- `created_at`
- `updated_at`

Override fields and marketplace URL columns are not touched.

## Souvenir Notes

The upstream scraper clearly exposes normal and StatTrak prices. Souvenir pricing may be incomplete upstream, so souvenir rows are synced from metadata but only priced when a reliable match exists.
