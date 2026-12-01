import os
import re
import html
import json
import logging
import random
import asyncio
import threading
import io
import requests

from pathlib import Path
from PIL import Image, ImageEnhance, ImageFilter, ImageOps
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    MessageHandler,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ==================================================
# 1. CONFIGURATION
# ==================================================

BOT_TOKEN = os.getenv("BOT_TOKEN")
OCR_API_KEY = os.getenv("OCR_API_KEY")
PORT = int(os.getenv("PORT", "10000"))

OWNER_ID = 8879359473
WORKING_GROUP_ID = -1003745385592
OCR_API_URL = "https://api.ocr.space/parse/image"
SETTINGS_FILE = Path(os.getenv("SETTINGS_FILE", "bot_settings.json"))

DEFAULT_SETTINGS = {
    "master": True,
    "sell": True,
    "withdraw": True,
    "paying": True,
    "failure_ocr": True,
    "buy_record": True,
    "staff_forward": True,
}

SETTING_LABELS = {
    "sell": "SELL Auto Reply",
    "withdraw": "WITHDRAW Auto Reply",
    "paying": "55 PAYING Replies",
    "failure_ocr": "FAILURE Screenshot OCR",
    "buy_record": "BUY RECORD Detection",
    "staff_forward": "Staff Reply Forwarding",
}

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)


# ==================================================
# 2. SETTINGS STORAGE
# ==================================================

def load_settings():
    settings = DEFAULT_SETTINGS.copy()

    try:
        if SETTINGS_FILE.exists():
            with SETTINGS_FILE.open("r", encoding="utf-8") as file:
                saved = json.load(file)

            if isinstance(saved, dict):
                for key in DEFAULT_SETTINGS:
                    if isinstance(saved.get(key), bool):
                        settings[key] = saved[key]

    except Exception:
        logger.exception("Could not load settings; using default settings.")

    return settings


SETTINGS = load_settings()


def save_settings():
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary_file = SETTINGS_FILE.with_suffix(".tmp")

        with temporary_file.open("w", encoding="utf-8") as file:
            json.dump(SETTINGS, file, indent=2)

        temporary_file.replace(SETTINGS_FILE)
        return True

    except Exception:
        logger.exception("Could not save settings.")
        return False


def feature_enabled(name):
    return SETTINGS.get("master", True) and SETTINGS.get(name, True)


# ==================================================
# 3. OWNER-ONLY TELEGRAM CONTROL PANEL
# ==================================================

def is_owner(update):
    user = update.effective_user
    return bool(user and user.id == OWNER_ID)


def control_keyboard():
    # Compact two-column layout for a cleaner Telegram control dashboard.
    rows = []
    keys = list(SETTING_LABELS.items())

    for index in range(0, len(keys), 2):
        row = []
        for key, label in keys[index:index + 2]:
            status = "🟢" if SETTINGS[key] else "🔴"
            short_label = {
                "sell": "SELL",
                "withdraw": "WITHDRAW",
                "paying": "PAYING ×55",
                "failure_ocr": "FAILURE OCR",
                "buy_record": "BUY RECORD",
                "staff_forward": "STAFF REPLY",
            }[key]
            row.append(InlineKeyboardButton(
                f"{status} {short_label}",
                callback_data=f"toggle:{key}"
            ))
        rows.append(row)

    master_status = "🟢 ON" if SETTINGS["master"] else "🔴 OFF"
    rows.append([InlineKeyboardButton(
        f"⚙️ MASTER SYSTEM  ·  {master_status}",
        callback_data="toggle:master"
    )])
    rows.append([
        InlineKeyboardButton("📊 SYSTEM STATUS", callback_data="status"),
        InlineKeyboardButton("↻ RESET DEFAULTS", callback_data="reset")
    ])
    return InlineKeyboardMarkup(rows)


