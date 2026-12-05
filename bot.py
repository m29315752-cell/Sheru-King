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
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
PORT = int(os.getenv("PORT", "10000"))

OWNER_ID = 8879359473
TESTING_GROUP_ID = -1005708697345
TARGET_GROUP_ID = -1003988495633
WORKING_GROUP_ID = -1003745385592
OCR_API_URL = "https://api.ocr.space/parse/image"
SETTINGS_FILE = Path(os.getenv("SETTINGS_FILE", "bot_settings.json"))

DEFAULT_SETTINGS = {"master": True}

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
    # Exact length is enforced by UID_PATTERN / ORDER_PATTERN.
    # Letters-only and letters+numbers are valid; numbers-only are not.
    return bool(value and value.isalnum() and any(c.isalpha() for c in value))


def extract_identifiers(text):
    uids, orders = [], []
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
    if not OCR_API_KEY:
        raise RuntimeError("OCR_API_KEY is missing.")

    images = prepare_ocr_images(image_bytes)
    all_text = []

    for index, prepared_image in enumerate(images, start=1):
        try:
            text = ocr_single_image(prepared_image)
            if text:
                all_text.append(text)
            logger.info("Full OCR method %s completed.", index)
        except Exception as exc:
            logger.exception("Full OCR method %s failed: %s", index, exc)

    combined = "\n".join(all_text).strip()
    logger.info("Full OCR extracted %s characters.", len(combined))

    if not combined:
        raise RuntimeError(
            "All OCR attempts returned empty text or failed. "
            "Check OCR_API_KEY, OCR.space quota, and network."
        )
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
# 14. TESTING-GROUP USDT AI ASSISTANT (ISOLATED)
# ==================================================

AI_USER_CONTEXT = {}
AI_MAX_HISTORY = 12

USDT_ASSISTANT_PROMPT = """You are Sheru-King, a patient 98Pay USDT tutorial assistant.
Reply in simple, clear English. Understand Hinglish, Hindi, English, typos and short forms.
Only answer questions related to Binance, USDT, 98Pay buy/deposit/sell, transaction screenshots, fees, networks and safety. If unrelated, politely say you only help with Binance/98Pay USDT.
Use the supplied tutorial facts only where relevant:
1) Binance P2P INR buy: Binance > Add Funds > P2P > INR; choose an available payment method (Lightning UPI/UPI only if shown); compare sellers and check total/fees. Price suggestions such as avoiding above ₹105 are user-provided and market-dependent, never guarantee a rate. Place order, pay the exact amount using the seller's listed method, save full payment proof, then mark paid only after actually paying. Wait for seller to release USDT.
2) 98Pay deposit: 98Pay > Order > USDT; minimum was described as 10 USDT but may change. Check the currently displayed supported network, enter amount, confirm and copy deposit address. Binance Assets > Send > USDT. The network on Binance MUST exactly match the 98Pay deposit network. Wrong network/address can permanently lose funds.
3) Amount rule: make Binance's final displayed Receiving Amount exactly equal to the 98Pay deposit amount. Add only the currently displayed Binance fee to the send amount; never assume fee is always 0.01 USDT. Example: if fee is 0.01 and desired receiving amount is 21, enter 21.01 only if Binance confirms receiving 21. If mismatch, STOP and correct it before sending.
4) After sending, save TXID and check 98Pay deposit status. Do not claim transaction is successful from a screenshot alone.
Never ask for OTP, password, seed phrase, private key or remote access. Warn against fake support, suspicious links and wallet-address changes. Never invent transaction status, fee, supported network, exchange screen or confirmation. If unclear, ask for a clear screenshot or exact details and recommend admin verification.
For screenshots, describe what is visibly readable and guide only the next safe step. If amount, address, network or status cannot be confidently read, say so. Do not tell users to proceed when details mismatch.
Keep replies concise, friendly and step-by-step. Do not give investment or price guarantees."""


def is_testing_group(update):
    chat = update.effective_chat
    return bool(chat and chat.id == TESTING_GROUP_ID)


