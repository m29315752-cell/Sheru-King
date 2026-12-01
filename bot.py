
import os
import re
import logging
import random
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram import Update
from telegram.ext import (
    Application,
    MessageHandler,
    ContextTypes,
    filters,
)

# ==============================
# CONFIGURATION
# ==============================

BOT_TOKEN = os.getenv("BOT_TOKEN")
PORT = int(os.getenv("PORT", "10000"))

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

logger = logging.getLogger(__name__)

# ==============================
# RENDER HEALTH SERVER
# ==============================

class HealthHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"98Pay Bot Running")

    def log_message(self, format, *args):
        return


def start_health_server():
    server = ThreadingHTTPServer(
        ("0.0.0.0", PORT),
        HealthHandler
    )

    threading.Thread(
        target=server.serve_forever,
        daemon=True
    ).start()

    logger.info("Health server running on port %s", PORT)


# ==============================
# SELL REPLIES
# ==============================

SELL_REPLIES = [
    "Dear, please try rebinding your UPI tool to resolve the selling issue.",
    "Please relink your UPI tool and try selling again.",
    "Dear, try changing your UPI ID or primary bank account.",
    "Please rebind your UPI tool and check whether selling works.",
    "Try relinking your UPI tool for a smoother selling experience."
]

# ==============================
# WITHDRAW REPLIES
# ==============================

WITHDRAW_REPLIES = [
    "Dear, please check your linked bank account and try again.",
    "Please verify your withdrawal details and check the order status.",
    "Dear, your withdrawal issue may require some time. Please check again shortly.",
    "Please make sure your bank details are correctly linked.",
    "Kindly check your withdrawal status before submitting another request."
]

# ==============================
# KEYWORD DETECTION
# ==============================

SELL_PATTERNS = [
    r"\bsell\b",
    r"\bselling\b",
    r"\bsell\s*problem\b",
    r"\bsell\s*issue\b",
    r"\bsell\s*not\s*working\b",
    r"\bbechna\b",
    r"\bbuy\s*sell\b",
    r"\bupi\s*problem\b",
    r"\brebind\b",
    r"\brelink\b",
]

WITHDRAW_PATTERNS = [
    r"\bwithdraw\b",
    r"\bwithdrawal\b",
    r"\bwithdraw\s*problem\b",
    r"\bwithdraw\s*issue\b",
    r"\bcashout\b",
    r"\bwithdraw\s*pending\b",
    r"\bpaisa\s*nahi\s*mila\b",
]


def matches_patterns(message, patterns):
    return any(
        re.search(pattern, message)
        for pattern in patterns
    )


# ==============================
# MESSAGE HANDLER
# ==============================

async def handle_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not update.message or not update.message.text:
        return

    if update.effective_user and update.effective_user.is_bot:
        return

    message = update.message.text.lower().strip()

    is_sell = matches_patterns(message, SELL_PATTERNS)
    is_withdraw = matches_patterns(message, WITHDRAW_PATTERNS)

    if is_sell and is_withdraw:
        reply = (
            "Dear, please tell us whether your issue is related "
            "to selling or withdrawal so we can guide you correctly."
        )

    elif is_withdraw:
        reply = random.choice(WITHDRAW_REPLIES)

    elif is_sell:
        reply = random.choice(SELL_REPLIES)

    else:
        return

    try:
        await update.message.reply_text(reply)
        logger.info("Reply sent successfully.")

    except Exception:
        logger.exception("Failed to send reply.")


# ==============================
# BOT START
# ==============================

def main():

    if not BOT_TOKEN:
        raise ValueError(
            "BOT_TOKEN environment variable is missing."
        )

    start_health_server()

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_message
        )
    )

    logger.info("98Pay Bot started.")

    app.run_polling(drop_pending_updates=False)


if __name__ == "__main__":
    main()
