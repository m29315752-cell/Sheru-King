
import os
import re
import html
import logging
import random
import asyncio
import threading
import requests

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    MessageHandler,
    ContextTypes,
    filters,
)

# ==================================================
# 98PAY BOT - CONFIGURATION
# ==================================================

BOT_TOKEN = os.getenv("BOT_TOKEN")
OCR_API_KEY = os.getenv("OCR_API_KEY")

PORT = int(os.getenv("PORT", "10000"))

WORKING_GROUP_ID = -1003745385592

OCR_API_URL = "https://api.ocr.space/parse/image"

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

logger = logging.getLogger(__name__)


# ==================================================
# RENDER HEALTH SERVER
# ==================================================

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


# ==================================================
# SELL REPLIES
# ==================================================

SELL_REPLIES = [
    "Dear, please try rebinding your UPI tool to resolve the selling issue.",
    "Please relink your UPI tool and try selling again.",
    "Dear, try changing your UPI ID or primary bank account.",
    "Please rebind your UPI tool and check whether selling works.",
    "Try relinking your UPI tool for a smoother selling experience."
]


# ==================================================
# WITHDRAW REPLIES
# ==================================================

WITHDRAW_REPLIES = [
    "Dear, please check your linked bank account and try again.",
    "Please verify your withdrawal details and check the order status.",
    "Dear, your withdrawal issue may require some time. Please check again shortly.",
    "Please make sure your bank details are correctly linked.",
    "Kindly check your withdrawal status before submitting another request."
]


# ==================================================
# PAYING REPLIES
# ==================================================

PAYING_REPLIES = [
    "Don't worry, it may take some time. Please wait for system processing.",
    "Don't worry, this isn't necessarily an issue. Please wait for processing.",
    "Make sure your tool is active. If active, please wait for processing.",
    "Dear, please allow 1–30 minutes for verification and processing.",
    "Your payment is still processing. Kindly wait a little longer.",
    "Please stay patient while the system completes the process.",
    "Don't worry dear, please give the system some time to process.",
    "Your order is under processing. Please wait patiently.",
    "Kindly wait while your transaction is being checked.",
    "Please keep your required tool active and wait for processing.",
    "Dear, the system may need some extra time. Please wait.",
    "Please allow some time for the payment verification process.",
    "Your request is being processed. Kindly wait.",
    "No need to worry. Please wait for the system update.",
    "Dear, please wait a few minutes for the processing to complete.",
    "Make sure your linked tool is active and working properly.",
    "Please don't submit repeated requests. Wait for the current process.",
    "Your transaction is still in progress. Kindly be patient.",
    "Please allow 1–30 minutes for the system to complete verification.",
    "Dear, kindly keep your tool active until processing is completed.",
    "The payment process may take a little time. Please wait.",
    "Please wait patiently while your order status is being updated.",
    "Don't worry, dear. Give the system a little more time.",
    "Kindly check that your required tool is active, then wait.",
    "Your request is currently under verification. Please wait.",
    "Please stay online and allow the system some time.",
    "Dear, processing is still ongoing. Kindly wait.",
    "Your transaction needs some time for verification. Please be patient.",
    "Please wait for the payment status to update.",
    "Don't worry. Kindly allow the system to finish processing.",
    "Make sure your UPI tool is active and wait for the next update.",
    "Dear, please give it 1–30 minutes for processing.",
    "Your order has not completed processing yet. Please wait.",
    "Please be patient while the system checks your transaction.",
    "Kindly avoid making another request until the current one is processed.",
    "The system is still working on your request. Please wait.",
    "Please keep your linked payment tool active.",
    "Dear, wait for the verification process to finish.",
    "Your payment status may take some time to refresh.",
    "Please allow the required processing time.",
    "Everything may simply need a little more time. Kindly wait.",
    "Dear, please don't worry. Wait for the system response.",
    "Your request is still being handled by the system.",
    "Please wait patiently for the transaction update.",
    "Keep your required tool active and allow processing to continue.",
    "Kindly give the payment system some time to complete the process.",
    "Dear, please wait 1–30 minutes for the status update.",
    "Your transaction is under checking. Please remain patient.",
    "Please wait until the current processing is completed.",
    "Don't worry dear, your request may still be processing.",
    "Please ensure your tool is active before waiting for processing.",
    "Kindly wait a little longer for verification to finish.",
    "The payment status is not updated yet. Please check again shortly.",
    "Dear, please allow the system to complete its verification.",
    "Please remain patient while your transaction is being processed.",
    "Your payment is being checked. Kindly wait for the next update."
]


# ==================================================
# KEYWORD DETECTION
# ==================================================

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

PAYING_PATTERNS = [
    r"\bpaying\b",
    r"\bpayment\s+processing\b",
    r"\bprocessing\s+payment\b",
    r"\bpaying\s+status\b",
    r"\bpayment\s+pending\b",
]