def status_text():
    master_on = SETTINGS["master"]
    active_count = sum(1 for key in SETTING_LABELS if SETTINGS[key])
    total_count = len(SETTING_LABELS)
    system_label = "🟢 OPERATIONAL" if master_on else "🔴 PAUSED"

    lines = [
        "<b>━━━━━━━━━━━━━━━━━━━━</b>",
        "🤖 <b>SHERU-KING</b>",
        "<b>CONTROL CENTER</b>",
        "<i>98Pay • Owner Dashboard</i>",
        "<b>━━━━━━━━━━━━━━━━━━━━</b>",
        "",
        f"<b>SYSTEM:</b> {system_label}",
        f"<b>MODULES ENABLED:</b> {active_count}/{total_count}",
        f"<b>OWNER:</b> <code>{OWNER_ID}</code>",
        "",
        "<b>FEATURE OVERVIEW</b>",
    ]

    for key, label in SETTING_LABELS.items():
        status = "🟢 ENABLED" if SETTINGS[key] else "🔴 DISABLED"
        lines.append(f"{label}  —  <b>{status}</b>")

    lines.extend([
        "",
        f"<b>MASTER SYSTEM:</b> {'🟢 ON' if master_on else '🔴 OFF'}",
        "",
        "<i>Select a module below to change its state.</i>",
        "<b>━━━━━━━━━━━━━━━━━━━━</b>",
    ])
    return "\n".join(lines)


def is_owner(update):
    user = update.effective_user
    return bool(user and user.id == OWNER_ID)


async def control_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return

    await update.effective_message.reply_text(
        status_text(),
        parse_mode=ParseMode.HTML,
        reply_markup=control_keyboard()
    )


async def control_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return

    if not query.from_user or query.from_user.id != OWNER_ID:
        await query.answer("⛔ You are not authorized.", show_alert=True)
        return

    data = query.data or ""

    if data.startswith("toggle:"):
        key = data.split(":", 1)[1]
        if key not in DEFAULT_SETTINGS:
            await query.answer("Unknown setting.", show_alert=True)
            return
        SETTINGS[key] = not SETTINGS[key]
        saved = save_settings()
        await query.answer(
            "Setting updated." if saved else "Updated, but saving failed."
        )

    elif data == "status":
        await query.answer("Current settings")

    elif data == "reset":
        SETTINGS.update(DEFAULT_SETTINGS)
        saved = save_settings()
        await query.answer(
            "All settings reset to default." if saved else "Reset, but saving failed.",
            show_alert=True
        )
    else:
        await query.answer()
        return

    try:
        await query.edit_message_text(
            status_text(),
            parse_mode=ParseMode.HTML,
            reply_markup=control_keyboard()
        )
    except Exception:
        logger.exception("Could not refresh control panel message.")


# ==================================================
# 4. RENDER HEALTH SERVER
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
    server = ThreadingHTTPServer(("0.0.0.0", PORT), HealthHandler)

    threading.Thread(
        target=server.serve_forever,
        daemon=True
    ).start()

    logger.info("Health server started.")


# ==================================================
# 5. SELL REPLIES
# ==================================================

SELL_REPLIES = [
    "Dear, please try rebinding your UPI tool to resolve the selling issue.",
    "Please relink your UPI tool and try selling again.",
    "Dear, try changing your UPI ID or primary bank account.",
    "Please rebind your UPI tool and check whether selling works.",
    "Try relinking your UPI tool for a smoother selling experience."
]


# ==================================================
# 6. WITHDRAW REPLIES
# ==================================================

WITHDRAW_REPLIES = [
    "Dear, please check your linked bank account and try again.",
    "Please verify your withdrawal details and check the order status.",
    "Dear, your withdrawal issue may require some time. Please check again shortly.",
    "Please make sure your bank details are correctly linked.",
    "Kindly check your withdrawal status before submitting another request."
]


# ==================================================
# 7. PAYING REPLIES - 55 VARIATIONS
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
# 8. KEYWORD DETECTION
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
        re.search(pattern, message, re.IGNORECASE)
        for pattern in patterns
    )


def get_normal_reply_category(text):
    message = text.lower().strip()

    is_sell = matches_patterns(message, SELL_PATTERNS)
    is_withdraw = matches_patterns(message, WITHDRAW_PATTERNS)
    is_paying = matches_patterns(message, PAYING_PATTERNS)

    if is_paying:
        return "PAYING"

    if is_sell and is_withdraw:
        return "BOTH"

    if is_withdraw:
        return "WITHDRAW"

    if is_sell:
        return "SELL"

    return None


# ==================================================
# 9. ADMIN / OWNER PROTECTION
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

        return user.id in admin_ids

    except Exception:
        logger.exception("Admin verification failed.")
        return True


