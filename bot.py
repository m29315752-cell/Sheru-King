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
import time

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

DEFAULT_SETTINGS = {"master": True, "promo_chat_id": None}
PROMO_INTERVAL_SECONDS = 300
PROMO_URL = "https://page.98pay.in/land/index.html?st=invite&inviteCode=amNCVqPV&sst=team"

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
            if isinstance(saved, dict) and isinstance(saved.get("master"), bool):
                settings["master"] = saved["master"]
            if isinstance(saved, dict):
                promo_chat_id = saved.get("promo_chat_id")
                if isinstance(promo_chat_id, int):
                    settings["promo_chat_id"] = promo_chat_id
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


def feature_enabled(name=None):
    return SETTINGS.get("master", True)


# ==================================================
# 3. OWNER-ONLY SINGLE-BUTTON CONTROL PANEL
# ==================================================

def is_owner(update):
    user = update.effective_user
    return bool(user and user.id == OWNER_ID)


def control_keyboard():
    if SETTINGS["master"]:
        text = "🟢 BOT ONLINE  •  TAP TO TURN OFF"
    else:
        text = "🔴 BOT OFFLINE  •  TAP TO TURN ON"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(text, callback_data="toggle:master")]
    ])


def status_text():
    if SETTINGS["master"]:
        state = "🟢 <b>ALL SYSTEMS ONLINE</b>"
        instruction = "Tap below to pause the complete bot."
    else:
        state = "🔴 <b>BOT IS PAUSED</b>"
        instruction = "Tap below to activate all bot features."
    return "\n".join([
        "<b>━━━━━━━━━━━━━━━━━━━━</b>",
        "👑 <b>SHERU-KING</b>",
        "<b>MASTER CONTROL</b>",
        "<i>98Pay • Owner Access</i>",
        "<b>━━━━━━━━━━━━━━━━━━━━</b>",
        "",
        f"<b>SYSTEM STATUS:</b> {state}",
        "<b>CONTROL:</b> One-tap ON / OFF",
        "",
        f"<i>{instruction}</i>",
        "<b>━━━━━━━━━━━━━━━━━━━━</b>",
    ])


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
        await query.answer("⛔ Owner access only.", show_alert=True)
        return
    if query.data != "toggle:master":
        await query.answer("Unknown control.", show_alert=True)
        return

    SETTINGS["master"] = not SETTINGS["master"]
    saved = save_settings()

    popup = (
        "🟢 SHERU-KING ACTIVATED\nAll bot features are ON."
        if SETTINGS["master"]
        else "🔴 SHERU-KING PAUSED\nAll automatic bot features are OFF."
    )
    if not saved:
        popup += "\nWarning: setting could not be saved."

    await query.answer(popup, show_alert=True)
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
    threading.Thread(target=server.serve_forever, daemon=True).start()
    logger.info("Health server started on port %s.", PORT)


# ==================================================
# 5. SELL / WITHDRAW / PAYING REPLIES
# ==================================================

SELL_REPLIES = [
    "Dear, please try rebinding your UPI tool to resolve the selling issue.",
    "Please relink your UPI tool and try selling again.",
    "Dear, try changing your UPI ID or primary bank account.",
    "Please rebind your UPI tool and check whether selling works.",
    "Try relinking your UPI tool for a smoother selling experience."
]

WITHDRAW_REPLIES = [
    "Dear, please check your linked bank account and try again.",
    "Please verify your withdrawal details and check the order status.",
    "Dear, your withdrawal issue may require some time. Please check again shortly.",
    "Please make sure your bank details are correctly linked.",
    "Kindly check your withdrawal status before submitting another request."
]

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
# 6. KEYWORD DETECTION
# ==================================================

SELL_PATTERNS = [
    r"\bsell\b", r"\bselling\b", r"\bsell\s*problem\b",
    r"\bsell\s*issue\b", r"\bsell\s*not\s*working\b",
    r"\bbechna\b", r"\bbuy\s*sell\b", r"\bupi\s*problem\b",
    r"\brebind\b", r"\brelink\b",
]

WITHDRAW_PATTERNS = [
    r"\bwithdraw\b", r"\bwithdrawal\b", r"\bwithdraw\s*problem\b",
    r"\bwithdraw\s*issue\b", r"\bcashout\b",
    r"\bwithdraw\s*pending\b", r"\bpaisa\s*nahi\s*mila\b",
]

PAYING_PATTERNS = [
    r"\bpaying\b", r"\bpayment\s+processing\b",
    r"\bprocessing\s+payment\b", r"\bpaying\s+status\b",
    r"\bpayment\s+pending\b",
]


def matches_patterns(message, patterns):
    return any(re.search(pattern, message, re.IGNORECASE) for pattern in patterns)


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
# 7. ADMIN PROTECTION FOR NORMAL AUTO-REPLIES
# ==================================================

async def is_admin_or_owner(update, context):
    chat = update.effective_chat
    user = update.effective_user
    message = update.effective_message

    if not chat or not user or chat.type not in ("group", "supergroup"):
        return False
    if message and message.sender_chat:
        return True

    try:
        administrators = await context.bot.get_chat_administrators(chat_id=chat.id)
        admin_ids = {admin.user.id for admin in administrators}
        return user.id in admin_ids
    except Exception:
        logger.exception("Admin verification failed; ignoring normal auto-reply.")
        return True


# ==================================================
# 8. UID & ORDER NUMBER DETECTION
# ==================================================

UID_PATTERN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{8}(?![A-Za-z0-9])")
ORDER_PATTERN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{24}(?![A-Za-z0-9])")


def valid_identifier(value):
    """Identifiers must have exact length at call-site and contain a letter."""
    return bool(value and value.isascii() and value.isalnum() and any(c.isalpha() for c in value))


