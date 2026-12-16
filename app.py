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
    "mystical": 4,
    "rare": 3,
    "uncommon": 2,
    "common": 1,
}

# Main Bot stores internal rarity keys, not the public display names.
# KNFT is excluded. Shinsei is the Main Bot internal key for public Mystical.
RARITY_DB_TO_PUBLIC = {
    "beyond": "supreme", "supreme": "supreme",
    "kryora": "cataphract", "cataphract": "cataphract",
    "raiden": "crossverse", "crossverse": "crossverse",
    "monster": "monster",
    "yugen": "divine", "divine": "divine",
    "kiwami": "legendary", "legendary": "legendary",
    "shinsei": "mystical", "mystical": "mystical",
    "kami": "rare", "rare": "rare",
    "hoshi": "uncommon", "uncommon": "uncommon",
    "ten": "common", "common": "common",
}
RARITY_CASE_SQL = "CASE lower(trim(c.rarity)) " + " ".join(
    f"WHEN '{db}' THEN '{public}'" for db, public in RARITY_DB_TO_PUBLIC.items()
) + " ELSE NULL END"
POINTS_CASE_SQL = "CASE lower(trim(c.rarity)) " + " ".join(
    f"WHEN '{db}' THEN {points}"
    for db, public in RARITY_DB_TO_PUBLIC.items()
    for points in [RARITY_POINTS[public]]
) + " ELSE 0 END"
app = FastAPI(title="Kachi Mini App")
pool = None
_avatar_cache = {}
ANIMALS = ['🦊', '🐼', '🐻', '🐨', '🐯', '🦁', '🐸', '🐵', '🐰', '🐱', '🐶', '🐺', '🦄', '🐧', '🦉', '🦋', '🐢', '🐬', '🦖', '🐙']
AVATAR_CATALOG = [
    {"key": "kitsune", "name": "Frost Kitsune", "price": 3000, "tier": "RARE"},
    {"key": "wolf", "name": "Night Wolf", "price": 5000, "tier": "ELITE"},
    {"key": "tiger", "name": "Jade Tiger", "price": 8000, "tier": "EPIC"},
    {"key": "dragon", "name": "Inferno Dragon", "price": 10000, "tier": "LEGEND"},
    {"key": "phoenix", "name": "Astral Phoenix", "price": 25000, "tier": "MYTHIC"},
    {"key": "celestial", "name": "Celestial Sovereign", "price": 50000, "tier": "DIVINE"},
]
AVATAR_BY_KEY = {item["key"]: item for item in AVATAR_CATALOG}