# ==================================================
# 10. UID & ORDER NUMBER DETECTION
# ==================================================

UID_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z0-9]{8}(?![A-Za-z0-9])"
)

ORDER_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z0-9]{24}(?![A-Za-z0-9])"
)


def valid_identifier(value):
    return (
        value.isalnum()
        and any(c.isdigit() for c in value)
        and any(c.islower() for c in value)
        and any(c.isupper() for c in value)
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

    uid = ", ".join(uids) if uids else "Not Found"
    order = ", ".join(orders) if orders else "Not Found"

    return uid, order


# ==================================================
# 11. IMAGE PREPROCESSING - INDIVIDUAL SCREENSHOTS
# ==================================================

def prepare_ocr_images(image_bytes):
    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    images = []

    original = io.BytesIO()
    image.save(original, format="JPEG", quality=95)
    images.append(original.getvalue())

    width, height = image.size

    enhanced = ImageOps.grayscale(image)
    enhanced = ImageOps.autocontrast(enhanced)
    enhanced = ImageEnhance.Contrast(enhanced).enhance(2.0)
    enhanced = ImageEnhance.Sharpness(enhanced).enhance(2.0)
    enhanced = enhanced.resize(
        (width * 2, height * 2),
        Image.Resampling.LANCZOS
    )

    enhanced_buffer = io.BytesIO()
    enhanced.save(enhanced_buffer, format="JPEG", quality=98)
    images.append(enhanced_buffer.getvalue())

    cropped = image.crop((
        int(width * 0.05),
        int(height * 0.12),
        int(width * 0.95),
        int(height * 0.55)
    ))

    cropped = ImageOps.grayscale(cropped)
    cropped = ImageOps.autocontrast(cropped)
    cropped = cropped.resize(
        (cropped.width * 4, cropped.height * 4),
        Image.Resampling.LANCZOS
    )
    cropped = ImageEnhance.Contrast(cropped).enhance(2.2)
    cropped = cropped.filter(ImageFilter.SHARPEN)

    crop_buffer = io.BytesIO()
    cropped.save(crop_buffer, format="JPEG", quality=98)
    images.append(crop_buffer.getvalue())

    return images


# ==================================================
# 12. OCR.SPACE API
# ==================================================

def ocr_single_image(image_bytes):
    response = requests.post(
        OCR_API_URL,
        data={
            "apikey": OCR_API_KEY,
            "language": "eng",
            "isOverlayRequired": False,
            "OCREngine": 2,
            "scale": True,
            "isTable": True,
        },
        files={
            "file": ("screenshot.jpg", image_bytes, "image/jpeg")
        },
        timeout=60
    )

    response.raise_for_status()
    result = response.json()

    if result.get("IsErroredOnProcessing"):
        raise ValueError(str(result.get("ErrorMessage")))

    parsed = result.get("ParsedResults", [])

    if not parsed:
        return ""

    return "\n".join(
        item.get("ParsedText", "")
        for item in parsed
    )


# ==================================================
# 13. FULL SCREENSHOT OCR
# ==================================================

def run_ocr(image_bytes):
    if not OCR_API_KEY:
        raise ValueError("OCR_API_KEY is missing.")

    images = prepare_ocr_images(image_bytes)
    all_text = []

    for index, prepared_image in enumerate(images):
        try:
            text = ocr_single_image(prepared_image)

            if text:
                all_text.append(text)

            logger.info("Full OCR method %s completed.", index + 1)

        except Exception:
            logger.exception("Full OCR method %s failed.", index + 1)

    combined = "\n".join(all_text)
    logger.info("Full OCR text: %s", combined[:3000])
    return combined


# ==================================================
# 14. BUY RECORD TOP ORDER OCR
# ==================================================

def run_top_order_ocr(image_bytes):
    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    width, height = image.size

    crop = image.crop((
        int(width * 0.03),
        int(height * 0.22),
        int(width * 0.97),
        int(height * 0.47)
    ))

    crop = ImageOps.grayscale(crop)
    crop = ImageOps.autocontrast(crop)
    crop = crop.resize(
        (crop.width * 4, crop.height * 4),
        Image.Resampling.LANCZOS
    )
    crop = ImageEnhance.Contrast(crop).enhance(2.2)
    crop = crop.filter(ImageFilter.SHARPEN)

    buffer = io.BytesIO()
    crop.save(buffer, format="JPEG", quality=98)

    return ocr_single_image(buffer.getvalue())


# ==================================================
# 15. BUY RECORD TOP STATUS DETECTION
# ==================================================

def extract_top_order_status(text):
    if not text:
        return None

    match = re.search(
        r"\b(failure|failed|paying|success)\b",
        text,
        re.IGNORECASE
    )

    if not match:
        return None

    status = match.group(1).lower()

    if status == "failed":
        return "FAILURE"

    return status.upper()


# ==================================================
# 16. AMOUNT EXTRACTION
# ==================================================

def clean_amount(value):
    value = value.replace(",", "").strip()
    value = value.replace("O", "0")
    value = value.replace("o", "0")

    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", value):
        return None

    try:
        number = float(value)

        if number <= 0 or number > 100000000:
            return None

        if number.is_integer():
            return str(int(number))

        return f"{number:.2f}".rstrip("0").rstrip(".")

    except ValueError:
        return None


def extract_amount(text):
    if not text:
        return None

    lines = [
        re.sub(r"\s+", " ", line).strip()
        for line in text.splitlines()
        if line.strip()
    ]

    for index, line in enumerate(lines):
        if not re.search(r"\bamount\b", line, re.IGNORECASE):
            continue

        nearby = line

        if index + 1 < len(lines):
            nearby += " " + lines[index + 1]

        nearby = re.split(
            r"\b(reward|receive|received|payment method|created time)\b",
            nearby,
            flags=re.IGNORECASE
        )[0]

        match = re.search(
            r"\bamount\b.{0,60}?(?:₹|rs\.?|inr)?\s*([0-9][0-9,]*(?:\.\d{1,2})?)",
            nearby,
            re.IGNORECASE
        )

        if match:
            amount = clean_amount(match.group(1))

            if amount:
                logger.info(
                    "Amount extracted from Amount label: %s",
                    amount
                )
                return amount

        if index + 1 < len(lines):
            match = re.search(
                r"(?:₹|rs\.?|inr)?\s*([0-9][0-9,]*(?:\.\d{1,2})?)",
                lines[index + 1],
                re.IGNORECASE
            )

            if match:
                amount = clean_amount(match.group(1))

                if amount:
                    return amount

    currency_pattern = re.compile(
        r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]*(?:\.\d{1,2})?)",
        re.IGNORECASE
    )

    for match in currency_pattern.finditer(text):
        amount = clean_amount(match.group(1))

        if amount:
            return amount

    logger.warning("Amount could not be confidently extracted.")
    return None