def openai_chat(messages, image_data_url=None):
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is missing.")
    user_content = messages[-1]["content"]
    if image_data_url:
        messages = messages[:-1] + [{
            "role": "user",
            "content": [
                {"type": "text", "text": str(user_content)},
                {"type": "image_url", "image_url": {"url": image_data_url}}
            ]
        }]
    response = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"},
        json={"model": OPENAI_MODEL, "messages": messages, "temperature": 0.3, "max_tokens": 450},
        timeout=45
    )
    response.raise_for_status()
    data = response.json()
    return data["choices"][0]["message"]["content"].strip()


async def ask_usdt_ai(update, context, prompt, image_bytes=None):
    user = update.effective_user
    if not user:
        return
    key = f"{update.effective_chat.id}:{user.id}"
    history = AI_USER_CONTEXT.setdefault(key, [])
    messages = [{"role": "system", "content": USDT_ASSISTANT_PROMPT}] + history[-AI_MAX_HISTORY:]
    messages.append({"role": "user", "content": prompt[:5000] or "Please explain this screenshot and guide my next safe step."})
    image_url = None
    if image_bytes:
        import base64
        image_url = "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode("ascii")
    try:
        answer = await asyncio.to_thread(openai_chat, messages, image_url)
        history.extend([{"role": "user", "content": prompt[:5000]}, {"role": "assistant", "content": answer}])
        AI_USER_CONTEXT[key] = history[-AI_MAX_HISTORY:]
        await update.effective_message.reply_text(answer)
    except Exception:
        logger.exception("Testing-group USDT AI request failed.")
        await update.effective_message.reply_text(
            "I couldn't process that right now. Please try again shortly or share a clearer screenshot. "
            "For any transaction, do not proceed until the amount, address and network are verified."
        )


async def handle_testing_ai_text(update, context):
    message = update.effective_message
    if not message or not is_testing_group(update) or not feature_enabled():
        return
    if update.effective_user and update.effective_user.is_bot:
        return
    text_in = (message.text or "").strip()
    if not text_in or text_in.startswith("/"):
        return
    # Process direct messages, replies, and mentions in the dedicated test group.
    reply_context = ""
    if message.reply_to_message:
        replied = message.reply_to_message.text or message.reply_to_message.caption or ""
        if replied:
            reply_context = "\nContext of replied message: " + replied[:1500]
    await ask_usdt_ai(update, context, text_in + reply_context)


# ==================================================
# 15. FAILURE + BUY RECORD SCREENSHOT HANDLER
# ==================================================