FRAME_CATALOG = [
    {"key":"royal_crown","name":"Royal Crown","price":2000,"tier":"RARE","image":"/static/frames/royal_crown.png"},
    {"key":"dragon_aura","name":"Dragon Aura","price":3500,"tier":"RARE","image":"/static/frames/dragon_aura.png"},
    {"key":"ice_crown","name":"Ice Crown","price":5000,"tier":"ELITE","image":"/static/frames/ice_crown.png"},
    {"key":"fire_demon","name":"Fire Demon","price":7000,"tier":"ELITE","image":"/static/frames/fire_demon.png"},
    {"key":"celestial_ring","name":"Celestial Ring","price":9000,"tier":"EPIC","image":"/static/frames/celestial_ring.png"},
    {"key":"butterfly_dream","name":"Butterfly Dream","price":12000,"tier":"EPIC","image":"/static/frames/butterfly_dream.png"},
    {"key":"rose_shadow","name":"Rose Shadow","price":15000,"tier":"EPIC","image":"/static/frames/rose_shadow.png"},
    {"key":"angel_wings","name":"Angel Wings","price":18000,"tier":"LEGEND","image":"/static/frames/angel_wings.png"},
    {"key":"thunder_strike","name":"Thunder Strike","price":22000,"tier":"LEGEND","image":"/static/frames/thunder_strike.png"},
    {"key":"nature_spirit","name":"Nature Spirit","price":28000,"tier":"LEGEND","image":"/static/frames/nature_spirit.png"},
    {"key":"void_energy","name":"Void Energy","price":35000,"tier":"MYTHIC","image":"/static/frames/void_energy.png"},
    {"key":"cyber_king","name":"Cyber King","price":45000,"tier":"MYTHIC","image":"/static/frames/cyber_king.png"},
    {"key":"phoenix_flame","name":"Phoenix Flame","price":60000,"tier":"DIVINE","image":"/static/frames/phoenix_flame.png"},
    {"key":"crystal_prism","name":"Crystal Prism","price":80000,"tier":"DIVINE","image":"/static/frames/crystal_prism.png"},
    {"key":"galaxy_star","name":"Galaxy Star","price":100000,"tier":"SUPREME","image":"/static/frames/galaxy_star.png"},
]
FRAME_BY_KEY = {item["key"]: item for item in FRAME_CATALOG}
CREATOR_USER_ID = 7940553702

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
            CREATE TABLE IF NOT EXISTS miniapp_avatar_purchases (
                user_id BIGINT NOT NULL,
                avatar_key TEXT NOT NULL,
                purchased_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY(user_id, avatar_key)
            );
            CREATE TABLE IF NOT EXISTS miniapp_avatar_equipped (
                user_id BIGINT PRIMARY KEY,
                avatar_key TEXT NOT NULL,
                equipped_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS miniapp_frame_purchases (
                user_id BIGINT NOT NULL,
                frame_key TEXT NOT NULL,
                purchased_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY(user_id, frame_key)
            );
            CREATE TABLE IF NOT EXISTS miniapp_frame_equipped (
                user_id BIGINT PRIMARY KEY,
                frame_key TEXT NOT NULL,
                equipped_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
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
        stats = await c.fetchrow(f"""
            SELECT
                COALESCE(SUM(uc.amount * ({POINTS_CASE_SQL})),0)::BIGINT AS score,
                COALESCE(SUM(CASE WHEN ({RARITY_CASE_SQL}) IS NOT NULL
                    THEN uc.amount ELSE 0 END),0)::BIGINT AS cards
            FROM user_cards uc JOIN cards c ON c.card_id=uc.card_id
            WHERE uc.user_id=$1 AND uc.amount > 0
        """, user["id"])
        rarity_rows = await c.fetch(f"""
            SELECT ({RARITY_CASE_SQL}) AS rarity, COALESCE(SUM(uc.amount),0)::BIGINT AS amount
            FROM user_cards uc JOIN cards c ON c.card_id=uc.card_id
            WHERE uc.user_id=$1 AND uc.amount > 0
              AND ({RARITY_CASE_SQL}) IS NOT NULL
            GROUP BY ({RARITY_CASE_SQL})
        """, user["id"])
        popular_total = await c.fetchval(
            "SELECT total FROM miniapp_popular_totals WHERE user_id=$1", user["id"]
        )
        equipped_avatar = await c.fetchval(
            "SELECT avatar_key FROM miniapp_avatar_equipped WHERE user_id=$1", user["id"]
        )
        equipped_frame = await c.fetchval(
            "SELECT frame_key FROM miniapp_frame_equipped WHERE user_id=$1", user["id"]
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
        "user_id": user["id"], "name": display_name,
        "username": row["username"] or user.get("username"),
        "coins": int(row["coins"] or 0),
        "animal": profile["animal"], "avatar_key": equipped_avatar,
        "frame_key": equipped_frame, "is_creator": user["id"] == CREATOR_USER_ID,
        "score": int(stats["score"] or 0),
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
        rows = await c.fetch(f"""
            SELECT u.user_id,
                   COALESCE(NULLIF(u.name,''), NULLIF(u.username,''), u.user_id::text) AS name,
                   NULLIF(u.username,'') AS username,
                   COALESCE(mp.animal, '🐾') AS animal,
                   COALESCE(SUM(uc.amount * ({POINTS_CASE_SQL})),0)::BIGINT AS score,
                   COALESCE(SUM(CASE WHEN ({RARITY_CASE_SQL}) IS NOT NULL
                       THEN uc.amount ELSE 0 END),0)::BIGINT AS counted_cards,
                   COALESCE(p.total,0)::BIGINT AS popular,
                   ae.avatar_key AS avatar_key,
                   fe.frame_key AS frame_key
            FROM users u
            LEFT JOIN user_cards uc ON uc.user_id=u.user_id AND uc.amount > 0
            LEFT JOIN cards c ON c.card_id=uc.card_id
            LEFT JOIN miniapp_popular_totals p ON p.user_id=u.user_id
            LEFT JOIN miniapp_profiles mp ON mp.user_id=u.user_id
            LEFT JOIN miniapp_avatar_equipped ae ON ae.user_id=u.user_id
            LEFT JOIN miniapp_frame_equipped fe ON fe.user_id=u.user_id
            GROUP BY u.user_id,u.name,u.username,p.total,mp.animal,ae.avatar_key,fe.frame_key
            HAVING u.user_id=$1 OR COALESCE(SUM(uc.amount * ({POINTS_CASE_SQL})),0) > 0
            ORDER BY (u.user_id=$1) DESC, score DESC, counted_cards DESC, u.user_id ASC
            LIMIT 15
        """, CREATOR_USER_ID)
        results = []
        for r in rows:
            profile = await c.fetchrow(
                "INSERT INTO miniapp_profiles(user_id, animal) VALUES($1,$2) "
                "ON CONFLICT(user_id) DO UPDATE SET animal=miniapp_profiles.animal "
                "RETURNING animal", int(r["user_id"]), random.choice(ANIMALS)
            )
            results.append({
                "user_id": int(r["user_id"]), "name": r["name"],
                "username": r["username"], "animal": profile["animal"],
                "avatar_key": r["avatar_key"], "frame_key": r["frame_key"],
                "is_creator": int(r["user_id"]) == CREATOR_USER_ID,
                "score": int(r["score"]), "cards": int(r["counted_cards"]),
                "popular": int(r["popular"])
            })
    return {"top": results}



@app.get("/api/avatar/{target_user_id}")
async def get_avatar(target_user_id: int, user=__import__("fastapi").Depends(auth_user)):
    """Return Telegram profile photo for the signed-in user or a current Top-15 collector."""
    now = datetime.now(TZ).timestamp()
    cached = _avatar_cache.get(target_user_id)
    if cached and now - cached[0] < 300:
        return Response(content=cached[1], media_type=cached[2], headers={"Cache-Control": "private, max-age=300"})

    async with pool.acquire() as c:
        allowed = target_user_id == user["id"] or target_user_id == CREATOR_USER_ID
        if not allowed:
            allowed = bool(await c.fetchval(f"""
                SELECT EXISTS(
                    SELECT 1 FROM (
                        SELECT u.user_id,
                               COALESCE(SUM(uc.amount * ({POINTS_CASE_SQL})),0) AS score,
                               COALESCE(SUM(CASE WHEN ({RARITY_CASE_SQL}) IS NOT NULL
                                   THEN uc.amount ELSE 0 END),0) AS counted_cards
                        FROM users u
                        JOIN user_cards uc ON uc.user_id=u.user_id AND uc.amount>0
                        JOIN cards c ON c.card_id=uc.card_id
                        GROUP BY u.user_id
                        HAVING COALESCE(SUM(uc.amount * ({POINTS_CASE_SQL})),0)>0
                        ORDER BY score DESC,counted_cards DESC,u.user_id ASC
                        LIMIT 15
                    ) ranked WHERE ranked.user_id=$1
                )
            """, target_user_id))
    if not allowed:
        raise HTTPException(404, "Profile photo မတွေ့ပါ။")

    api_base = f"https://api.telegram.org/bot{BOT_TOKEN}"
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            photo_file_id = None
            photos_resp = await client.get(
                f"{api_base}/getUserProfilePhotos",
                params={"user_id": target_user_id, "limit": 1}
            )
            photos_data = photos_resp.json()
            if photos_data.get("ok") and photos_data.get("result", {}).get("total_count"):
                sizes = photos_data["result"]["photos"][0]
                photo = max(sizes, key=lambda item: item.get("width", 0) * item.get("height", 0))
                photo_file_id = photo.get("file_id")

            # Fallback: ask Telegram for the private chat's current profile photo.
            if not photo_file_id:
                chat_resp = await client.get(
                    f"{api_base}/getChat", params={"chat_id": target_user_id}
                )
                chat_data = chat_resp.json()
                if chat_data.get("ok"):
                    chat_photo = chat_data.get("result", {}).get("photo") or {}
                    photo_file_id = chat_photo.get("big_file_id") or chat_photo.get("small_file_id")

            if not photo_file_id:
                raise HTTPException(404, "Profile photo မရရှိပါ။")
            file_resp = await client.get(
                f"{api_base}/getFile", params={"file_id": photo_file_id}
            )
            file_data = file_resp.json()
            if not file_data.get("ok"):
                raise HTTPException(404, "Profile photo မရရှိပါ။")
            file_path = file_data["result"]["file_path"]
            image_resp = await client.get(
                f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}"
            )
            image_resp.raise_for_status()
            content_type = image_resp.headers.get("content-type", "image/jpeg").split(";")[0]
            if not content_type.startswith("image/"):
                content_type = "image/jpeg"
            body = image_resp.content
            _avatar_cache[target_user_id] = (now, body, content_type)
            return Response(content=body, media_type=content_type,
                            headers={"Cache-Control": "private, max-age=300"})
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(404, "Telegram Profile Photo မရရှိပါ။")


@app.get("/api/avatars")
async def list_avatars(user=__import__("fastapi").Depends(auth_user)):
    async with pool.acquire() as c:
        account = await c.fetchrow("SELECT coins FROM users WHERE user_id=$1", user["id"])
        if not account:
            raise HTTPException(404, "Bot account မတွေ့ပါ။")
        owned_rows = await c.fetch(
            "SELECT avatar_key FROM miniapp_avatar_purchases WHERE user_id=$1", user["id"]
        )
        equipped = await c.fetchval(
            "SELECT avatar_key FROM miniapp_avatar_equipped WHERE user_id=$1", user["id"]
        )
    owned = {r["avatar_key"] for r in owned_rows}
    return {
        "coins": int(account["coins"] or 0), "equipped": equipped,
        "avatars": [
            {**item, "owned": item["key"] in owned, "equipped": item["key"] == equipped,
             "image": f"/static/avatars/{item['key']}.webp"}
            for item in AVATAR_CATALOG
        ]
    }


@app.post("/api/avatar/buy/{avatar_key}")
async def buy_avatar(avatar_key: str, user=__import__("fastapi").Depends(auth_user)):
    item = AVATAR_BY_KEY.get(avatar_key)
    if not item:
        raise HTTPException(404, "Avatar မတွေ့ပါ။")
    async with pool.acquire() as c:
        async with c.transaction():
            account = await c.fetchrow(
                "SELECT coins FROM users WHERE user_id=$1 FOR UPDATE", user["id"]
            )
            if not account:
                raise HTTPException(404, "Bot account မတွေ့ပါ။")
            already = await c.fetchval(
                "SELECT EXISTS(SELECT 1 FROM miniapp_avatar_purchases WHERE user_id=$1 AND avatar_key=$2)",
                user["id"], avatar_key
            )
            if already:
                raise HTTPException(409, "ဒီ Avatar ကို ဝယ်ထားပြီးပါပြီ။")
            balance = int(account["coins"] or 0)
            if balance < item["price"]:
                raise HTTPException(400, f"{item['price']:,} Kachi လိုအပ်ပါတယ်။")
            await c.execute(
                "UPDATE users SET coins=COALESCE(coins,0)-$1 WHERE user_id=$2",
                item["price"], user["id"]
            )
            await c.execute(
                "INSERT INTO miniapp_avatar_purchases(user_id,avatar_key) VALUES($1,$2)",
                user["id"], avatar_key
            )
    return {"ok": True, "message": "Avatar ဝယ်ယူပြီးပါပြီ။", "coins": balance-item["price"]}


@app.post("/api/avatar/equip/{avatar_key}")
async def equip_avatar(avatar_key: str, user=__import__("fastapi").Depends(auth_user)):
    if avatar_key not in AVATAR_BY_KEY:
        raise HTTPException(404, "Avatar မတွေ့ပါ။")
    async with pool.acquire() as c:
        owned = await c.fetchval(
            "SELECT EXISTS(SELECT 1 FROM miniapp_avatar_purchases WHERE user_id=$1 AND avatar_key=$2)",
            user["id"], avatar_key
        )
        if not owned:
            raise HTTPException(403, "ဒီ Avatar ကို အရင်ဝယ်ယူပါ။")
        await c.execute("""
            INSERT INTO miniapp_avatar_equipped(user_id,avatar_key) VALUES($1,$2)
            ON CONFLICT(user_id) DO UPDATE SET avatar_key=EXCLUDED.avatar_key,
                equipped_at=NOW()
        """, user["id"], avatar_key)
    return {"ok": True, "avatar_key": avatar_key}


@app.post("/api/avatar/unequip")
async def unequip_avatar(user=__import__("fastapi").Depends(auth_user)):
    async with pool.acquire() as c:
        await c.execute("DELETE FROM miniapp_avatar_equipped WHERE user_id=$1", user["id"])
    return {"ok": True, "avatar_key": None}


@app.get("/api/frames")
async def list_frames(user=__import__("fastapi").Depends(auth_user)):
    async with pool.acquire() as c:
        account = await c.fetchrow("SELECT coins FROM users WHERE user_id=$1", user["id"])
        if not account:
            raise HTTPException(404, "Bot account မတွေ့ပါ။")
        owned_rows = await c.fetch("SELECT frame_key FROM miniapp_frame_purchases WHERE user_id=$1", user["id"])
        equipped = await c.fetchval("SELECT frame_key FROM miniapp_frame_equipped WHERE user_id=$1", user["id"])
    owned = {r["frame_key"] for r in owned_rows}
    frames = [{**item, "owned": item["key"] in owned,
               "equipped": item["key"] == equipped} for item in FRAME_CATALOG]
    if user["id"] == CREATOR_USER_ID:
        frames.append({"key":"creator_exclusive", "name":"Creator Exclusive", "price":0,
                       "tier":"CREATOR", "image":"/static/frames/creator_exclusive.png",
                       "owned":True, "equipped":equipped == "creator_exclusive"})
    return {"coins": int(account["coins"] or 0), "equipped": equipped, "frames": frames}


@app.post("/api/frame/buy/{frame_key}")
async def buy_frame(frame_key: str, user=__import__("fastapi").Depends(auth_user)):
    item = FRAME_BY_KEY.get(frame_key)
    if not item:
        raise HTTPException(404, "Frame မတွေ့ပါ။")
    async with pool.acquire() as c:
        async with c.transaction():
            account = await c.fetchrow("SELECT coins FROM users WHERE user_id=$1 FOR UPDATE", user["id"])
            if not account:
                raise HTTPException(404, "Bot account မတွေ့ပါ။")
            already = await c.fetchval(
                "SELECT EXISTS(SELECT 1 FROM miniapp_frame_purchases WHERE user_id=$1 AND frame_key=$2)",
                user["id"], frame_key)
            if already:
                raise HTTPException(409, "ဒီ Frame ကို ဝယ်ထားပြီးပါပြီ။")
            balance = int(account["coins"] or 0)
            if balance < item["price"]:
                raise HTTPException(400, f"{item['price']:,} Kachi လိုအပ်ပါတယ်။")
            await c.execute("UPDATE users SET coins=COALESCE(coins,0)-$1 WHERE user_id=$2",
                            item["price"], user["id"])
            await c.execute("INSERT INTO miniapp_frame_purchases(user_id,frame_key) VALUES($1,$2)",
                            user["id"], frame_key)
    return {"ok": True, "coins": balance-item["price"]}


@app.post("/api/frame/equip/{frame_key}")
async def equip_frame(frame_key: str, user=__import__("fastapi").Depends(auth_user)):
    creator_frame = frame_key == "creator_exclusive" and user["id"] == CREATOR_USER_ID
    if frame_key not in FRAME_BY_KEY and not creator_frame:
        raise HTTPException(404, "Frame မတွေ့ပါ။")
    async with pool.acquire() as c:
        owned = creator_frame or await c.fetchval(
            "SELECT EXISTS(SELECT 1 FROM miniapp_frame_purchases WHERE user_id=$1 AND frame_key=$2)",
            user["id"], frame_key)
        if not owned:
            raise HTTPException(403, "ဒီ Frame ကို အရင်ဝယ်ယူပါ။")
        await c.execute("""
            INSERT INTO miniapp_frame_equipped(user_id,frame_key) VALUES($1,$2)
            ON CONFLICT(user_id) DO UPDATE SET frame_key=EXCLUDED.frame_key,
                equipped_at=NOW()
        """, user["id"], frame_key)
    return {"ok": True, "frame_key": frame_key}


@app.post("/api/frame/unequip")
async def unequip_frame(user=__import__("fastapi").Depends(auth_user)):
    async with pool.acquire() as c:
        await c.execute("DELETE FROM miniapp_frame_equipped WHERE user_id=$1", user["id"])
    return {"ok": True, "frame_key": None}


BLIND_BOXES = {
    500: {"min": "uncommon", "max": "mystical", "weights": {"uncommon": 80, "rare": 17, "legendary": 2.5, "mystical": 0.5}},
    1000: {"min": "rare", "max": "crossverse", "weights": {"rare": 85, "mystical": 10, "legendary": 3, "divine": 1, "monster": 0.5, "crossverse": 0.5}},
    2000: {"min": "mystical", "max": "cataphract", "weights": {"mystical": 82, "legendary": 12, "divine": 4, "monster": 1, "crossverse": 0.8, "cataphract": 0.2}},
    3000: {"min": "divine", "max": "supreme", "weights": {"divine": 92, "monster": 5, "crossverse": 2, "cataphract": 0.8, "supreme": 0.2}},
}

@app.get("/api/boxes")
async def list_boxes(user=__import__("fastapi").Depends(auth_user)):
    return {"boxes": [{"price": price, "min": cfg["min"].title(), "max": cfg["max"].title(),
                       "weights": cfg["weights"]} for price, cfg in BLIND_BOXES.items()]}

@app.post("/api/box/open/{price}")
async def open_box(price: int, user=__import__("fastapi").Depends(auth_user)):
    cfg = BLIND_BOXES.get(price)
    if not cfg:
        raise HTTPException(404, "ဒီ Box မရှိပါ။")
    # Main bot internal rarity names are converted to Mini App public names.
    eligible = set(cfg["weights"])
    async with pool.acquire() as c:
        async with c.transaction():
            account = await c.fetchrow("SELECT coins FROM users WHERE user_id=$1 FOR UPDATE", user["id"])
            if not account:
                raise HTTPException(404, "Bot account မတွေ့ပါ။")
            balance = int(account["coins"] or 0)
            if balance < price:
                raise HTTPException(400, f"{price:,} Kachi လိုအပ်ပါတယ်။")
            rows = await c.fetch(f"""
                SELECT c.card_id, c.name, ({RARITY_CASE_SQL}) AS rarity
                FROM cards c
                WHERE ({RARITY_CASE_SQL}) = ANY($1::text[])
            """, list(eligible))
            by_rarity = {}
            for row in rows:
                by_rarity.setdefault(row["rarity"], []).append(row)
            available_weights = {r: w for r, w in cfg["weights"].items() if by_rarity.get(r)}
            if not available_weights:
                raise HTTPException(409, "ဒီ Box အတွက် ရနိုင်တဲ့ Card မရှိသေးပါ။")
            rarity = random.choices(list(available_weights), weights=list(available_weights.values()), k=1)[0]
            card = random.choice(by_rarity[rarity])
            await c.execute("UPDATE users SET coins=COALESCE(coins,0)-$1 WHERE user_id=$2", price, user["id"])
            await c.execute("""
                INSERT INTO user_cards(user_id, card_id, amount) VALUES($1,$2,1)
                ON CONFLICT(user_id, card_id) DO UPDATE SET amount=user_cards.amount+1
            """, user["id"], card["card_id"])
            new_balance = balance - price
    return {"ok": True, "price": price, "coins": new_balance,
            "card_id": int(card["card_id"]), "name": card["name"], "rarity": rarity.title()}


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