# ==================================================
# 17. PENDING FAILURE CASES
# ==================================================

PENDING_FAILURES = {}


# ==================================================
# 18. FAILURE SCREENSHOT HANDLER
# ==================================================

async def handle_failure_screenshot(update, context):
    message = update.effective_message

    if not message or not message.photo:
        return

    chat = update.effective_chat

    if not chat or chat.id == WORKING_GROUP_ID:
        return

    if chat.type not in ("group", "supergroup"):
        return

    # Continue OCR if either screenshot module is enabled.
    # BUY RECORD has its own independent toggle.
    if not feature_enabled("failure_ocr") and not feature_enabled("buy_record"):
        return

    if await is_admin_or_owner(update, context):
        return

    caption_text = message.caption or ""
    caption_category = get_normal_reply_category(caption_text)

    has_failure_keyword = bool(
        re.search(
            r"\b(failure|failed|fail)\b",
            caption_text,
            re.IGNORECASE
        )
    )

    # Normal SELL / WITHDRAW / PAYING captions are handled
    # by the normal message handler, not by screenshot OCR.
    if caption_category and not has_failure_keyword:
        logger.info(
            "Photo caption matched %s; skipping failure OCR.",
            caption_category
        )
        return

    user = update.effective_user

    if not user:
        return

    try:
        photo = message.photo[-1]
        telegram_file = await context.bot.get_file(photo.file_id)
        image_bytes = bytes(
            await telegram_file.download_as_bytearray()
        )

    except Exception:
        logger.exception("Screenshot download failed.")
        return

    try:
        ocr_text = await asyncio.to_thread(run_ocr, image_bytes)

    except Exception:
        logger.exception("Full screenshot OCR failed.")
        await message.reply_text(
            "Screenshot reading failed. Please try again."
        )
        return

    combined_text = caption_text + "\n" + ocr_text

    is_buy_record = bool(
        re.search(r"buy\s*record", ocr_text, re.IGNORECASE)
    )

    # --------------------------------------------------
    # BUY RECORD LIST LOGIC
    # --------------------------------------------------

    if is_buy_record:
        if not feature_enabled("buy_record"):
            logger.info("BUY RECORD detection is OFF; screenshot ignored.")
            return

        logger.info("Buy Record screenshot detected.")

        try:
            top_text = await asyncio.to_thread(
                run_top_order_ocr,
                image_bytes
            )

        except Exception:
            logger.exception("Top order OCR failed.")
            await message.reply_text(
                "Unable to read the top order. Please send a clearer screenshot."
            )
            return

        logger.info("Top order OCR text: %s", top_text[:2000])

        top_status = extract_top_order_status(top_text)
        logger.info("BUY RECORD TOP STATUS: %s", top_status)

        if top_status != "FAILURE":
            return

        amount = extract_amount(top_text)

        if amount is None:
            await message.reply_text(
                "Unable to read the top order amount. "
                "Please send a clearer screenshot."
            )
            return

        uid, _ = extract_identifiers(combined_text)

        if uid == "Not Found":
            await message.reply_text(
                "Please Share Your 98pay Uid With Failure Screenshot."
            )
            return

        order_number = "Not Required"

    # --------------------------------------------------
    # INDIVIDUAL FAILURE SCREENSHOT LOGIC
    # --------------------------------------------------

    else:
        if not feature_enabled("failure_ocr"):
            logger.info("Individual FAILURE OCR is OFF; screenshot ignored.")
            return

        if not re.search(
            r"\b(failure|failed|fail)\b",
            combined_text,
            re.IGNORECASE
        ):
            return

        uid, order_number = extract_identifiers(combined_text)

        if uid == "Not Found" and order_number == "Not Found":
            await message.reply_text(
                "Please Share Your 98pay Uid Or 98pay Order Number With Failure Screenshot."
            )
            return

        amount = extract_amount(ocr_text)

        if amount is None:
            await message.reply_text(
                "Dear, we could not clearly read the transaction amount. "
                "Please send a clearer Failure screenshot."
            )
            return

    # --------------------------------------------------
    # FORWARD FAILURE TO WORKING GROUP
    # --------------------------------------------------

    if is_buy_record:
        caption = (
            "<b>KINDLY CHECK THIS</b>\n\n"
            f"UID: <code>{html.escape(uid)}</code>\n"
            "STATUS: FAILURE\n"
            f"AMOUNT: ₹{html.escape(amount)}\n\n"
            "● Paid But Not Received."
        )

    else:
        caption = (
            "<b>KINDLY CHECK THIS</b>\n\n"
            f"UID: <code>{html.escape(uid)}</code>\n"
            f"ORDER NUMBER: <code>{html.escape(order_number)}</code>\n"
            "STATUS: FAILURE\n"
            f"AMOUNT: ₹{html.escape(amount)}\n\n"
            "● Paid But Not Received."
        )

    try:
        forwarded = await context.bot.send_photo(
            chat_id=WORKING_GROUP_ID,
            photo=photo.file_id,
            caption=caption,
            parse_mode=ParseMode.HTML
        )

        PENDING_FAILURES[forwarded.message_id] = {
            "source_chat_id": chat.id,
            "source_user_id": user.id,
            "source_message_id": message.message_id,
            "uid": uid,
            "order_number": order_number,
            "amount": amount,
        }

        acknowledgement = (
            "Don't worry, your order will be under checking. "
            "It may take 1–2 hours. Don't panic.\n\n"
            "Thanks for your patience 🙏\n\n"
            "● 98Pay Team"
        )

        await message.reply_text(acknowledgement)

        logger.info(
            "FAILURE forwarded successfully. UID=%s AMOUNT=%s BUY_RECORD=%s",
            uid,
            amount,
            is_buy_record
        )

    except Exception:
        logger.exception("Failure forwarding failed.")


