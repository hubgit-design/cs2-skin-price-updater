-- Suggestions only. Do not run blindly.
-- This file intentionally does not alter your current production schema.

-- 1. Best improvement for exact market matching
-- alter table public.skins add column market_hash_name text;

-- 2. If you want condition-specific rows later
-- alter table public.skins add column wear_name text;
-- alter table public.skins add column wear_id text;

-- 3. If you want price lineage instead of overloading steam_price
-- alter table public.skins add column lowest_price double precision;
-- alter table public.skins add column lowest_price_source text;
-- alter table public.skins add column price_updated_at timestamp without time zone;

-- 4. Helpful uniqueness constraint for grouped rows
-- create unique index skins_grouped_unique_idx
--   on public.skins (weapon_name, skin_name, stat_trak, souvenir);

-- 5. Helpful operational index for ticker queries
-- create index skins_ticker_active_idx on public.skins (ticker_active);