def _clean_ocr_identifier(raw, expected_length):
    """Join OCR line-wrap spaces/hyphens, but never guess missing characters."""
    if not raw:
        return None
    candidate = re.sub(r"[\s\u00a0]+", "", raw)
    # A dash may be an OCR separator inside a copied ID, not part of the ID.
    candidate = candidate.replace("-", "")
    candidate = re.sub(r"[^A-Za-z0-9]", "", candidate)
    if len(candidate) != expected_length or not valid_identifier(candidate):
        return None
    return candidate


def extract_identifiers(text):
    """Label-first extraction. Order fields are removed before UID scanning.

    Supports OCR variants such as 'Oder no', 'Order id-', 'Uid: Id-XXXXXXX',
    line-wrapped IDs, and labels with punctuation. It deliberately does not
    infer an ID from an arbitrary 8/24-character substring.
    """
    if not text:
        return "Not Found", "Not Found"

    normalized = (text or "").replace("\u00a0", " ")
    normalized = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", normalized)

    # Order label variants: Order No/Number/ID, OCR's common 'Oder' typo,
    # and compact spellings such as OrderNo.
    order_label = re.compile(
        r"(?i)(?<![A-Za-z0-9])(?:order|oder|ord(?:er)?)[\s._-]*"
        r"(?:no\.?|number|num|id)(?=\s|[:=,#-]|$)\s*[:=,#-]*\s*"
        r"((?:[A-Za-z0-9][\s\-]*){20,24})"
    )
    order_values = []
    order_spans = []
    for match in order_label.finditer(normalized):
        raw = match.group(1)
        # Stop at a new field label or sentence boundary; preserve only ID chars.
        raw = re.split(
            r"(?i)\b(?:uid|user\s*id|amount|payment|status|failure|failed|success|reward|receive|created\s*time|oder|order)\b",
            raw
        )[0]
        value = _clean_ocr_identifier(raw, 24)
        if value and value not in order_values:
            order_values.append(value)
            order_spans.append(match.span())

    # Remove recognized order fields so their first 8 chars cannot be UID.
    uid_source = list(normalized)
    for a, b in order_spans:
        uid_source[a:b] = " " * (b - a)
    uid_source = "".join(uid_source)

    uid_label = re.compile(
        r"(?i)(?<![A-Za-z0-9])(?:98\s*pay\s*)?(?:uid|user\s*id)\b"
        r"\s*[:=,#-]*\s*(?:id\s*[-:#]?\s*)?"
        r"((?:[A-Za-z0-9][\s\-]*){6,12})"
    )
    uid_values = []
    for match in uid_label.finditer(uid_source):
        raw = re.split(
            r"(?i)\b(?:order|oder|amount|payment|status|failure|failed|success|reward|receive|created\s*time)\b",
            match.group(1)
        )[0]
        value = _clean_ocr_identifier(raw, 8)
        if value and value not in uid_values:
            uid_values.append(value)

    # Support explicit standalone 'ID: XXXXXXXX' only when not part of an
    # Order ID label. This handles messages like 'Id-Rm50EuCc'.
    generic_id = re.compile(
        r"(?i)(?<![A-Za-z0-9])ID\s*[:=#-]\s*((?:[A-Za-z0-9][\s\-]*){6,12})"
    )
    for match in generic_id.finditer(uid_source):
        raw = re.split(r"(?i)\b(?:order|amount|status|failure|failed|success)\b", match.group(1))[0]
        value = _clean_ocr_identifier(raw, 8)
        if value and value not in uid_values:
            uid_values.append(value)

    return (
        ", ".join(uid_values) if uid_values else "Not Found",
        ", ".join(order_values) if order_values else "Not Found"
    )


# Keep recent, explicitly labelled UID/Order messages so the screenshot
# and the user's separate ID messages can be sent together to the work group.
RECENT_ID_MESSAGES = {}
ID_MESSAGE_WINDOW_SECONDS = 600


def remember_id_message(message, chat, user):
    if not message or not chat or not user:
        return
    text = (message.text or message.caption or "").strip()
    if not text:
        return
    uid, order = extract_identifiers(text)
    if uid == "Not Found" and order == "Not Found":
        return

    key = f"{chat.id}:{user.id}"
    now = time.time()
    old_items = RECENT_ID_MESSAGES.get(key, [])
    old_items = [
        item for item in old_items
        if now - item["timestamp"] <= ID_MESSAGE_WINDOW_SECONDS
    ]
    old_items.append({
        "message_id": message.message_id,
        "text": text,
        "timestamp": now,
        "uid": uid,
        "order_number": order,
    })
    RECENT_ID_MESSAGES[key] = old_items[-10:]


def get_recent_id_context(chat_id, user_id):
    key = f"{chat_id}:{user_id}"
    now = time.time()
    items = [
        item for item in RECENT_ID_MESSAGES.get(key, [])
        if now - item["timestamp"] <= ID_MESSAGE_WINDOW_SECONDS
    ]
    RECENT_ID_MESSAGES[key] = items
    return items