async def handle_failure_screenshot(update, context):
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user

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

    combined_text = caption_text + "\n" + ocr_text
    is_buy_record = bool(re.search(r"buy\s*record", ocr_text, re.IGNORECASE))

    # In the dedicated test group, let the AI explain non-failure Binance/USDT screenshots.
    # Failure screenshots continue through the strict TXID + Order ID workflow below.
    if chat.id == TESTING_GROUP_ID and not re.search(r"\b(failure|failed|fail)\b", combined_text, re.IGNORECASE):
        await ask_usdt_ai(
            update, context,
            "The user shared a Binance/98Pay screenshot. OCR text:\n" + ocr_text[:4500] +
            "\nCaption: " + caption_text,
            image_bytes=image_bytes
        )
        return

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

    # Testing Group: Binance TXID (0x + 64 hex) and 98Pay Order ID are mandatory.
    is_test_case = chat.id == TESTING_GROUP_ID
    txid = "Not Found"
    if is_test_case:
        txid_match = re.search(r"(?<![A-Fa-f0-9])0x[a-fA-F0-9]{64}(?![A-Fa-f0-9])", combined_text)
        txid = txid_match.group(0) if txid_match else "Not Found"
        uid = "Not Required"
        order_number = ", ".join(
            value for value in ORDER_PATTERN.findall(combined_text)
            if valid_identifier(value)
        ) or "Not Found"
        has_uid = txid != "Not Found"
        has_order = order_number != "Not Found"
    else:
        # All existing groups retain the original UID + Order Number rules.
        uid, order_number = extract_identifiers(combined_text)
        has_uid = uid != "Not Found"
        has_order = order_number != "Not Found"
    if not has_uid and not has_order:
        await message.reply_text(
            "🚨 INCOMPLETE FAILURE DETAILS\n\n"
            + ("🔗 BINANCE TXID: Not detected\n" if is_test_case else "🆔 UID: Not detected\n")
            + "📦 ORDER NUMBER: Not detected\n\n"
            + ("⚠️ Both Binance TXID (0x + 64 hex characters) and 98Pay Order ID (24 characters) are mandatory. " if is_test_case else "⚠️ Both UID (8 characters) and Order Number (24 characters) are mandatory. ")
            + "Please resend the FAILURE screenshot with both details clearly visible."
        )
        return
    if has_uid and not has_order:
        await message.reply_text(
            ("⚠️ MISSING 98PAY ORDER NUMBER\n\n" if is_test_case else "⚠️ MISSING ORDER NUMBER\n\n")
            + (f"🔗 BINANCE TXID: {html.escape(txid)}\n" if is_test_case else f"🆔 UID: {html.escape(uid)}\n")
            + "📦 ORDER NUMBER: Not detected\n\n"
            + "Please resend the FAILURE screenshot with the complete 24-character Order Number clearly visible."
        , parse_mode=ParseMode.HTML)
        return
    if has_order and not has_uid:
        await message.reply_text(
            ("⚠️ MISSING BINANCE TXID\n\n" if is_test_case else "⚠️ MISSING 98PAY UID\n\n")
            + ("🔗 BINANCE TXID: Not detected\n" if is_test_case else "🆔 UID: Not detected\n")
            + f"📦 ORDER NUMBER: {html.escape(order_number)}\n\n"
            + ("Please resend the FAILURE screenshot showing the full Binance TXID (0x + 64 hexadecimal characters)." if is_test_case else "Please resend the FAILURE screenshot with your complete 8-character 98Pay UID clearly visible.")
        , parse_mode=ParseMode.HTML)
        return

    if amount is None:
        await message.reply_text(
            "⚠️ AMOUNT NOT CLEARLY VISIBLE\n\n"
            + (f"🔗 BINANCE TXID: {html.escape(txid)}\n" if is_test_case else f"🆔 UID: {html.escape(uid)}\n")
            + f"📦 ORDER NUMBER: {html.escape(order_number)}\n"
            + "💰 AMOUNT: Could not detect\n\n"
            + "Please resend a clear, uncropped FAILURE screenshot showing the transaction amount."
        , parse_mode=ParseMode.HTML)
        return

    identifier_caption = (
        f"🔗 <b>BINANCE TXID:</b> <code>{html.escape(txid)}</code>\n"
        if is_test_case else f"🆔 <b>UID:</b> <code>{html.escape(uid)}</code>\n"
    )
    forward_caption = (
        "🚨 <b>PLEASE URGENTLY CHECK THIS</b>\n\n"
        + identifier_caption
        + f"📦 <b>ORDER NUMBER:</b> <code>{html.escape(order_number)}</code>\n"
        + "❌ <b>STATUS:</b> FAILURE\n"
        f"💰 <b>AMOUNT:</b> ₹{html.escape(amount)}\n\n"
        "━━━━━━━━━\n"
        "🟢 <b>98Pay Support Team</b>"
    )

    try:
        forwarded = await context.bot.send_photo(
            chat_id=WORKING_GROUP_ID,
            photo=photo.file_id,
            caption=forward_caption,
            parse_mode=ParseMode.HTML
        )
        PENDING_FAILURES[str(forwarded.message_id)] = {
            "source_chat_id": chat.id,
            "source_user_id": user.id,
            "source_message_id": message.message_id,
            "uid": uid,
            "txid": txid,
            "is_test_case": is_test_case,
            "order_number": order_number,
            "amount": amount,
        }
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
        + (f"🔗 BINANCE TXID: {txid}\n" if is_test_case else f"🆔 UID: {uid}\n")
        + f"📦 ORDER NUMBER: {order_number}\n"
        + f"💰 AMOUNT: ₹{amount}\n"
        + "❌ STATUS: FAILURE\n\n"
        + "Your details have been received and forwarded to our technical team for verification. "
        + "Please allow 1–2 hours for an update."
    )
    try:
        await message.reply_text(acknowledgement)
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
        "🚨 FAILURE PAYMENT UPDATE\n\n"
        + (f"🔗 BINANCE TXID: {html.escape(str(case.get('txid', 'Not Required')))}\n" if case.get("is_test_case") else f"🆔 UID: {html.escape(str(case['uid']))}\n")
        + f"📦 ORDER NUMBER: {html.escape(str(case['order_number']))}\n"
        + f"💰 AMOUNT: ₹{html.escape(str(case['amount']))}\n"
        + "❌ STATUS: FAILURE\n\n"
        + "💬 TECH TEAM REPLY:\n"
        + f"{html.escape(tech_reply)}\n\n"
        + "━━━━━━━━━━━━━━\n"
        + "🟢 98Pay Support Team\n\n"
        + f"👤 ORIGINAL USER: {mention}"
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

    # Dedicated USDT AI is active only in the temporary Testing Group.
    if chat.id == TESTING_GROUP_ID:
        if message_obj.photo:
            return  # OCR screenshot handler above owns photos in this group.
        if message_obj.text and not message_obj.text.startswith("/"):
            await handle_testing_ai_text(update, context)
        return

    # Photo captions are handled here for SELL/WITHDRAW/PAYING.
    # Admin protection applies to normal auto-replies.
    if await is_admin_or_owner(update, context):
        return

    message_text = (message_obj.text or message_obj.caption or "").strip()
    if not message_text:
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
# 17. TEST GROUP HELP COMMANDS
# ==================================================

