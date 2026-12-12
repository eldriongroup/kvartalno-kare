# Feature 007 local MVP test

1. In `apps/api/.env`, keep the existing `DATABASE_URL` and set
   `POKER_LOCAL_MULTIPLAYER_ENABLED=1`, `APP_ENV=development`, and the local Angular origin in
   `AUTH_ALLOWED_ORIGINS` and `POKER_LOCAL_ALLOWED_ORIGINS`.
2. From `apps/api`, run `.venv\Scripts\alembic.exe upgrade head`, then
   `.venv\Scripts\uvicorn.exe app.main:app --reload --env-file .env`.
3. From the repository root, run `node_modules\.bin\nx.cmd serve web` and open the printed local
   URL in two independent browser contexts.
4. Log in as the bootstrapped administrator, open `/admin/invitations`, open the table with fixed
   blinds/buy-in limits, create two invitations, and credit both player wallets.
5. Redeem and log in once per browser context. In each lobby choose a different available seat and
   buy in. Confirm neither lobby exposes the other wallet or any cards.
6. As administrator start the first hand. Play it through the two browser contexts. Confirm the
   result remains visible and the next hand begins after the server-owned delay when two players
   remain ready.
7. Between hands, exercise top-up, sit out/return, cash-out/leave, and administrator removal. Close
   the table and verify all remaining stacks return to their owners' wallets.

The MVP intentionally has no action deadline. Closing during a hand can therefore wait for Feature
008 if a player disconnects. The lobby polls every five seconds; it does not add another realtime
transport.