# ==================================================
# 9. IMAGE PREPROCESSING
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
    enhanced = enhanced.resize((width * 2, height * 2), Image.Resampling.LANCZOS)
    enhanced_buffer = io.BytesIO()
    enhanced.save(enhanced_buffer, format="JPEG", quality=98)
    images.append(enhanced_buffer.getvalue())

    cropped = image.crop((
        int(width * 0.05), int(height * 0.12),
        int(width * 0.95), int(height * 0.55)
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
# 10. OCR.SPACE API
# ==================================================

def ocr_single_image(image_bytes):
    if not OCR_API_KEY:
        raise RuntimeError("OCR_API_KEY environment variable is missing.")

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
        files={"file": ("screenshot.jpg", image_bytes, "image/jpeg")},
        timeout=60
    )
    response.raise_for_status()
    result = response.json()

    if result.get("IsErroredOnProcessing"):
        raise RuntimeError(str(result.get("ErrorMessage")))

    parsed = result.get("ParsedResults", [])
    if not parsed:
        error = result.get("ErrorMessage") or result.get("OCRExitCode")
        raise RuntimeError(f"OCR returned no parsed text. Details: {error}")

    return "\n".join(item.get("ParsedText", "") for item in parsed).strip()


def run_ocr(image_bytes):
    """Run OCR on the full image and targeted detail crops; combine results."""
    if not OCR_API_KEY:
        raise RuntimeError("OCR_API_KEY is missing.")

    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    width, height = image.size
    variants = prepare_ocr_images(image_bytes)

    # Add two crops aimed at the transaction details where Order No and Amount
    # usually appear. Keep the full-image passes as well for captions/status.
    for box in (
        (0, int(height * 0.12), width, int(height * 0.68)),
        (0, int(height * 0.18), width, int(height * 0.52)),
    ):
        crop = image.crop(box)
        crop = ImageOps.grayscale(crop)
        crop = ImageOps.autocontrast(crop)
        crop = crop.resize((crop.width * 3, crop.height * 3), Image.Resampling.LANCZOS)
        crop = ImageEnhance.Contrast(crop).enhance(2.4)
        crop = crop.filter(ImageFilter.SHARPEN)
        buf = io.BytesIO()
        crop.save(buf, format="JPEG", quality=98)
        variants.append(buf.getvalue())

    all_text = []
    for index, prepared_image in enumerate(variants, start=1):
        try:
            text = ocr_single_image(prepared_image)
            if text:
                all_text.append(text)
            logger.info("OCR pass %s/%s completed.", index, len(variants))
        except Exception as exc:
            logger.warning("OCR pass %s failed: %s", index, exc)

    combined = "\n--- OCR PASS ---\n".join(all_text).strip()
    logger.info("Combined OCR extracted %s characters from %s successful passes.", len(combined), len(all_text))
    if not combined:
        raise RuntimeError("All OCR attempts failed or returned empty text. Check OCR_API_KEY/quota/network.")
    return combined


# ==================================================
# 11. BUY RECORD TOP ORDER OCR
# ==================================================

def run_top_order_ocr(image_bytes):
    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    width, height = image.size
    crop = image.crop((
        int(width * 0.03), int(height * 0.22),
        int(width * 0.97), int(height * 0.47)
    ))
    crop = ImageOps.grayscale(crop)
    crop = ImageOps.autocontrast(crop)
    crop = crop.resize((crop.width * 4, crop.height * 4), Image.Resampling.LANCZOS)
    crop = ImageEnhance.Contrast(crop).enhance(2.2)
    crop = crop.filter(ImageFilter.SHARPEN)
    buffer = io.BytesIO()
    crop.save(buffer, format="JPEG", quality=98)
    return ocr_single_image(buffer.getvalue())


def extract_top_order_status(text):
    if not text:
        return None
    match = re.search(r"\b(failure|failed|paying|success)\b", text, re.IGNORECASE)
    if not match:
        return None
    status = match.group(1).lower()
    return "FAILURE" if status == "failed" else status.upper()


# ==================================================
# 12. AMOUNT EXTRACTION
# ==================================================

def clean_amount(value):
    value = value.replace(",", "").strip().replace("O", "0").replace("o", "0")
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
        for line in text.splitlines() if line.strip()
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
                logger.info("Amount extracted from Amount label: %s", amount)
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
# 13. PENDING FAILURE CASES
# ==================================================

PENDING_FAILURES_FILE = Path(os.getenv("PENDING_FAILURES_FILE", "pending_failures.json"))
MODERATION_FILE = Path(os.getenv("MODERATION_FILE", "moderation_warnings.json"))


def load_pending_failures():
    try:
        if PENDING_FAILURES_FILE.exists():
            with PENDING_FAILURES_FILE.open("r", encoding="utf-8") as file:
                data = json.load(file)
            if isinstance(data, dict):
                return data
    except Exception:
        logger.exception("Could not load saved FAILURE reply mappings.")
    return {}


def save_pending_failures():
    try:
        PENDING_FAILURES_FILE.parent.mkdir(parents=True, exist_ok=True)
        temp_path = PENDING_FAILURES_FILE.with_suffix(".tmp")
        with temp_path.open("w", encoding="utf-8") as file:
            json.dump(PENDING_FAILURES, file, ensure_ascii=False, indent=2)
        temp_path.replace(PENDING_FAILURES_FILE)
        return True
    except Exception:
        logger.exception("Could not save FAILURE reply mappings.")
        return False


PENDING_FAILURES = load_pending_failures()


# ==================================================
# 14. FAILURE + BUY RECORD SCREENSHOT HANDLER
# ==================================================

# Telegram sends each photo in an album as a separate update. Buffer those
# updates briefly and process the album once to avoid duplicate replies.
ALBUM_BUFFERS = {}
ALBUM_PROCESSING_DELAY = 1.8


async def handle_failure_screenshot(update, context):
    message = update.effective_message
    chat = update.effective_chat

    if not message or not chat or not message.photo:
        return

    media_group_id = message.media_group_id
    if not media_group_id:
        await process_failure_screenshot(update, context, [message])
        return

    key = f"{chat.id}:{media_group_id}"
    buffer = ALBUM_BUFFERS.setdefault(key, {
        "update": update,
        "messages": [],
        "task": None,
    })

    # Avoid duplicate insertion if Telegram update delivery is retried.
    if not any(item.message_id == message.message_id for item in buffer["messages"]):
        buffer["messages"].append(message)

    if buffer["task"] is None:
        async def process_after_album_arrives():
            await asyncio.sleep(ALBUM_PROCESSING_DELAY)
            ready = ALBUM_BUFFERS.pop(key, None)
            if not ready:
                return
            ordered_messages = sorted(
                ready["messages"],
                key=lambda item: item.message_id
            )
            await process_failure_screenshot(
                ready["update"],
                context,
                ordered_messages
            )

        buffer["task"] = asyncio.create_task(process_after_album_arrives())


async def process_failure_screenshot(update, context, album_messages=None):
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    album_messages = album_messages or ([message] if message else [])

    if not message or not message.photo or not chat:
        return
    if chat.id == WORKING_GROUP_ID:
        return
    if chat.type not in ("group", "supergroup"):
        return
    if not feature_enabled():
        logger.info("Screenshot ignored because MASTER BOT is OFF.")
        return
    if user and user.is_bot:
        return

    # IMPORTANT FIX:
    # Do not reject screenshots from group admins/owner.
    # Admin protection remains enabled for normal text auto-replies.
    caption_text = message.caption or ""
    caption_category = get_normal_reply_category(caption_text)
    has_failure_keyword = bool(re.search(
        r"\b(failure|failed|fail)\b", caption_text, re.IGNORECASE
    ))

    if caption_category and not has_failure_keyword:
        logger.info("Photo caption matched %s; normal caption handler will process it.", caption_category)
        return

    if not user:
        logger.warning("Photo update has no effective user; cannot track original sender.")
        await message.reply_text(
            "I couldn't identify the sender of this screenshot. Please resend it."
        )
        return

    try:
        photo = message.photo[-1]
        telegram_file = await context.bot.get_file(photo.file_id)
        image_bytes = bytes(await telegram_file.download_as_bytearray())
        logger.info(
            "Screenshot downloaded. chat_id=%s user_id=%s message_id=%s size=%s",
            chat.id, user.id, message.message_id, len(image_bytes)
        )
    except Exception:
        logger.exception("Screenshot download failed.")
        await message.reply_text(
            "Screenshot download failed. Please resend the image."
        )
        return

    try:
        ocr_text = await asyncio.to_thread(run_ocr, image_bytes)
    except Exception:
        logger.exception("Screenshot OCR failed.")
        await message.reply_text(
            "Screenshot reading failed. Please try a clearer image or try again later."
        )
        return

    recent_id_messages = get_recent_id_context(chat.id, user.id)
    recent_id_text = "\n".join(item["text"] for item in recent_id_messages)
    # Parse each source independently as well as together. This prevents an
    # OCR line break or adjacent label from merging UID and Order Number.
    combined_text = caption_text + "\n" + recent_id_text + "\n" + ocr_text
    parsed_sources = [extract_identifiers(source) for source in (caption_text, recent_id_text, ocr_text, combined_text)]
    uid_candidates = []
    order_candidates = []
    for found_uid, found_order in parsed_sources:
        if found_uid != "Not Found":
            uid_candidates.extend(x.strip() for x in found_uid.split(",") if x.strip())
        if found_order != "Not Found":
            order_candidates.extend(x.strip() for x in found_order.split(",") if x.strip())
    uid_candidates = list(dict.fromkeys(uid_candidates))
    order_candidates = list(dict.fromkeys(order_candidates))
    is_buy_record = bool(re.search(r"buy\s*record", ocr_text, re.IGNORECASE))

    if is_buy_record:
        logger.info("BUY RECORD screenshot detected.")
        try:
            top_text = await asyncio.to_thread(run_top_order_ocr, image_bytes)
            logger.info("BUY RECORD top OCR text: %s", top_text[:2000])
        except Exception:
            logger.exception("BUY RECORD top-order OCR failed.")
            await message.reply_text(
                "I detected the Buy Record screenshot but couldn't read the top order. Please send a clearer screenshot."
            )
            return

        top_status = extract_top_order_status(top_text)
        logger.info("BUY RECORD top status: %s", top_status)
        if top_status != "FAILURE":
            logger.info("BUY RECORD ignored because top status is not FAILURE.")
            return
        amount = extract_amount(top_text)
    else:
        if not re.search(r"\b(failure|failed|fail)\b", combined_text, re.IGNORECASE):
            logger.info("Screenshot OCR completed but no FAILURE keyword was found.")
            return
        amount = extract_amount(ocr_text)

    # Both identifiers are mandatory for EVERY FAILURE screenshot,
    # including Buy Record FAILURE screenshots.
    # Do not silently choose between conflicting OCR readings. Ask for a
    # clearer screenshot if different passes produce different IDs.
    if len(uid_candidates) > 1 or len(order_candidates) > 1:
        logger.warning("Conflicting identifier candidates. UID=%s ORDER=%s", uid_candidates, order_candidates)
        await message.reply_text(
            "⚠️ I could not verify the UID and Order Number clearly because the screenshot text is unclear. Please resend one clear FAILURE screenshot with both details visible."
        )
        return
    uid = uid_candidates[0] if uid_candidates else "Not Found"
    order_number = order_candidates[0] if order_candidates else "Not Found"
    has_uid = uid != "Not Found"
    has_order = order_number != "Not Found"

    if not has_uid and not has_order:
        reply_text = (
            "🚨 FAILURE SCREENSHOT RECEIVED\n\n"
            "Dear, your FAILURE screenshot has been received successfully.\n\n"
            "🆔 UID: Verification Required\n"
            "📦 Order Number: Verification Required\n"
            "❌ Status: FAILURE\n\n"
            "⏳ Our team will check your case. Please allow 1–2 hours for verification.\n\n"
            "🟢 98Pay Support Team"
        )
        await message.reply_text(reply_text)
        return
    if has_uid and not has_order:
        reply_text = (
            "🚨 ORDER NUMBER REQUIRED\n\n"
            "Dear, we have received your UID, but your Order Number (24 characters) is missing.\n\n"
            "📦 Please send your valid Order Number along with the FAILURE screenshot and UID.\n\n"
            "Both UID and Order Number are mandatory for verification.\n\n"
            "🟢 98Pay Support Team"
        )
        await message.reply_text(reply_text)
        return
    if has_order and not has_uid:
        reply_text = (
            "🚨 UID REQUIRED\n\n"
            "Dear, we have received your Order Number, but your 98Pay UID (8 characters) is missing.\n\n"
            "🆔 Please send your valid 98Pay UID along with the FAILURE screenshot and Order Number.\n\n"
            "Both UID and Order Number are mandatory for verification.\n\n"
            "🟢 98Pay Support Team"
        )
        await message.reply_text(reply_text)
        return

    if amount is None:
        await message.reply_text(
            "Dear, I could not clearly read the transaction amount. Please send a clearer FAILURE screenshot."
        )
        return

    forward_caption = (
        "🚨 <b>PLEASE URGENTLY CHECK THIS</b>\n\n"
        f"🆔 <b>UID:</b> <code>{html.escape(uid)}</code>\n"
        f"📦 <b>ORDER NUMBER:</b> <code>{html.escape(order_number)}</code>\n"
        "❌ <b>STATUS:</b> FAILURE\n"
        f"💰 <b>AMOUNT:</b> ₹{html.escape(amount)}\n\n"
        "━━━━━━━━━\n"
        "🟢 <b>98Pay Support Team</b>"
    )

    try:
        # Send ONLY one screenshot message to the Working Group.
        # If the user sent an album, use its first photo and do not send
        # the remaining album items or copy the user's separate ID messages.
        forwarded = await context.bot.send_photo(
            chat_id=WORKING_GROUP_ID,
            photo=photo.file_id,
            caption=forward_caption,
            parse_mode=ParseMode.HTML
        )

        case_data = {
            "source_chat_id": chat.id,
            "source_user_id": user.id,
            "source_message_id": message.message_id,
            "uid": uid,
            "order_number": order_number,
            "amount": amount,
        }
        PENDING_FAILURES[str(forwarded.message_id)] = case_data
        save_pending_failures()
        logger.info(
            "FAILURE screenshot forwarded. source_chat=%s source_message=%s working_message=%s",
            chat.id, message.message_id, forwarded.message_id
        )
    except Exception:
        logger.exception("Could not forward failure screenshot to Working Group.")
        await message.reply_text(
            "Your screenshot was read, but forwarding to the Working Group failed. Please try again later."
        )
        return

    acknowledgement = (
        "✅ FAILURE SCREENSHOT RECEIVED\n\n"
        "Dear, don't worry! Both UID and Order Number have been successfully verified.\n\n"
        "Your case is being forwarded to our technical team for checking.\n\n"
        "⏳ Please allow 1–2 hours for verification. We will keep you updated.\n\n"
        "🟢 98Pay Support Team"
    )
    try:
        await message.reply_text(acknowledgement, parse_mode=ParseMode.HTML)
    except Exception:
        logger.exception("Screenshot forwarded, but acknowledgement could not be sent.")


# ==================================================
# 15. WORKING GROUP STAFF REPLY
# ==================================================

async def handle_staff_reply(update, context):
    message = update.effective_message
    chat = update.effective_chat

    if not message or not message.reply_to_message or not chat:
        return
    if chat.id != WORKING_GROUP_ID:
        return
    if not feature_enabled():
        return
    if update.effective_user and update.effective_user.is_bot:
        return

    # Accept a text reply or a photo/document caption from staff.
    tech_reply = (message.text or message.caption or "").strip()
    if not tech_reply:
        return

    replied_message_id = str(message.reply_to_message.message_id)
    case = PENDING_FAILURES.get(replied_message_id)
    if not case:
        logger.info(
            "Staff reply ignored: no saved FAILURE case for working message %s.",
            replied_message_id
        )
        return

    user_id = case["source_user_id"]
    mention = f'<a href="tg://user?id={user_id}">User</a>'
    result_message = (
        "✅️ YOU PROBLEM CHECKED\n\n"
        f"{mention}\n\n"
        f"🆔 UID: {html.escape(str(case['uid']))}\n"
        f"📦 ORDER NUMBER: {html.escape(str(case['order_number']))}\n"
        f"💰 AMOUNT: ₹{html.escape(str(case['amount']))}\n\n"
        f"TECH TEAM REPLIED : {html.escape(tech_reply)}\n\n"
        "━━━━━━━━━\n"
        "🟢 98Pay Support Team"
    )

    try:
        await context.bot.send_message(
            chat_id=case["source_chat_id"],
            text=result_message,
            parse_mode=ParseMode.HTML,
            reply_to_message_id=case["source_message_id"]
        )
        # Keep the mapping so additional staff replies to the same forwarded
        # FAILURE message can also reach the original user.
        logger.info(
            "Staff reply delivered. working_message=%s source_message=%s",
            replied_message_id, case["source_message_id"]
        )
    except Exception:
        logger.exception("Could not deliver staff reply to original group.")


# ==================================================
# 16. NORMAL TEXT + PHOTO CAPTION HANDLER
# ==================================================

async def handle_message(update, context):
    message_obj = update.effective_message
    chat = update.effective_chat
    user = update.effective_user

    if not message_obj or not chat:
        return
    if user and user.is_bot:
        return
    if chat.id == WORKING_GROUP_ID:
        return
    if not feature_enabled():
        return

    # Remember explicitly labelled UID/Order messages so they can be
    # associated with the user's FAILURE screenshot sent shortly afterward.
    if (message_obj.text or message_obj.caption) and user and chat.type in ("group", "supergroup"):
        remember_id_message(message_obj, chat, user)

    # Photo captions are handled here for SELL/WITHDRAW/PAYING.
    # Admin protection applies to normal auto-replies.
    if await is_admin_or_owner(update, context):
        return

    message_text = (message_obj.text or message_obj.caption or "").strip()
    if not message_text:
        return

    # Identifier-only messages are context for FAILURE screenshot verification.
    if re.search(r"\b(?:uid|user\s*id|order\s*(?:no\.?|number|id))\b", message_text, re.IGNORECASE):
        return

    category = get_normal_reply_category(message_text)

    if category == "PAYING":
        reply = random.choice(PAYING_REPLIES)
    elif category == "BOTH":
        reply = (
            "Dear, please tell us whether your issue is related "
            "to selling or withdrawal so we can guide you correctly."
        )
    elif category == "WITHDRAW":
        reply = random.choice(WITHDRAW_REPLIES)
    elif category == "SELL":
        reply = random.choice(SELL_REPLIES)
    else:
        return

    try:
        await message_obj.reply_text(reply)
        logger.info("Normal %s reply sent successfully.", category)
    except Exception:
        logger.exception("Normal message reply failed.")




# ==================================================
# 17. ANTI-PROMOTION + ANTI-DM MODERATION
# ==================================================

PROMOTION_WARNING_MESSAGES = {
    1: (
        "🐶 <b>SHERU-KING CAUGHT YOU PROMOTING!</b>\n\n"
        "Hey, Marketing Manager! 😂\n\n"
        "Your promotional message has been deleted.\n"
        "This group is not your advertising agency. Keep your promotions to yourself!\n\n"
        "⚠️ <b>WARNING: 1/3</b>\n"
        "Try following the rules next time! 😏\n\n"
        "👑 98Pay Security Team"
    ),
    2: (
        "🚨 <b>STILL PROMOTING? WHAT A SURPRISE!</b> 😂\n\n"
        "Your promotional content has been deleted AGAIN.\n"
        "We warned you once. This is not your personal marketplace!\n\n"
        "⚠️ <b>WARNING: 2/3</b>\n"
        "One more advertisement and your group membership becomes history! 🚪\n\n"
        "👑 SHERU-KING SECURITY"
    ),
    3: (
        "☠️ <b>YOUR PROMOTION CAMPAIGN IS OVER!</b>\n\n"
        "Three chances. Three warnings. Zero improvement! 😂\n\n"
        "⚠️ <b>WARNING: 3/3 — LIMIT REACHED</b>\n"
        "🔨 <b>PERMANENT BAN ACTIVATED!</b>\n\n"
        "Your advertising career in this group has officially ended. Goodbye, Marketing Legend! 😎\n\n"
        "👑 98Pay Security Team"
    ),
}

DM_WARNING_MESSAGES = {
    1: (
        "📩 <b>LOOKING FOR PRIVATE FRIENDS?</b> 😂\n\n"
        "Hey, Secret Agent!\n\n"
        "Your message has been deleted.\n"
        "This is a public support group, not a personal dating or DM center!\n\n"
        "⚠️ <b>WARNING: 1/3</b>\n"
        "Keep conversations in the group. 😏\n\n"
        "👑 98Pay Security Team"
    ),
    2: (
        "🚨 <b>BRO, WHY SO DESPERATE FOR DMs?</b> 😂\n\n"
        "Your personal contact request has been deleted AGAIN.\n"
        "Stop asking members to inbox you or contact you privately.\n\n"
        "⚠️ <b>WARNING: 2/3</b>\n"
        "One more attempt and your private messaging career ends here! 🚫\n\n"
        "👑 SHERU-KING SECURITY"
    ),
    3: (
        "☠️ <b>NO MORE PRIVATE MISSIONS, CHAMPION!</b>\n\n"
        "You were warned THREE times, but you still couldn't follow one simple rule!\n\n"
        "⚠️ <b>WARNING: 3/3 — LIMIT REACHED</b>\n"
        "🔨 <b>PERMANENT BAN ACTIVATED!</b>\n\n"
        "Your DM invitation has been rejected. Your membership has been cancelled! 😂\n\n"
        "👑 98Pay Security Team"
    ),
}

# Deliberately phrase-based and deterministic (no AI).
DM_PATTERNS = [
    r"\bdm\s+me\b", r"\bmessage\s+me\s+(?:privately|personally|in\s+private)?\b",
    r"\bpm\s+me\b", r"\binbox\s+me\b", r"\btext\s+me\s+(?:privately|personally)?\b",
    r"\bcontact\s+me\s+(?:privately|personally|in\s+private)\b",
    r"\bcome\s+to\s+(?:my\s+)?(?:dm|inbox|pm)\b",
    r"\bcheck\s+(?:your\s+)?(?:dm|inbox|pm)\b",
    r"\bping\s+me\s+(?:in\s+)?(?:dm|pm)\b",
    r"\bmy\s+dm\s+is\s+open\b", r"\bopen\s+dm\b",
    r"\bpersonal\s+message\s+me\b", r"\bmsg\s+me\s+(?:privately|personally)?\b",
    r"\b(?:whatsapp|telegram)\s+(?:me|par\s+message\s+karo|pe\s+message\s+karo)\b",
    r"\b(?:message|msg|text)\s+me\s+on\s+(?:whatsapp|telegram)\b",
    r"\b(?:inbox|dm|pm)\s+(?:me|him|her|them)\b",
    r"\b(?:mujhe|muze|muje)\s+(?:dm|message|msg|inbox)\s+(?:karo|kar|kijiye)\b",
    r"\b(?:mujhe|muje)\s+personal\s+(?:message|msg)\s+(?:karo|kar)\b",
    r"\b(?:dm|inbox|pm)\s+me\s+(?:bro|bhai|dear)?\b",
    r"\bcontact\s+me\s+for\s+(?:details|help|info|more)\b",
]

PROMOTION_PHRASES = [
    r"\bjoin\s+my\s+(?:group|channel|community)\b",
    r"\bsubscribe\s+to\s+my\b", r"\bfollow\s+my\s+(?:page|account|channel)\b",
    r"\bregister\s+(?:here|now)\b", r"\bsign\s*up\s+(?:here|now)\b",
    r"\buse\s+my\s+(?:referral|refer|promo)\s*code\b",
    r"\breferral\s+(?:link|code)\b", r"\baffiliate\s+link\b",
    r"\bearn\s+money\s+(?:online|from\s+home)\b",
    r"\bcontact\s+me\s+for\s+(?:business|investment|earning)\b",
    r"\bvisit\s+my\s+(?:website|channel|page)\b",
]

URL_PATTERN = re.compile(
    r"(?i)(?:https?://|www\.|t\.me/|telegram\.me/|wa\.me/|"
    r"chat\.whatsapp\.com/|instagram\.com/|facebook\.com/|"
    r"youtube\.com/|youtu\.be/|bit\.ly/|tinyurl\.com/|"
    r"linktr\.ee/|cutt\.ly/)"
)
OBFUSCATED_URL_PATTERN = re.compile(
    r"(?i)(?:t\s*[\.\[\(]\s*dot\s*[\]\)]?\s*me|"
    r"www\s*[\.\[\(]\s*dot\s*[\]\)]?\s*|"
    r"https?\s*[:：]\s*/\s*/)"
)


def load_moderation_data():
    try:
        if MODERATION_FILE.exists():
            with MODERATION_FILE.open("r", encoding="utf-8") as file:
                data = json.load(file)
            if isinstance(data, dict):
                return data
    except Exception:
        logger.exception("Could not load moderation warning data.")
    return {}


MODERATION_DATA = load_moderation_data()


def save_moderation_data():
    try:
        MODERATION_FILE.parent.mkdir(parents=True, exist_ok=True)
        temp = MODERATION_FILE.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8") as file:
            json.dump(MODERATION_DATA, file, ensure_ascii=False, indent=2)
        temp.replace(MODERATION_FILE)
        return True
    except Exception:
        logger.exception("Could not save moderation warning data.")
        return False


def normalize_moderation_text(text):
    text = (text or "").lower()
    # Remove invisible characters and normalize common spacing tricks.
    text = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", text)
    text = text.replace("[dot]", ".").replace("(dot)", ".")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def message_has_hidden_url(message):
    entities = list(message.entities or []) + list(message.caption_entities or [])
    for entity in entities:
        entity_type = getattr(entity.type, "value", entity.type)
        if entity_type in ("url", "text_link"):
            return True
    return False


def classify_moderation_violation(message):
    raw_text = message.text or message.caption or ""
    text = normalize_moderation_text(raw_text)

    # A clickable hidden URL is treated as promotion even if its visible text is harmless.
    if message_has_hidden_url(message):
        return "promotion"

    # Links in message text/captions and common obfuscated link spellings.
    if URL_PATTERN.search(text) or OBFUSCATED_URL_PATTERN.search(text):
        return "promotion"

    # Promotional invitation phrases without an explicit URL.
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in PROMOTION_PHRASES):
        return "promotion"

    # DM solicitation is a separate category and has its own strike counter.
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in DM_PATTERNS):
        return "dm"

    return None


