import os, json, hmac, hashlib
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import parse_qsl

import asyncpg
import httpx
import random
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
TZ = ZoneInfo("Asia/Yangon")

REWARD_BY_DAY = {1: 100, 2: 150, 3: 200, 4: 250, 5: 300, 6: 350, 7: 500}
RARITY_POINTS = {
    "supreme": 9,
    "cataphract": 8,
    "crossverse": 7,
    "monster": 6,
    "divine": 5,
    "legendary": 4,
    "rare": 3,
    "uncommon": 2,
    "common": 1,
}
app = FastAPI(title="Kachi Mini App")
pool = None
_avatar_cache = {}
ANIMALS = ['🦊', '🐼', '🐻', '🐨', '🐯', '🦁', '🐸', '🐵', '🐰', '🐱', '🐶', '🐺', '🦄', '🐧', '🦉', '🦋', '🐢', '🐬', '🦖', '🐙']

def validate_init_data(init_data: str) -> dict:
    if not init_data:
        raise HTTPException(401, "Telegram data မရရှိပါ။ Telegram ထဲကနေ ပြန်ဖွင့်ပါ။")
    values = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = values.pop("hash", None)
    if not received_hash:
        raise HTTPException(401, "Telegram authentication မမှန်ပါ။")
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(values.items()))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    calculated = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated, received_hash):
        raise HTTPException(401, "Telegram authentication စစ်ဆေးမှု မအောင်မြင်ပါ။")
    try:
        user = json.loads(values["user"])
        user_id = int(user["id"])
    except Exception:
        raise HTTPException(401, "Telegram user အချက်အလက် မမှန်ပါ။")
    return {"id": user_id, "first_name": user.get("first_name", ""), "username": user.get("username")}

async def auth_user(x_telegram_init_data: str = Header(default="")):
    return validate_init_data(x_telegram_init_data)

@app.on_event("startup")
async def startup():
    global pool
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=10, command_timeout=20)
    async with pool.acquire() as c:
        await c.execute("""
            CREATE TABLE IF NOT EXISTS miniapp_daily_claims (
                user_id BIGINT PRIMARY KEY,
                last_claim_date DATE NOT NULL,
                streak_day SMALLINT NOT NULL CHECK (streak_day BETWEEN 1 AND 7)
            );
            CREATE TABLE IF NOT EXISTS miniapp_profiles (
                user_id BIGINT PRIMARY KEY,
                animal TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS miniapp_popular_totals (
                user_id BIGINT PRIMARY KEY,
                total BIGINT NOT NULL DEFAULT 0 CHECK (total >= 0)
            );
            CREATE TABLE IF NOT EXISTS miniapp_popular_transactions (
                id BIGSERIAL PRIMARY KEY,
                sender_id BIGINT NOT NULL,
                receiver_id BIGINT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CHECK (sender_id <> receiver_id)
            );
            CREATE INDEX IF NOT EXISTS idx_miniapp_popular_receiver
                ON miniapp_popular_transactions(receiver_id);
        """)

@app.on_event("shutdown")
async def shutdown():
    if pool:
        await pool.close()

@app.get("/")
async def home():
    return FileResponse("static/index.html")

