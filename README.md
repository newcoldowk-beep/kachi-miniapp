# Kachi Mini App

## Railway deployment
1. Create a **new Railway service** from this folder/repository (keep the existing bot service unchanged).
2. Set these variables on the Mini App service:
   - `BOT_TOKEN` = same Telegram bot token used by the bot
   - `DATABASE_URL` = same PostgreSQL connection string used by the bot
3. Start command:
   `uvicorn app:app --host 0.0.0.0 --port $PORT`
4. Generate a public domain for this service.
5. Configure the Telegram bot's Main Mini App / Menu Button URL to that HTTPS domain using BotFather.
6. Open the app from Telegram, not a normal browser. Telegram `initData` authentication is required.

## Current rules
- Daily rewards (Myanmar time): 100, 150, 200, 250, 300, 350, 500 Kachi.
- Claim once per Yangon calendar day. Miss a day => next claim starts Day 1. After Day 7, next day starts Day 1.
- Ranking points: Supreme 9, Cataphract 8, Crossverse 7, Monster 6, Divine 5, Legendary 4, Rare 3, Uncommon 2, Common 1. KNFT and other rarities are excluded.
- Duplicate cards count by `user_cards.amount`.
- Popular: sender pays 50, receiver gets 30, 20 is burned. Self-support is disabled.
- Popular counts are stored in PostgreSQL.

The service creates only `miniapp_*` tables. It does not edit the existing bot source file.