async def handle_anti_abuse(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user

    if not message or not chat or not user:
        return
    if chat.type not in ("group", "supergroup"):
        return
    if chat.id == WORKING_GROUP_ID or user.is_bot:
        return
    if not feature_enabled():
        return
    if user.id == OWNER_ID:
        return
    if message.sender_chat:
        return

    # Exempt all group admins/owners from moderation.
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
        if member.status in ("administrator", "creator"):
            return
    except Exception:
        # Fail closed: if admin status cannot be checked, do not punish.
        logger.exception("Could not verify member status; skipping anti-abuse action.")
        return

    violation = classify_moderation_violation(message)
    if not violation:
        return

    try:
        await message.delete()
    except Exception:
        logger.exception("Could not delete violating message.")
        # Do not increase strikes if deletion failed.
        return

    key = f"{chat.id}:{user.id}:{violation}"
    record = MODERATION_DATA.get(key, {})
    try:
        strikes = int(record.get("strikes", 0)) + 1
    except (TypeError, ValueError):
        strikes = 1

    strikes = min(strikes, 3)
    MODERATION_DATA[key] = {
        "strikes": strikes,
        "username": user.username or "",
        "first_name": user.first_name or "",
        "updated_at": int(time.time()),
    }
    save_moderation_data()

    warning_text = (
        PROMOTION_WARNING_MESSAGES[strikes]
        if violation == "promotion"
        else DM_WARNING_MESSAGES[strikes]
    )

    # Mention the exact member whose violating message was deleted.
    user_display_name = html.escape(user.full_name or "Group member")
    user_mention = f'<a href="tg://user?id={user.id}">{user_display_name}</a>'
    heading, separator, remaining_text = warning_text.partition("\n\n")
    if separator:
        warning_text = f"{heading}\n\n👤 {user_mention}\n\n{remaining_text}"
    else:
        warning_text = f"👤 {user_mention}\n\n{warning_text}"

    if strikes >= 3:
        try:
            await context.bot.ban_chat_member(
                chat_id=chat.id,
                user_id=user.id,
                revoke_messages=False
            )
        except Exception:
            logger.exception("Permanent ban failed for user %s.", user.id)
            warning_text += "\n\n⚠️ <b>Ban action failed.</b> Please check bot admin permissions."

    try:
        await context.bot.send_message(
            chat_id=chat.id,
            text=warning_text,
            parse_mode=ParseMode.HTML,
            reply_to_message_id=message.message_id,
            allow_sending_without_reply=True
        )
    except Exception:
        # Message is already deleted; still send warning without reply linkage.
        try:
            await context.bot.send_message(
                chat_id=chat.id,
                text=warning_text,
                parse_mode=ParseMode.HTML
            )
        except Exception:
            logger.exception("Could not send moderation warning.")

    logger.info(
        "Anti-abuse action: type=%s strikes=%s chat=%s user=%s",
        violation, strikes, chat.id, user.id
    )


# ==================================================
# 18. AUTOMATIC 98PAY PROMOTION (EVERY 5 MINUTES)
# ==================================================

PROMO_MESSAGE = (
    "🟢 <b>DOWNLOAD 98PAY</b>\n\n"
    "Looking for 98Pay? Get started using the link below.\n\n"
    "👇 <b>Tap the button to visit the 98Pay page.</b>\n\n"
    "🟢 <b>98Pay Support Team</b>"
)

PROMO_KEYBOARD = InlineKeyboardMarkup([
    [InlineKeyboardButton("📲 DOWNLOAD 98PAY", url=PROMO_URL)]
])


async def set_promo_group(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Owner runs /setpromo inside the group where promotions should appear."""
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user

    if not user or user.id != OWNER_ID:
        return
    if not chat or chat.type not in ("group", "supergroup"):
        if message:
            await message.reply_text("Please run /setpromo inside the target group.")
        return
    if chat.id == WORKING_GROUP_ID:
        await message.reply_text("Please run /setpromo in the main members group, not the staff Working Group.")
        return

    SETTINGS["promo_chat_id"] = chat.id
    if save_settings():
        await message.reply_text(
            "✅ <b>98Pay promotion is configured for this group.</b>\n\n"
            "Sheru-King will post the DOWNLOAD 98PAY message every 5 minutes.",
            parse_mode=ParseMode.HTML
        )
    else:
        await message.reply_text("⚠️ Could not save the target group. Please check Render logs.")


async def stop_promo_group(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or update.effective_user.id != OWNER_ID:
        return
    SETTINGS["promo_chat_id"] = None
    if save_settings():
        await update.effective_message.reply_text("🛑 Automatic 98Pay promotions have been stopped.")
    else:
        await update.effective_message.reply_text("⚠️ Could not save the setting. Please check Render logs.")


async def automatic_promo_loop(application: Application):
    """Send one promotional post every 300 seconds while the master switch is ON."""
    while True:
        await asyncio.sleep(PROMO_INTERVAL_SECONDS)
        target_chat_id = SETTINGS.get("promo_chat_id")
        if not SETTINGS.get("master", True) or not target_chat_id:
            continue
        try:
            await application.bot.send_message(
                chat_id=target_chat_id,
                text=PROMO_MESSAGE,
                parse_mode=ParseMode.HTML,
                reply_markup=PROMO_KEYBOARD,
                disable_web_page_preview=True
            )
            logger.info("Scheduled 98Pay promotion sent to group %s.", target_chat_id)
        except Exception:
            logger.exception("Scheduled 98Pay promotion failed for group %s.", target_chat_id)


async def start_background_promo(application: Application):
    application.create_task(
        automatic_promo_loop(application),
        name="automatic-98pay-promotion"
    )


# ==================================================
# 19. CHAT / GROUP ID LOOKUP
# ==================================================

async def get_group_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show the current chat ID so the owner can configure group features."""
    chat = update.effective_chat
    message = update.effective_message
    user = update.effective_user
    if not chat or not message:
        return

    chat_name = html.escape(chat.title or chat.full_name or "Private Chat")
    chat_type = html.escape(str(chat.type).upper())
    lines = [
        "🆔 <b>CHAT / GROUP INFORMATION</b>",
        "",
        f"<b>Name:</b> {chat_name}",
        f"<b>Type:</b> {chat_type}",
        f"<b>Group ID:</b> <code>{chat.id}</code>",
    ]
    if user:
        user_name = html.escape(user.full_name or "User")
        lines.extend(["", f"<b>Your name:</b> {user_name}", f"<b>Your Telegram ID:</b> <code>{user.id}</code>"])
    lines.extend(["", "📋 Tap and hold the ID to copy it."])

    await message.reply_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_to_message_id=message.message_id,
        allow_sending_without_reply=True
    )


# ==================================================
# 20. BOT START
# ==================================================

def main():
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN environment variable is missing.")
    if not OCR_API_KEY:
        logger.warning("OCR_API_KEY is missing. OCR screenshot processing will not work.")

    start_health_server()
    app = Application.builder().token(BOT_TOKEN).post_init(start_background_promo).build()

    # Moderation runs before normal handlers; edits are also checked.
    app.add_handler(
        MessageHandler(
            (filters.TEXT | filters.PHOTO | filters.VIDEO | filters.Document.ALL | filters.ANIMATION)
            & ~filters.COMMAND,
            handle_anti_abuse
        ),
        group=-1
    )
    app.add_handler(
        MessageHandler(
            (filters.UpdateType.EDITED_MESSAGE | filters.UpdateType.EDITED_CHANNEL_POST),
            handle_anti_abuse
        ),
        group=-1
    )

    app.add_handler(CommandHandler(["getid", "id"], get_group_id), group=0)
    app.add_handler(CommandHandler("setpromo", set_promo_group), group=0)
    app.add_handler(CommandHandler("stoppromo", stop_promo_group), group=0)
    app.add_handler(CommandHandler("control", control_command), group=0)
    app.add_handler(
        CallbackQueryHandler(control_callback, pattern=r"^toggle:master$"),
        group=0
    )

    app.add_handler(
        MessageHandler(
            filters.Chat(WORKING_GROUP_ID) & filters.REPLY & ~filters.COMMAND,
            handle_staff_reply
        ),
        group=1
    )

    app.add_handler(
        MessageHandler(filters.PHOTO, handle_failure_screenshot),
        group=2
    )

    app.add_handler(
        MessageHandler(
            (filters.TEXT & ~filters.COMMAND)
            | (filters.PHOTO & filters.CAPTION),
            handle_message
        ),
        group=3
    )

    logger.info("SHERU-KING started. MASTER=%s PROMO_GROUP=%s", SETTINGS["master"], SETTINGS.get("promo_chat_id"))
    # Discard old queued Telegram updates after every restart.
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