app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/api/me")
async def me(user=__import__("fastapi").Depends(auth_user)):
    async with pool.acquire() as c:
        row = await c.fetchrow("SELECT name, username, coins FROM users WHERE user_id=$1", user["id"])
        if not row:
            raise HTTPException(404, "Bot မှာ /start လုပ်ထားတဲ့ account မဟုတ်သေးပါ။")
        claim = await c.fetchrow(
            "SELECT last_claim_date, streak_day FROM miniapp_daily_claims WHERE user_id=$1", user["id"]
        )
        profile = await c.fetchrow(
            "INSERT INTO miniapp_profiles(user_id, animal) VALUES($1,$2) "
            "ON CONFLICT(user_id) DO UPDATE SET animal=miniapp_profiles.animal "
            "RETURNING animal", user["id"], random.choice(ANIMALS)
        )
        stats = await c.fetchrow("""
            SELECT
                COALESCE(SUM(uc.amount * CASE
                    WHEN lower(trim(c.rarity))='supreme' THEN 9
                    WHEN lower(trim(c.rarity))='cataphract' THEN 8
                    WHEN lower(trim(c.rarity))='crossverse' THEN 7
                    WHEN lower(trim(c.rarity))='monster' THEN 6
                    WHEN lower(trim(c.rarity))='divine' THEN 5
                    WHEN lower(trim(c.rarity))='legendary' THEN 4
                    WHEN lower(trim(c.rarity))='rare' THEN 3
                    WHEN lower(trim(c.rarity))='uncommon' THEN 2
                    WHEN lower(trim(c.rarity))='common' THEN 1
                    ELSE 0 END),0)::BIGINT AS score,
                COALESCE(SUM(CASE WHEN lower(trim(c.rarity)) IN
                    ('supreme','cataphract','crossverse','monster','divine','legendary','rare','uncommon','common')
                    THEN uc.amount ELSE 0 END),0)::BIGINT AS cards
            FROM user_cards uc JOIN cards c ON c.card_id=uc.card_id
            WHERE uc.user_id=$1
        """, user["id"])
        rarity_rows = await c.fetch("""
            SELECT lower(trim(c.rarity)) AS rarity, COALESCE(SUM(uc.amount),0)::BIGINT AS amount
            FROM user_cards uc JOIN cards c ON c.card_id=uc.card_id
            WHERE uc.user_id=$1
            GROUP BY lower(trim(c.rarity))
        """, user["id"])
        popular_total = await c.fetchval(
            "SELECT total FROM miniapp_popular_totals WHERE user_id=$1", user["id"]
        )
    today = datetime.now(TZ).date()
    last = claim["last_claim_date"] if claim else None
    streak = claim["streak_day"] if claim else 0
    claimed_today = last == today
    if not claimed_today and last != today - timedelta(days=1):
        streak = 0
    display_name = row["name"] or row["username"] or user["first_name"] or str(user["id"])
    amounts = {r["rarity"]: int(r["amount"]) for r in rarity_rows}
    rarity_details = [
        {"rarity": name.title(), "points_each": points, "cards": amounts.get(name, 0),
         "points": amounts.get(name, 0) * points}
        for name, points in RARITY_POINTS.items()
    ]
    return {
        "user_id": user["id"], "name": display_name, "coins": int(row["coins"] or 0),
        "animal": profile["animal"], "score": int(stats["score"] or 0),
        "cards": int(stats["cards"] or 0), "popular": int(popular_total or 0),
        "rarities": rarity_details,
        "today": today.isoformat(), "claimed_today": claimed_today,
        "streak_day": int(streak), "rewards": REWARD_BY_DAY
    }

@app.post("/api/claim")
async def claim(user=__import__("fastapi").Depends(auth_user)):
    today = datetime.now(TZ).date()
    async with pool.acquire() as c:
        async with c.transaction():
            account = await c.fetchrow("SELECT coins FROM users WHERE user_id=$1 FOR UPDATE", user["id"])
            if not account:
                raise HTTPException(404, "Bot account မတွေ့ပါ။")
            previous = await c.fetchrow(
                "SELECT last_claim_date, streak_day FROM miniapp_daily_claims WHERE user_id=$1 FOR UPDATE",
                user["id"]
            )
            if previous and previous["last_claim_date"] == today:
                raise HTTPException(409, "ဒီနေ့ Reward ယူပြီးပါပြီ။")
            if previous and previous["last_claim_date"] == today - timedelta(days=1):
                day = (int(previous["streak_day"]) % 7) + 1
            else:
                day = 1
            reward = REWARD_BY_DAY[day]
            await c.execute("UPDATE users SET coins=COALESCE(coins,0)+$1 WHERE user_id=$2", reward, user["id"])
            await c.execute("""
                INSERT INTO miniapp_daily_claims(user_id,last_claim_date,streak_day)
                VALUES($1,$2,$3)
                ON CONFLICT(user_id) DO UPDATE SET
                    last_claim_date=EXCLUDED.last_claim_date,
                    streak_day=EXCLUDED.streak_day
            """, user["id"], today, day)
            balance = int(await c.fetchval("SELECT coins FROM users WHERE user_id=$1", user["id"]))
    return {"ok": True, "reward": reward, "streak_day": day, "coins": balance}

