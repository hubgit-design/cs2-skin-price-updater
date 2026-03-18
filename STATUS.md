# Project Status

Last updated: 2026-03-19

## Current State

- Repository: `hubgit-design/cs2-skin-price-updater`
- Latest pushed commit: `00aea1d`
- Current direction: scraper-based pipeline was deemed unreliable; code was switched toward a `PriceForge`-based updater.

## What We Confirmed

- The correct Supabase table for skin records is `case_skins`, not `skins`.
- The correct price column in that table is `min_price`.
- The old scraper-based workflow was unstable in GitHub Actions.
  - Sometimes it produced partial usable data.
  - Sometimes it failed with `No skins were scraped! Exiting...`
  - Root issue appeared to be upstream scraping instability / anti-bot / timing problems.

## Current Code State

- `update_prices.py`
  - No longer depends on scraper JSON files.
  - Tries to fetch prices from `PriceForge`.
  - Reads from Supabase table `case_skins` by default.
  - Writes matched prices back to `min_price` by default.

- `.github/workflows/update-cs2-prices.yml`
  - Simplified to a Python-only workflow.
  - Expects these secrets:
    - `SUPABASE_URL`
    - `SUPABASE_SERVICE_KEY`
    - `PRICEFORGE_API_KEY`
  - Expects or defaults to these variables:
    - `SUPABASE_TABLE=case_skins`
    - `PRICE_FIELD=min_price`

## Important Warning

- `PriceForge` was **not fully verified**.
- `priceforge.dev` main site was reachable during research.
- `docs.priceforge.dev` was not reliably accessible.
- API key email delivery was also not yet confirmed by the user.
- Because of that, the current `PriceForge` migration should be treated as **experimental**, not production-confirmed.

## Recommended Next Step

Choose one:

1. Verify `PriceForge`
   - Confirm API key email arrives
   - Add `PRICEFORGE_API_KEY` to GitHub Actions secrets
   - Run workflow and inspect logs
   - Confirm real `min_price` updates in Supabase

2. If `PriceForge` is not usable
   - Do not keep investing in the old scraper path
   - Research a more reliable low-cost/free API source
   - Replace the experimental `PriceForge` code path with the validated source

## Notes For Next Session

- If continuing from here, first decide whether `PriceForge` is trustworthy enough to test.
- If yes, the next action is to add the `PRICEFORGE_API_KEY` secret and run the workflow.
- If no, pivot immediately to a different API source instead of returning to scraper debugging.