async def usdt_help_command(update, context):
    if not is_testing_group(update):
        return
    await update.effective_message.reply_text(
        "🐾 SHERU-KING USDT ASSISTANT\n\n"
        "Ask me about Binance P2P buy, 98Pay USDT deposit, network, fees, TXID, pending/failure screenshots or selling.\n\n"
        "Commands: /start /help /buy /deposit /sell /network /fee /practice\n"
        "Never share OTP, password, seed phrase or private key."
    )


async def usdt_topic_command(update, context):
    if not is_testing_group(update):
        return
    topic = update.effective_message.text.split()[0].replace("/", "")
    prompts = {
        "buy": "Teach me the safe Binance P2P INR USDT buying steps.",
        "deposit": "Teach me the safe 98Pay USDT deposit steps.",
        "sell": "Explain how to place a USDT sell order in 98Pay and how to understand its status.",
        "network": "Explain how to verify the same network on Binance and 98Pay before sending.",
        "fee": "Explain how to make Binance Receiving Amount exactly match the 98Pay deposit amount using the currently displayed fee.",
        "practice": "Start a short interactive practice quiz about safe USDT buying and depositing. Ask one question at a time."
    }
    await ask_usdt_ai(update, context, prompts.get(topic, "Help me with Binance and 98Pay USDT."))


# ==================================================
# 18. BOT START
# ==================================================

def main():
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN environment variable is missing.")
    if not OCR_API_KEY:
        logger.warning("OCR_API_KEY is missing. OCR screenshot processing will not work.")
    if not OPENAI_API_KEY:
        logger.warning("OPENAI_API_KEY is missing. Testing-group USDT AI will not work.")

    start_health_server()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("control", control_command), group=0)
    app.add_handler(CommandHandler("start", usdt_help_command), group=0)
    app.add_handler(CommandHandler("help", usdt_help_command), group=0)
    for topic_command in ("buy", "deposit", "sell", "network", "fee", "practice"):
        app.add_handler(CommandHandler(topic_command, usdt_topic_command), group=0)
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

    logger.info("SHERU-KING started. MASTER=%s", SETTINGS["master"])
    # Discard old queued Telegram updates after every restart.
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