@app.get("/api/top")
async def top(user=__import__("fastapi").Depends(auth_user)):
    async with pool.acquire() as c:
        rows = await c.fetch("""
            SELECT u.user_id, COALESCE(NULLIF(u.name,''), NULLIF(u.username,''), u.user_id::text) AS name,
                   COALESCE(mp.animal, '🐾') AS animal,
                   COALESCE(SUM(uc.amount * CASE
                       WHEN lower(trim(c.rarity))='supreme' THEN 9
                       WHEN lower(trim(c.rarity))='cataphract' THEN 8
                       WHEN lower(trim(c.rarity))='crossverse' THEN 7
                       WHEN lower(trim(c.rarity))='monster' THEN 6
                       WHEN lower(trim(c.rarity))='divine' THEN 5
                       WHEN lower(trim(c.rarity))='legendary' THEN 4
                       WHEN lower(trim(c.rarity))='rare' THEN 3
                       WHEN lower(trim(c.rarity))='uncommon' THEN 2
                       WHEN lower(trim(c.rarity))='common' THEN 1
                       ELSE 0 END),0)::BIGINT AS score,
                   COALESCE(SUM(CASE WHEN lower(trim(c.rarity)) IN
                       ('supreme','cataphract','crossverse','monster','divine','legendary','rare','uncommon','common')
                       THEN uc.amount ELSE 0 END),0)::BIGINT AS counted_cards,
                   COALESCE(p.total,0)::BIGINT AS popular
            FROM users u
            JOIN user_cards uc ON uc.user_id=u.user_id
            JOIN cards c ON c.card_id=uc.card_id
            LEFT JOIN miniapp_popular_totals p ON p.user_id=u.user_id
            LEFT JOIN miniapp_profiles mp ON mp.user_id=u.user_id
            GROUP BY u.user_id,u.name,u.username,p.total,mp.animal
            HAVING COALESCE(SUM(uc.amount * CASE
                       WHEN lower(trim(c.rarity))='supreme' THEN 9
                       WHEN lower(trim(c.rarity))='cataphract' THEN 8
                       WHEN lower(trim(c.rarity))='crossverse' THEN 7
                       WHEN lower(trim(c.rarity))='monster' THEN 6
                       WHEN lower(trim(c.rarity))='divine' THEN 5
                       WHEN lower(trim(c.rarity))='legendary' THEN 4
                       WHEN lower(trim(c.rarity))='rare' THEN 3
                       WHEN lower(trim(c.rarity))='uncommon' THEN 2
                       WHEN lower(trim(c.rarity))='common' THEN 1
                       ELSE 0 END),0) > 0
            ORDER BY score DESC, counted_cards DESC, u.user_id ASC
            LIMIT 15
        """)
        results = []
        for r in rows:
            profile = await c.fetchrow(
                "INSERT INTO miniapp_profiles(user_id, animal) VALUES($1,$2) "
                "ON CONFLICT(user_id) DO UPDATE SET animal=miniapp_profiles.animal "
                "RETURNING animal", int(r["user_id"]), random.choice(ANIMALS)
            )
            results.append({
                "user_id": int(r["user_id"]), "name": r["name"], "animal": profile["animal"],
                "score": int(r["score"]), "cards": int(r["counted_cards"]),
                "popular": int(r["popular"])
            })
        return {"top": results}


