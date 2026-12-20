import sqlite3
import secrets
import logging
import os
import asyncio
import threading
from datetime import datetime
from io import BytesIO

from flask import Flask

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)

# ===== НАСТРОЙКИ =====
TOKEN = os.environ.get("TOKEN", "9120363600:AAFSGMZ4n6K1PAG0ZWy3LCGnPpXG9lcNIp4")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "9283424686"))
BOT_USERNAME = os.environ.get("BOT_USERNAME", "exer_hack_s2_bot")

PLANS = {
    "3d":   {"name": "3 ДНЯ",    "price": 299,  "days": 3},
    "7d":   {"name": "7 ДНЕЙ",   "price": 850,  "days": 7},
    "30d":  {"name": "30 ДНЕЙ",  "price": 3400, "days": 30},
    "life": {"name": "НАВСЕГДА", "price": 8999, "days": 0},
}
PROMOS = {"WINTER2026": 10, "EXER": 5}
DAILY_BONUS = 50
REF_BONUS = 100

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

# ===== БАЗА ДАННЫХ =====
def db():
    conn = sqlite3.connect("shop.db", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS users(
            uid INTEGER PRIMARY KEY,
            username TEXT,
            balance INTEGER DEFAULT 0,
            key TEXT,
            plan TEXT,
            hwid TEXT,
            promo INTEGER DEFAULT 0,
            daily_ts INTEGER DEFAULT 0,
            referrer INTEGER DEFAULT 0,
            ref_count INTEGER DEFAULT 0,
            buys INTEGER DEFAULT 0,
            expires INTEGER DEFAULT 0
        )""")
        conn.commit()

def get_user(uid, username=""):
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE uid=?", (uid,)).fetchone()
        if not row:
            hwid = "HWID-" + secrets.token_hex(3).upper()
            conn.execute(
                "INSERT INTO users(uid, username, hwid) VALUES(?,?,?)",
                (uid, username or "player", hwid)
            )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE uid=?", (uid,)).fetchone()
        else:
            if username and row["username"] != username:
                conn.execute("UPDATE users SET username=? WHERE uid=?", (username, uid))
                conn.commit()
                row = conn.execute("SELECT * FROM users WHERE uid=?", (uid,)).fetchone()
        return dict(row)

def upd(uid, **kw):
    with db() as conn:
        sets = ", ".join(f"{k}=?" for k in kw)
        conn.execute(f"UPDATE users SET {sets} WHERE uid=?", (*kw.values(), uid))
        conn.commit()

def all_users():
    with db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM users").fetchall()]

def stats():
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        buyers = conn.execute("SELECT COUNT(*) FROM users WHERE buys>0").fetchone()[0]
        keys = conn.execute("SELECT COUNT(*) FROM users WHERE key IS NOT NULL").fetchone()[0]
    return total, buyers, keys

# ===== КЛАВИАТУРЫ =====
def kb_main(uid=None):
    rows = [
        [InlineKeyboardButton("🛒 Магазин", callback_data="shop"),
         InlineKeyboardButton("👤 Профиль", callback_data="profile")],
        [InlineKeyboardButton("💰 Пополнить", callback_data="topup"),
         InlineKeyboardButton("🎁 Промокод", callback_data="promo")],
        [InlineKeyboardButton("📥 Скачать лоадер", callback_data="loader"),
         InlineKeyboardButton("⭐ Ежедневный бонус", callback_data="daily")],
        [InlineKeyboardButton("🤝 Рефералка", callback_data="ref"),
         InlineKeyboardButton("💬 Поддержка", callback_data="support")],
    ]
    if uid == ADMIN_ID:
        rows.append([InlineKeyboardButton("🔐 Админ-панель", callback_data="admin")])
    return InlineKeyboardMarkup(rows)

def kb_back():
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ В меню", callback_data="menu")]])

def kb_shop():
    rows = []
    for code, p in PLANS.items():
        rows.append([InlineKeyboardButton(
            f"{p['name']} — {p['price']} ₽",
            callback_data=f"buy:{code}"
        )])
    rows.append([InlineKeyboardButton("⬅️ В меню", callback_data="menu")])
    return InlineKeyboardMarkup(rows)

def kb_topup():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("500 ₽", callback_data="tp:500"),
         InlineKeyboardButton("1 000 ₽", callback_data="tp:1000")],
        [InlineKeyboardButton("3 000 ₽", callback_data="tp:3000"),
         InlineKeyboardButton("5 000 ₽", callback_data="tp:5000")],
        [InlineKeyboardButton("9 000 ₽", callback_data="tp:9000"),
         InlineKeyboardButton("10 000 ₽", callback_data="tp:10000")],
        [InlineKeyboardButton("⬅️ В меню", callback_data="menu")],
    ])

def kb_admin():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Статистика", callback_data="adm:stats"),
         InlineKeyboardButton("👥 Пользователи", callback_data="adm:users")],
        [InlineKeyboardButton("📢 Рассылка", callback_data="adm:broadcast"),
         InlineKeyboardButton("💸 Выдать баланс", callback_data="adm:givebal")],
        [InlineKeyboardButton("🔑 Выдать ключ", callback_data="adm:givekey")],
        [InlineKeyboardButton("⬅️ В меню", callback_data="menu")],
    ])

# ===== КЛЮЧИ И ЛОАДЕР =====
def gen_key(code):
    r1 = secrets.token_hex(2).upper()
    r2 = secrets.token_hex(2).upper()
    return f"EXER-{code.upper()}-{r1}-{r2}"

def days_left(ts):
    if not ts:
        return None
    return max(0, int((ts - datetime.now().timestamp()) // 86400))

def build_loader(user):
    key = user["key"] or "нет ключа"
    plan = user["plan"] or "не активен"
    hwid = user["hwid"] or "—"
    nick = user["username"] or "player"
    now = datetime.now().strftime("%d.%m.%Y %H:%M")

    return f"""EXER HACK — Standoff 2 LOADER
=====================================
Сгенерировано: {now}
Билд: v4.2.1
Статус античита: UNDETECTED

АККАУНТ
-------------------------------------
Никнейм: {nick}
Тариф: {plan}
Ключ: {key}
{hwid}

ПАРАМЕТРЫ СЕССИИ
-------------------------------------
Пинг до сервера: {8 + secrets.randbelow(25)} ms
Целевой FPS: {90 + secrets.randbelow(30)}
Режим защиты: Stream Proof + Safe Mode

ИНСТРУКЦИЯ
-------------------------------------
1. Запустите Standoff 2
2. Откройте лоадер EXER HACK
3. Вставьте ключ: {key}
4. Нажмите «Инжект» и дождитесь 100%
5. Меню открывается клавишей INSERT

Поддержка: @{BOT_USERNAME}
=====================================
"""

# ===== ХЕНДЛЕРЫ БОТА =====
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    get_user(u.id, u.username or u.first_name or "")

    if ctx.args and ctx.args[0].startswith("ref_"):
        try:
            ref_id = int(ctx.args[0][4:])
            if ref_id != u.id:
                me = get_user(u.id)
                if me["referrer"] == 0:
                    upd(u.id, referrer=ref_id)
                    ref = get_user(ref_id)
                    if ref and ref["uid"]:
                        upd(ref_id, balance=ref["balance"] + REF_BONUS,
                            ref_count=ref["ref_count"] + 1)
                        try:
                            await ctx.bot.send_message(
                                ref_id,
                                f"🤝 По твоей ссылке пришёл новый игрок!\n"
                                f"Бонус: +{REF_BONUS} ₽ на баланс."
                            )
                        except Exception:
                            pass
        except Exception:
            pass

    await update.message.reply_text(
        f"<b>EXER HACK</b> — магазин ключей Standoff 2\n\n"
        f"Привет, <b>{u.first_name}</b>! Выбирай действие:",
        reply_markup=kb_main(u.id),
        parse_mode="HTML"
    )

async def cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    u = update.effective_user
    user = get_user(u.id, u.username or u.first_name or "")
    data = q.data

    if data == "menu":
        await q.edit_message_text(
            f"<b>Главное меню</b>\n\n"
            f"Баланс: <b>{user['balance']} ₽</b>\n"
            f"Тариф: <b>{user['plan'] or 'не активен'}</b>",
            reply_markup=kb_main(u.id),
            parse_mode="HTML"
        )
        return

    if data == "shop":
        await q.edit_message_text(
            "<b>🛒 Магазин ключей</b>\n\nВыбери тариф:",
            reply_markup=kb_shop(),
            parse_mode="HTML"
        )
        return

    if data.startswith("buy:"):
        code = data.split(":")[1]
        plan = PLANS[code]
        price = plan["price"]
        if user["promo"]:
            price = int(price * (100 - user["promo"]) / 100)

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"✅ Оплатить {price} ₽ с баланса",
                                  callback_data=f"pay:{code}")],
            [InlineKeyboardButton("⬅️ Назад", callback_data="shop")],
        ])

        text = f"<b>{plan['name']}</b>\nЦена: <b>{price} ₽</b>\n"
        if user["promo"]:
            text += f"Скидка: <b>-{user['promo']}%</b>\n"
        text += f"\nТвой баланс: <b>{user['balance']} ₽</b>"

        await q.edit_message_text(text, reply_markup=kb, parse_mode="HTML")
        return

    if data.startswith("pay:"):
        code = data.split(":")[1]
        plan = PLANS[code]
        price = plan["price"]
        if user["promo"]:
            price = int(price * (100 - user["promo"]) / 100)

        if user["balance"] < price:
            await q.answer("Недостаточно средств — пополни баланс", show_alert=True)
            return

        key = gen_key(code)
        expires = 0
        if plan["days"] > 0:
            expires = int((datetime.now().timestamp()) + plan["days"] * 86400)

        upd(u.id,
            balance=user["balance"] - price,
            key=key,
            plan=plan["name"],
            buys=user["buys"] + 1,
            expires=expires)

        await q.edit_message_text(
            f"✅ <b>Оплачено!</b>\n\n"
            f"Тариф: <b>{plan['name']}</b>\n"
            f"Ключ: <code>{key}</code>\n"
            f"HWID: <code>{user['hwid']}</code>\n\n"
            f"Лоадер — в главном меню.",
            reply_markup=kb_back(),
            parse_mode="HTML"
        )

        try:
            await ctx.bot.send_message(
                ADMIN_ID,
                f"💰 <b>Продажа</b>\n"
                f"Игрок: <b>{u.first_name}</b> (@{u.username or '—'})\n"
                f"ID: <code>{u.id}</code>\n"
                f"Тариф: <b>{plan['name']}</b>\n"
                f"Сумма: <b>{price} ₽</b>",
                parse_mode="HTML"
            )
        except Exception:
            pass
        return

    if data == "profile":
        dl = days_left(user.get("expires"))
        exp_line = ""
        if user["plan"] and user["plan"] != "НАВСЕГДА" and dl is not None:
            exp_line = f"\nОсталось: <b>{dl} дн.</b>"

        await q.edit_message_text(
            f"<b>👤 Профиль</b>\n\n"
            f"Ник: <b>{user['username'] or u.first_name}</b>\n"
            f"ID: <code>{u.id}</code>\n"
            f"Баланс: <b>{user['balance']} ₽</b>\n"
            f"Тариф: <b>{user['plan'] or 'не активен'}</b>{exp_line}\n"
            f"Ключ: <code>{user['key'] or 'нет'}</code>\n"
            f"HWID: <code>{user['hwid']}</code>\n"
            f"Скидка: <b>{user['promo']}%</b>\n"
            f"Покупок: <b>{user['buys']}</b>",
            reply_markup=kb_back(),
            parse_mode="HTML"
        )
        return

    if data == "topup":
        await q.edit_message_text(
            "💰 <b>Пополнение баланса</b>\n\nВыбери сумму:",
            reply_markup=kb_topup(),
            parse_mode="HTML"
        )
        return

    if data.startswith("tp:"):
        amount = int(data.split(":")[1])
        upd(u.id, balance=user["balance"] + amount)
        await q.edit_message_text(
            f"✅ Баланс пополнен на <b>{amount} ₽</b>\n\n"
            f"Новый баланс: <b>{user['balance'] + amount} ₽</b>",
            reply_markup=kb_back(),
            parse_mode="HTML"
        )
        return

    if data == "promo":
        ctx.user_data["await_promo"] = True
        await q.edit_message_text(
            "🎁 <b>Промокод</b>\n\n"
            "Отправь промокод следующим сообщением:\n"
            "Например: <code>WINTER2026</code>",
            reply_markup=kb_back(),
            parse_mode="HTML"
        )
        return

    if data == "daily":
        now = int(datetime.now().timestamp())
        last = user["daily_ts"] or 0
        if now - last < 86400:
            left = 86400 - (now - last)
            h = left // 3600
            m = (left % 3600) // 60
            await q.answer(f"Бонус уже получен. Жди {h}ч {m}м", show_alert=True)
            return
        upd(u.id, balance=user["balance"] + DAILY_BONUS, daily_ts=now)
        await q.edit_message_text(
            f"⭐ <b>Ежедневный бонус</b>\n\n"
            f"Ты получил <b>+{DAILY_BONUS} ₽</b> на баланс!\n"
            f"Текущий баланс: <b>{user['balance'] + DAILY_BONUS} ₽</b>",
            reply_markup=kb_back(),
            parse_mode="HTML"
        )
        return

    if data == "ref":
        bot_name = ctx.bot.username or BOT_USERNAME
        link = f"https://t.me/{bot_name}?start=ref_{u.id}"
        await q.edit_message_text(
            f"<b>🤝 Реферальная программа</b>\n\n"
            f"Приглашай друзей и получай <b>+{REF_BONUS} ₽</b> за каждого!\n\n"
            f"Твоя ссылка:\n<code>{link}</code>\n\n"
            f"Приглашено: <b>{user['ref_count']}</b>",
            reply_markup=kb_back(),
            parse_mode="HTML"
        )
        return

    if data == "loader":
        content = build_loader(user)
        await ctx.bot.send_document(
            chat_id=u.id,
            document=BytesIO(content.encode("utf-8")),
            filename="exer_loader.txt",
            caption="📥 <b>Файл лоадера</b>\nКлюч и инструкция внутри.",
            parse_mode="HTML"
        )
        return

    if data == "support":
        await q.edit_message_text(
            "💬 <b>Поддержка</b>\n\n"
            f"По всем вопросам пиши: <b>@{BOT_USERNAME}</b>\n"
            "Отвечаем в течение 5–10 минут.",
            reply_markup=kb_back(),
            parse_mode="HTML"
        )
        return

    if data == "admin" and u.id == ADMIN_ID:
        await q.edit_message_text(
            "🔐 <b>Админ-панель</b>\n\nВыбери действие:",
            reply_markup=kb_admin(),
            parse_mode="HTML"
        )
        return

    if data.startswith("adm:") and u.id == ADMIN_ID:
        action = data.split(":")[1]

        if action == "stats":
            total, buyers, keys = stats()
            await q.edit_message_text(
                f"📊 <b>Статистика</b>\n\n"
                f"👥 Пользователей: <b>{total}</b>\n"
                f"🛒 Покупателей: <b>{buyers}</b>\n"
                f"🔑 Активных ключей: <b>{keys}</b>\n\n"
                f"Твой баланс: <b>{user['balance']} ₽</b>",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⬅️ Назад", callback_data="admin")]
                ]),
                parse_mode="HTML"
            )
            return

        if action == "users":
            users = all_users()
            users = sorted(users, key=lambda x: x["buys"], reverse=True)[:20]
            lines = []
            for i, us in enumerate(users, 1):
                lines.append(
                    f"{i}. <b>{us['username'] or 'player'}</b> "
                    f"(<code>{us['uid']}</code>) — "
                    f"{us['balance']} ₽ · покупок: {us['buys']}"
                )
            text = "👥 <b>Топ пользователей</b>\n\n" + ("\n".join(lines) if lines else "Пусто")
            await q.edit_message_text(
                text,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⬅️ Назад", callback_data="admin")]
                ]),
                parse_mode="HTML"
            )
            return

        if action == "broadcast":
            ctx.user_data["await_broadcast"] = True
            await q.edit_message_text(
                "📢 <b>Рассылка</b>\n\nОтправь текст сообщения следующим сообщением:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⬅️ Назад", callback_data="admin")]
                ]),
                parse_mode="HTML"
            )
            return

        if action == "givebal":
            ctx.user_data["await_givebal"] = True
            await q.edit_message_text(
                "💸 <b>Выдать баланс</b>\n\nОтправь: <code>id сумма</code>\n"
                "Например: <code>123456789 500</code>",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⬅️ Назад", callback_data="admin")]
                ]),
                parse_mode="HTML"
            )
            return

        if action == "givekey":
            ctx.user_data["await_givekey"] = True
            await q.edit_message_text(
                "🔑 <b>Выдать ключ</b>\n\nОтправь: <code>id тариф</code>\n"
                "Тарифы: <code>3d, 7d, 30d, life</code>\n"
                "Например: <code>123456789 7d</code>",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⬅️ Назад", callback_data="admin")]
                ]),
                parse_mode="HTML"
            )
            return

async def msg_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    text = (update.message.text or "").strip()

    if u.id == ADMIN_ID:
        if ctx.user_data.get("await_broadcast"):
            ctx.user_data["await_broadcast"] = False
            users = all_users()
            sent = 0
            for us in users:
                try:
                    await ctx.bot.send_message(us["uid"], text)
                    sent += 1
                    await asyncio.sleep(0.05)
                except Exception:
                    pass
            await update.message.reply_text(
                f"✅ Рассылка отправлена: {sent}/{len(users)}",
                reply_markup=kb_main(u.id)
            )
            return

        if ctx.user_data.get("await_givebal"):
            ctx.user_data["await_givebal"] = False
            try:
                parts = text.split()
                uid = int(parts[0]); amt = int(parts[1])
                us = get_user(uid)
                upd(uid, balance=us["balance"] + amt)
                await update.message.reply_text(
                    f"✅ +{amt} ₽ → <code>{uid}</code>", parse_mode="HTML"
                )
                try:
                    await ctx.bot.send_message(
                        uid, f"💸 Тебе начислено <b>{amt} ₽</b>", parse_mode="HTML"
                    )
                except Exception:
                    pass
            except Exception:
                await update.message.reply_text("❌ Формат: id сумма")
            return

        if ctx.user_data.get("await_givekey"):
            ctx.user_data["await_givekey"] = False
            try:
                parts = text.split()
                uid = int(parts[0]); code = parts[1].lower()
                plan = PLANS[code]
                key = gen_key(code)
                upd(uid, key=key, plan=plan["name"], buys=1)
                await update.message.reply_text(
                    f"✅ Ключ <code>{key}</code> выдан → <code>{uid}</code>",
                    parse_mode="HTML"
                )
                try:
                    await ctx.bot.send_message(
                        uid,
                        f"🔑 <b>Тебе выдан ключ!</b>\n\n"
                        f"Тариф: <b>{plan['name']}</b>\n"
                        f"Ключ: <code>{key}</code>",
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
            except Exception:
                await update.message.reply_text("❌ Формат: id тариф (3d, 7d, 30d, life)")
            return

    if ctx.user_data.get("await_promo"):
        ctx.user_data["await_promo"] = False
        code = text.upper()
        if code in PROMOS:
            upd(u.id, promo=PROMOS[code])
            await update.message.reply_text(
                f"✅ Промокод применён: скидка <b>{PROMOS[code]}%</b>",
                reply_markup=kb_main(u.id),
                parse_mode="HTML"
            )
        else:
            await update.message.reply_text(
                "❌ Неверный промокод", reply_markup=kb_main(u.id)
            )
        return

    await update.message.reply_text(
        "Используй /start — откроется главное меню.",
        reply_markup=kb_main(u.id)
    )

async def admin_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    await update.message.reply_text(
        "🔐 <b>Админ-панель</b>",
        reply_markup=kb_admin(),
        parse_mode="HTML"
    )

async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"<b>EXER HACK — помощь</b>\n\n/start — главное меню\n\n"
        f"По вопросам: @{BOT_USERNAME}",
        parse_mode="HTML"
    )

# ===== FLASK ДЛЯ RENDER =====
flask_app = Flask(__name__)

@flask_app.route("/")
@flask_app.route("/health")
def health():
    return "OK", 200

# ===== ЗАПУСК =====
def main():
    init_db()

    # Flask в фоновом потоке, чтобы Render видел открытый порт
    def run_flask():
        port = int(os.environ.get("PORT", 10000))
        flask_app.run(host="0.0.0.0", port=port, use_reloader=False, threaded=True)

    threading.Thread(target=run_flask, daemon=True).start()

    # ВАЖНО: создаём event loop вручную (фикс для Python 3.14)
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(cb))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, msg_handler))

    logging.info("Бот запущен. Админ: %s", ADMIN_ID)
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