def matches_patterns(message, patterns):
    return any(
        re.search(pattern, message)
        for pattern in patterns
    )


# ==================================================
# ADMIN & OWNER PROTECTION
# ==================================================

async def is_admin_or_owner(update, context):

    chat = update.effective_chat
    user = update.effective_user
    message = update.effective_message

    if not chat or not user:
        return False

    if chat.type not in ("group", "supergroup"):
        return False

    if message and message.sender_chat:
        return True

    try:
        administrators = await context.bot.get_chat_administrators(
            chat_id=chat.id
        )

        admin_ids = {
            admin.user.id
            for admin in administrators
        }

        if user.id in admin_ids:
            return True

        return False

    except Exception:
        logger.exception("Admin verification failed.")
        return True


# ==================================================
# FAILURE SCREENSHOT - IDENTIFIER DETECTION
# ==================================================

UID_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z0-9]{8}(?![A-Za-z0-9])"
)

ORDER_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z0-9]{24}(?![A-Za-z0-9])"
)


def valid_identifier(value):

    return (
        any(c.isdigit() for c in value)
        and any(c.islower() for c in value)
        and any(c.isupper() for c in value)
        and value.isalnum()
    )


def extract_identifiers(text):

    uids = []
    orders = []

    for value in UID_PATTERN.findall(text):

        if valid_identifier(value) and value not in uids:
            uids.append(value)

    for value in ORDER_PATTERN.findall(text):

        if valid_identifier(value) and value not in orders:
            orders.append(value)

    return (
        ", ".join(uids) if uids else "Not Found",
        ", ".join(orders) if orders else "Not Found"
    )


# ==================================================
# AMOUNT EXTRACTION
# ==================================================

def extract_amount(text):

    patterns = [
        r"(?:amount|amt|paid|total)\s*[:\-]?\s*(?:₹|rs\.?|inr)?\s*([0-9][0-9,]*(?:\.\d{1,2})?)",
        r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]*(?:\.\d{1,2})?)",
    ]

    for pattern in patterns:

        match = re.search(
            pattern,
            text,
            re.IGNORECASE
        )

        if match:
            return match.group(1)

    return "Not Found"


# ==================================================
# OCR.SPACE IMAGE RECOGNITION
# ==================================================

def run_ocr(image_bytes):

    if not OCR_API_KEY:
        raise ValueError("OCR_API_KEY is missing.")

    response = requests.post(
        OCR_API_URL,
        data={
            "apikey": OCR_API_KEY,
            "language": "eng",
            "isOverlayRequired": False,
            "OCREngine": 2,
            "scale": True,
        },
        files={
            "file": (
                "failure.jpg",
                image_bytes,
                "image/jpeg"
            )
        },
        timeout=60
    )

    response.raise_for_status()

    result = response.json()

    if result.get("IsErroredOnProcessing"):
        raise ValueError(
            str(result.get("ErrorMessage", "OCR processing failed"))
        )

    parsed_results = result.get("ParsedResults", [])

    if not parsed_results:
        return ""

    return "\n".join(
        item.get("ParsedText", "")
        for item in parsed_results
    )


# ==================================================
# FAILURE CASE TRACKING
# ==================================================

# Maps forwarded Working Group message IDs to original cases.
# This is in-memory storage and resets if Render restarts.

PENDING_FAILURES = {}


# ==================================================
# FAILURE SCREENSHOT HANDLER
# ==================================================

