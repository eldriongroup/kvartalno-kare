# Feature 006 local testing

The chip system is virtual-only. The provisional development limits are 20 minimum and
100 maximum buy-in for the demo 1/2 table; these are configuration, not product policy.

1. Put the server-only PostgreSQL URL in `apps/api/.env` as `DATABASE_URL`. Never put it
   in an Angular environment file.
2. From `apps/api`, activate `.venv`, load `.env` into the process environment, and run
   `alembic upgrade head`. Confirm `alembic current` reports `0003_wallet_fingerprints`.
3. Set `POKER_LOCAL_MULTIPLAYER_ENABLED=1`, then run `uvicorn app.main:app --reload`
   from `apps/api`.
4. From the repository root run `npm run nx -- serve web` and open
   `http://localhost:4200` in two independent browser contexts.
5. Log in as the administrator, open `/admin`, enter a player username, a positive chip
   amount and a nonblank audit reason, then select **Add chips**.
6. Log in as that player. Confirm the lobby wallet balance survives reload and re-login.
   Use the between-hand controls to buy in, top up, and cash out. A 200-chip wallet buying
   in for 20 must show wallet 180 and stack 20. Cashing out a 55 stack must yield wallet
   235. Credits made while a hand is active affect only the wallet.
7. Complete a hand in the two browser contexts. Confirm normal actions do not alter either
   wallet and cash-out is rejected until the hand is between hands.

For destructive integration coverage, run
`python tests/wallet/run_postgresql_isolated.py` from `apps/api`. The runner creates a
random `feature006_test_*` schema, migrates and tests only that schema, and drops it in a
`finally` block. Never point destructive tests directly at the application schema.

Recovery remains fail-closed in this feature: an invalid durable state blocks actor start.
Automated interrupted-hand void orchestration and reconnect/abandoned-seat handling remain
deferred to Features 007/008.
