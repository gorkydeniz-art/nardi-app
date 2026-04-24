"""
Нарды-бот — Telegram бот с оплатой Stars и запуском Mini App
"""
import os
import json
import logging
import aiohttp
from telegram import (
    Update, InlineKeyboardMarkup, InlineKeyboardButton,
    LabeledPrice, WebAppInfo
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, PreCheckoutQueryHandler,
    filters, ContextTypes
)

logging.basicConfig(level=logging.INFO)

TELEGRAM_TOKEN = os.environ.get("NARDI_BOT_TOKEN", "")
GAME_URL = os.environ.get("GAME_URL", "https://your-app.railway.app")
SERVER_URL = os.environ.get("SERVER_URL", "https://your-app.railway.app")

# Стоимость партии в Stars
STARS_PRICE = 5


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🎲 Играть (1 устройство)", web_app=WebAppInfo(url=GAME_URL))],
        [InlineKeyboardButton("🌐 Создать онлайн-партию ⭐5", callback_data="create_online")],
        [InlineKeyboardButton("🔗 Присоединиться к партии", callback_data="join_online")],
    ])
    await update.message.reply_text(
        "♟ *Нарды* — длинные нарды в Telegram!\n\n"
        "• Играй с другом онлайн в реальном времени\n"
        "• Или на одном устройстве\n\n"
        "Онлайн-партия стоит ⭐ 5 Stars (каждый игрок).",
        parse_mode="Markdown",
        reply_markup=kb
    )


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "create_online":
        # Send Stars invoice to create a room
        await context.bot.send_invoice(
            chat_id=query.from_user.id,
            title="Партия в Нарды",
            description="Создать онлайн-комнату и пригласить соперника",
            payload=json.dumps({"action": "create", "user_id": str(query.from_user.id)}),
            currency="XTR",   # Telegram Stars
            prices=[LabeledPrice("Партия в Нарды", STARS_PRICE)],
        )

    elif query.data == "join_online":
        await query.message.reply_text(
            "Введите 6-значный код комнаты командой:\n`/join ABCDEF`",
            parse_mode="Markdown"
        )


async def cmd_join(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Присоединиться к комнате: /join ABCDEF"""
    if not context.args:
        await update.message.reply_text("Укажите код комнаты: /join ABCDEF")
        return

    room_code = context.args[0].upper()

    # Check if room exists
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{SERVER_URL}/room_status/{room_code}") as resp:
                if resp.status == 404:
                    await update.message.reply_text(f"Комната {room_code} не найдена.")
                    return
                data = await resp.json()
    except Exception as e:
        await update.message.reply_text(f"Ошибка сервера: {e}")
        return

    if data.get("full"):
        await update.message.reply_text("Комната уже заполнена!")
        return

    # Send Stars invoice to join
    await context.bot.send_invoice(
        chat_id=update.effective_user.id,
        title="Войти в партию",
        description=f"Присоединиться к комнате {room_code}",
        payload=json.dumps({"action": "join", "room_id": room_code, "user_id": str(update.effective_user.id)}),
        currency="XTR",
        prices=[LabeledPrice("Партия в Нарды", STARS_PRICE)],
    )


async def pre_checkout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Подтверждаем платёж Stars."""
    await update.pre_checkout_query.answer(ok=True)


async def successful_payment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """После успешной оплаты — создаём/открываем комнату."""
    payment = update.message.successful_payment
    payload = json.loads(payment.invoice_payload)
    action = payload.get("action")
    user_id = payload.get("user_id", str(update.effective_user.id))
    first_name = update.effective_user.first_name or "Игрок"

    if action == "create":
        # Create room on server
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{SERVER_URL}/create_room",
                    json={"player_id": user_id, "player_name": first_name}
                ) as resp:
                    data = await resp.json()
                    room_id = data["room_id"]
        except Exception as e:
            await update.message.reply_text(f"Ошибка создания комнаты: {e}")
            return

        game_url = f"{GAME_URL}?room={room_id}&player=0"
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("🎲 Открыть игру", web_app=WebAppInfo(url=game_url))
        ]])
        await update.message.reply_text(
            f"✅ Комната создана!\n\n"
            f"Код комнаты: `{room_id}`\n\n"
            f"Отправь другу:\n`/join {room_id}`\n\n"
            f"Жди, пока соперник присоединится, затем открой игру.",
            parse_mode="Markdown",
            reply_markup=kb
        )

    elif action == "join":
        room_id = payload.get("room_id")
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{SERVER_URL}/join_room",
                    json={"room_id": room_id, "player_id": user_id, "player_name": first_name}
                ) as resp:
                    if resp.status != 200:
                        err = await resp.json()
                        await update.message.reply_text(f"Ошибка: {err.get('detail')}")
                        return
        except Exception as e:
            await update.message.reply_text(f"Ошибка: {e}")
            return

        game_url = f"{GAME_URL}?room={room_id}&player=1"
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("🎲 Открыть игру", web_app=WebAppInfo(url=game_url))
        ]])
        await update.message.reply_text(
            f"✅ Вы вошли в комнату `{room_id}`!\n\nОткройте игру:",
            parse_mode="Markdown",
            reply_markup=kb
        )


def main():
    if not TELEGRAM_TOKEN:
        print("❌ Установите NARDI_BOT_TOKEN")
        return

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("join", cmd_join))

    from telegram.ext import CallbackQueryHandler
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(PreCheckoutQueryHandler(pre_checkout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))

    print("✅ Нарды-бот запущен!")
    app.run_polling()


if __name__ == "__main__":
    main()