async def handle_failure_screenshot(update, context):

    message = update.message

    if not message:
        return

    chat = update.effective_chat

    if not chat:
        return

    # Working Group is only for forwarding and staff replies.
    if chat.id == WORKING_GROUP_ID:
        return

    if chat.type not in ("group", "supergroup"):
        return

    if await is_admin_or_owner(update, context):
        return

    if not message.photo:
        return

    user = update.effective_user

    if not user:
        return

    # Download original screenshot.
    try:
        photo = message.photo[-1]

        telegram_file = await context.bot.get_file(
            photo.file_id
        )

        image_bytes = await telegram_file.download_as_bytearray()

    except Exception:
        logger.exception("Screenshot download failed.")
        return

    # OCR processing.
    try:
        ocr_text = await asyncio.to_thread(
            run_ocr,
            bytes(image_bytes)
        )

    except Exception:
        logger.exception("OCR processing failed.")

        await message.reply_text(
            "Sorry, screenshot reading failed. Please try again."
        )
        return

    combined_text = (
        (message.caption or "")
        + "\n"
        + ocr_text
    )

    # Only process screenshots containing failure status.
    if not re.search(
        r"\b(failure|failed|fail)\b",
        combined_text,
        re.IGNORECASE
    ):
        logger.info("Screenshot is not identified as FAILURE.")
        return

    uid, order_number = extract_identifiers(combined_text)

    amount = extract_amount(ocr_text)

    # Require at least one valid identifier.
    if uid == "Not Found" and order_number == "Not Found":

        await message.reply_text(
            "Please Share Your 98pay Uid Or 98pay Order Number With Failure Screenshot."
        )
        return

    # Forward screenshot and details to Working Group.
    username = user.full_name

    caption = (
        "<b>KINDLY CHECK THIS</b>\n\n"
        f"UID: <code>{html.escape(uid)}</code>\n"
        f"ORDER NUMBER: <code>{html.escape(order_number)}</code>\n"
        f"STATUS: FAILURE\n"
        f"AMOUNT: {html.escape(amount)}\n\n"
        "● Paid But Not Received.\n\n"
        f"USER: {html.escape(username)}"
    )

    try:

        forwarded = await context.bot.send_photo(
            chat_id=WORKING_GROUP_ID,
            photo=photo.file_id,
            caption=caption,
            parse_mode=ParseMode.HTML
        )

        # Save original user and group details.
        PENDING_FAILURES[forwarded.message_id] = {
            "source_chat_id": chat.id,
            "source_user_id": user.id,
            "source_message_id": message.message_id,
            "uid": uid,
            "order_number": order_number,
            "amount": amount,
        }

        logger.info(
            "Failure screenshot forwarded. Group message ID: %s",
            forwarded.message_id
        )

    except Exception:
        logger.exception("Failure forwarding failed.")

        await message.reply_text(
            "Sorry, forwarding failed. Please try again later."
        )


# ==================================================
# WORKING GROUP STAFF REPLY HANDLER
# ==================================================

async def handle_staff_reply(update, context):

    message = update.message

    if not message:
        return

    if not message.reply_to_message:
        return

    if update.effective_chat.id != WORKING_GROUP_ID:
        return

    replied_message_id = message.reply_to_message.message_id

    case = PENDING_FAILURES.get(replied_message_id)

    if not case:
        return

    if not message.text:
        return

    tech_reply = message.text.strip()

    if not tech_reply:
        return

    uid = case["uid"]
    amount = case["amount"]

    user_id = case["source_user_id"]

    # Mention original user in the original source group.
    mention = (
        f'<a href="tg://user?id={user_id}">Original User</a>'
    )

    result_message = (
        f"YOUR FAILURE PAYING CHECKED\n\n"
        f"UID: {html.escape(uid)}\n"
        f"ORDER NUMBER: {html.escape(case['order_number'])}\n"
        f"AMOUNT: {html.escape(amount)}\n"
        f"STATUS: FAILURE\n"
        f"TECH TEAM REPLY: {html.escape(tech_reply)}\n\n"
        f"● 98pay support\n\n"
        f"{mention}"
    )

    try:

        await context.bot.send_message(
            chat_id=case["source_chat_id"],
            text=result_message,
            parse_mode=ParseMode.HTML,
            reply_to_message_id=case["source_message_id"]
        )

        # Remove completed case from tracking.
        PENDING_FAILURES.pop(replied_message_id, None)

        logger.info("Failure result delivered to original group.")

    except Exception:
        logger.exception("Could not send staff result.")


# ==================================================
# NORMAL TEXT MESSAGE HANDLER
# ==================================================

async def handle_message(update, context):

    if not update.message or not update.message.text:
        return

    if update.effective_user and update.effective_user.is_bot:
        return

    chat = update.effective_chat

    if not chat:
        return

    # Never auto-reply inside the Working Group.
    if chat.id == WORKING_GROUP_ID:
        return

    if await is_admin_or_owner(update, context):
        return

    message = update.message.text.lower().strip()

    is_sell = matches_patterns(message, SELL_PATTERNS)
    is_withdraw = matches_patterns(message, WITHDRAW_PATTERNS)
    is_paying = matches_patterns(message, PAYING_PATTERNS)

    if is_paying:

        reply = random.choice(PAYING_REPLIES)

    elif is_sell and is_withdraw:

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


# ==================================================
# MAIN
# ==================================================

def main():

    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN is missing.")

    if not OCR_API_KEY:
        raise ValueError("OCR_API_KEY is missing.")

    start_health_server()

    app = Application.builder().token(BOT_TOKEN).build()

    # Working Group staff replies.
    app.add_handler(
        MessageHandler(
            filters.Chat(WORKING_GROUP_ID)
            & filters.REPLY
            & ~filters.COMMAND,
            handle_staff_reply
        ),
        group=0
    )

    # Failure screenshot detection.
    app.add_handler(
        MessageHandler(
            filters.PHOTO,
            handle_failure_screenshot
        ),
        group=1
    )

    # Normal SELL / WITHDRAW / PAYING replies.
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_message
        ),
        group=2
    )

    logger.info("98Pay Bot started successfully.")

    app.run_polling(
        drop_pending_updates=False
    )


if __name__ == "__main__":
    main()