# ==================================================
# 19. WORKING GROUP STAFF REPLY
# ==================================================

async def handle_staff_reply(update, context):
    message = update.effective_message

    if not message or not message.reply_to_message:
        return

    if update.effective_chat.id != WORKING_GROUP_ID:
        return

    if not feature_enabled("staff_forward"):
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

    user_id = case["source_user_id"]
    mention = f'<a href="tg://user?id={user_id}">Original User</a>'

    result_message = (
        "YOUR FAILURE PAYING CHECKED\n\n"
        f"UID: {html.escape(case['uid'])}\n"
        f"AMOUNT: ₹{html.escape(case['amount'])}\n"
        "STATUS: FAILURE\n"
        f"TECH TEAM REPLY: {html.escape(tech_reply)}\n\n"
        "● 98pay support\n\n"
        f"{mention}"
    )

    try:
        await context.bot.send_message(
            chat_id=case["source_chat_id"],
            text=result_message,
            parse_mode=ParseMode.HTML,
            reply_to_message_id=case["source_message_id"]
        )

        PENDING_FAILURES.pop(replied_message_id, None)
        logger.info("Staff reply delivered to original group.")

    except Exception:
        logger.exception("Could not deliver staff reply.")


# ==================================================
# 20. NORMAL TEXT + PHOTO CAPTION HANDLER
# ==================================================