@app.get("/api/avatar/{target_user_id}")
async def avatar(target_user_id: int, user=__import__("fastapi").Depends(auth_user)):
    """Return the current Telegram profile photo for the current user or a Top 15 user without exposing BOT_TOKEN."""
    cached = _avatar_cache.get(target_user_id)
    now = datetime.now().timestamp()
    if cached and cached["expires"] > now:
        return Response(content=cached["content"], media_type=cached["media_type"],
                        headers={"Cache-Control": "public, max-age=300"})

    # Allow the current user or users currently present in the Top 15 ranking.
    async with pool.acquire() as c:
        allowed = await c.fetchval("""
            SELECT EXISTS (
                SELECT 1
                FROM (
                    SELECT u.user_id,
                           COALESCE(SUM(CASE WHEN lower(trim(cards.rarity)) IN
                               ('supreme','cataphract','crossverse','monster','divine','legendary','rare','uncommon','common')
                               THEN uc.amount ELSE 0 END),0) AS counted_cards,
                           COALESCE(SUM(uc.amount * CASE
                               WHEN lower(trim(cards.rarity))='supreme' THEN 9
                               WHEN lower(trim(cards.rarity))='cataphract' THEN 8
                               WHEN lower(trim(cards.rarity))='crossverse' THEN 7
                               WHEN lower(trim(cards.rarity))='monster' THEN 6
                               WHEN lower(trim(cards.rarity))='divine' THEN 5
                               WHEN lower(trim(cards.rarity))='legendary' THEN 4
                               WHEN lower(trim(cards.rarity))='rare' THEN 3
                               WHEN lower(trim(cards.rarity))='uncommon' THEN 2
                               WHEN lower(trim(cards.rarity))='common' THEN 1
                               ELSE 0 END),0) AS score
                    FROM users u
                    JOIN user_cards uc ON uc.user_id=u.user_id
                    JOIN cards ON cards.card_id=uc.card_id
                    GROUP BY u.user_id
                    HAVING COALESCE(SUM(uc.amount * CASE
                               WHEN lower(trim(cards.rarity))='supreme' THEN 9
                               WHEN lower(trim(cards.rarity))='cataphract' THEN 8
                               WHEN lower(trim(cards.rarity))='crossverse' THEN 7
                               WHEN lower(trim(cards.rarity))='monster' THEN 6
                               WHEN lower(trim(cards.rarity))='divine' THEN 5
                               WHEN lower(trim(cards.rarity))='legendary' THEN 4
                               WHEN lower(trim(cards.rarity))='rare' THEN 3
                               WHEN lower(trim(cards.rarity))='uncommon' THEN 2
                               WHEN lower(trim(cards.rarity))='common' THEN 1
                               ELSE 0 END),0) > 0
                    ORDER BY score DESC, u.user_id ASC
                    LIMIT 15
                ) top_users
                WHERE top_users.user_id=$1
            )
        """, target_user_id)
    if target_user_id != user["id"] and not allowed:
        raise HTTPException(404, "ဒီ User က Top 15 ထဲမှာ မရှိတော့ပါ။")

    api_base = f"https://api.telegram.org/bot{BOT_TOKEN}"
    file_base = f"https://api.telegram.org/file/bot{BOT_TOKEN}"
    async with httpx.AsyncClient(timeout=15) as client:
        photos_response = await client.get(
            f"{api_base}/getUserProfilePhotos",
            params={"user_id": target_user_id, "limit": 1}
        )
        if photos_response.status_code != 200:
            raise HTTPException(502, "Telegram Profile Photo မရယူနိုင်ပါ။")
        photos_data = photos_response.json()
        if not photos_data.get("ok") or not photos_data.get("result", {}).get("photos"):
            raise HTTPException(404, "ဒီ User မှာ Profile Photo မရှိပါ။")
        # Last item is generally the largest available size.
        photo = photos_data["result"]["photos"][0][-1]
        file_response = await client.get(
            f"{api_base}/getFile", params={"file_id": photo["file_id"]}
        )
        file_data = file_response.json()
        if not file_data.get("ok"):
            raise HTTPException(502, "Telegram Profile Photo File မရယူနိုင်ပါ။")
        file_path = file_data["result"]["file_path"]
        image_response = await client.get(f"{file_base}/{file_path}")
        if image_response.status_code != 200:
            raise HTTPException(502, "Profile Photo ကို Download မလုပ်နိုင်ပါ။")
        content_type = image_response.headers.get("content-type", "image/jpeg")
        content = image_response.content

    _avatar_cache[target_user_id] = {
        "content": content, "media_type": content_type, "expires": now + 300
    }
    return Response(content=content, media_type=content_type,
                    headers={"Cache-Control": "public, max-age=300"})


@app.post("/api/popular/{receiver_id}")
async def give_popular(receiver_id: int, user=__import__("fastapi").Depends(auth_user)):
    sender_id = user["id"]
    if sender_id == receiver_id:
        raise HTTPException(400, "ကိုယ့်ကိုယ်ကို Popular ပေးလို့မရပါ။")
    async with pool.acquire() as c:
        async with c.transaction():
            # Lock both account rows in stable order to prevent concurrent overspending/deadlocks.
            ids = sorted([sender_id, receiver_id])
            accounts = await c.fetch(
                "SELECT user_id, coins FROM users WHERE user_id=ANY($1::bigint[]) ORDER BY user_id FOR UPDATE",
                ids
            )
            by_id = {int(a["user_id"]): int(a["coins"] or 0) for a in accounts}
            if sender_id not in by_id or receiver_id not in by_id:
                raise HTTPException(404, "User account မတွေ့ပါ။")
            if by_id[sender_id] < 50:
                raise HTTPException(400, "Popular ပေးဖို့ 50 Kachi လိုအပ်ပါတယ်။")
            await c.execute("UPDATE users SET coins=coins-50 WHERE user_id=$1", sender_id)
            await c.execute("UPDATE users SET coins=coins+30 WHERE user_id=$1", receiver_id)
            await c.execute("""
                INSERT INTO miniapp_popular_totals(user_id,total) VALUES($1,1)
                ON CONFLICT(user_id) DO UPDATE SET total=miniapp_popular_totals.total+1
            """, receiver_id)
            await c.execute(
                "INSERT INTO miniapp_popular_transactions(sender_id,receiver_id) VALUES($1,$2)",
                sender_id, receiver_id
            )
            new_balance = by_id[sender_id] - 50
            new_popular = int(await c.fetchval(
                "SELECT total FROM miniapp_popular_totals WHERE user_id=$1", receiver_id
            ))
    return {"ok": True, "coins": new_balance, "popular": new_popular}