async def handle_message(update, context):
    message_obj = update.effective_message

    if not message_obj:
        return

    if update.effective_user and update.effective_user.is_bot:
        return

    chat = update.effective_chat

    if not chat or chat.id == WORKING_GROUP_ID:
        return

    if await is_admin_or_owner(update, context):
        return

    message_text = (
        message_obj.text
        or message_obj.caption
        or ""
    ).strip()

    # Photo without caption/text is ignored.
    if not message_text:
        return

    category = get_normal_reply_category(message_text)

    if category == "PAYING":
        if not feature_enabled("paying"):
            return

        reply = random.choice(PAYING_REPLIES)

    elif category == "BOTH":
        sell_on = feature_enabled("sell")
        withdraw_on = feature_enabled("withdraw")

        if sell_on and withdraw_on:
            reply = (
                "Dear, please tell us whether your issue is related "
                "to selling or withdrawal so we can guide you correctly."
            )
        elif sell_on:
            reply = random.choice(SELL_REPLIES)
        elif withdraw_on:
            reply = random.choice(WITHDRAW_REPLIES)
        else:
            return

    elif category == "WITHDRAW":
        if not feature_enabled("withdraw"):
            return

        reply = random.choice(WITHDRAW_REPLIES)

    elif category == "SELL":
        if not feature_enabled("sell"):
            return

        reply = random.choice(SELL_REPLIES)

    else:
        return

    try:
        await message_obj.reply_text(reply)
        logger.info("Normal %s reply sent successfully.", category)

    except Exception:
        logger.exception("Normal message reply failed.")


# ==================================================
# 21. BOT START
# ==================================================

def main():
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN environment variable is missing.")

    if not OCR_API_KEY:
        raise ValueError("OCR_API_KEY environment variable is missing.")

    start_health_server()

    app = Application.builder().token(BOT_TOKEN).build()

    # Owner-only control panel.
    app.add_handler(
        CommandHandler("control", control_command),
        group=0
    )

    app.add_handler(
        CallbackQueryHandler(
            control_callback,
            pattern=r"^(toggle:(master|sell|withdraw|paying|failure_ocr|buy_record|staff_forward)|status|reset)$"
        ),
        group=0
    )

    # Working Group staff replies.
    app.add_handler(
        MessageHandler(
            filters.Chat(WORKING_GROUP_ID)
            & filters.REPLY
            & ~filters.COMMAND,
            handle_staff_reply
        ),
        group=1
    )

    # All photo screenshots.
    app.add_handler(
        MessageHandler(
            filters.PHOTO,
            handle_failure_screenshot
        ),
        group=2
    )

    # Normal text messages AND photo captions.
    app.add_handler(
        MessageHandler(
            (filters.TEXT & ~filters.COMMAND)
            | (filters.PHOTO & filters.CAPTION),
            handle_message
        ),
        group=3
    )

    logger.info("98Pay Bot started successfully.")
    app.run_polling(drop_pending_updates=False)


if __name__ == "__main__":
    main()
