from __future__ import annotations

import asyncio
import logging
import time
import uuid
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.error import NetworkError, TimedOut
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .config import get_settings
from .downloader import download_to_file, make_filename, mux_audio, temp_path
from .errors import ResolverError
from .i18n import LANGUAGES, normalize_lang, t
from .models import ResolvedMedia, Variant
from .rate_limit import allow
from .resolvers import resolve_media

log = logging.getLogger(__name__)
_download_semaphore = asyncio.Semaphore(get_settings().max_concurrent_downloads)

# Resolutions are kept briefly so callback data stays under Telegram's 64-byte cap.
RESOLUTIONS: dict[str, tuple[float, ResolvedMedia]] = {}
TTL_SECONDS = 30 * 60


def tr(context: ContextTypes.DEFAULT_TYPE, key: str, **kwargs) -> str:
    return t(context.user_data.get("lang", "en"), key, **kwargs)


def store(media: ResolvedMedia) -> str:
    token = uuid.uuid4().hex[:12]
    RESOLUTIONS[token] = (time.monotonic(), media)
    for key, (created, _) in list(RESOLUTIONS.items()):
        if time.monotonic() - created > TTL_SECONDS:
            RESOLUTIONS.pop(key, None)
    return token


def get(token: str) -> ResolvedMedia | None:
    entry = RESOLUTIONS.get(token)
    if not entry:
        return None
    created, media = entry
    if time.monotonic() - created > TTL_SECONDS:
        RESOLUTIONS.pop(token, None)
        return None
    return media


def human_size(value: int | None) -> str:
    if not value:
        return ""
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if size >= 10 or unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def preview_text(context: ContextTypes.DEFAULT_TYPE, media: ResolvedMedia) -> str:
    lines = [f"{media.author} (@{media.handle}) · {media.platform}"]
    if media.text:
        lines.append(media.text[:300])
    count = sum(len(item.variants) for item in media.items)
    lines.append("\n" + tr(context, "options", count=count))
    return "\n".join(lines)


def keyboard_for(token: str, media: ResolvedMedia) -> InlineKeyboardMarkup:
    buttons: list[InlineKeyboardButton] = []
    for item in media.items:
        for index, variant in enumerate(item.variants):
            label = f"{item.index} · {variant.label}"
            if size := human_size(variant.size_bytes):
                label += f" ({size})"
            buttons.append(
                InlineKeyboardButton(
                    text=label[:60],
                    callback_data=f"v:{token}:{item.index}:{index}",
                )
            )
    return InlineKeyboardMarkup.from_column(buttons[:20])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user and not context.user_data.get("lang"):
        context.user_data["lang"] = normalize_lang(update.effective_user.language_code)
    await update.message.reply_text(tr(context, "start"))


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings = get_settings()
    await update.message.reply_text(
        tr(context, "help", rate=settings.rate_limit_per_minute, cap=settings.max_download_mb)
    )


async def privacy_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(tr(context, "privacy"))


async def language_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    buttons = [
        InlineKeyboardButton(name, callback_data=f"lang:{code}")
        for code, name in LANGUAGES.items()
    ]
    await update.message.reply_text(
        tr(context, "pick_language"),
        reply_markup=InlineKeyboardMarkup.from_column(buttons),
    )


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return
    if not context.user_data.get("lang") and update.effective_user:
        context.user_data["lang"] = normalize_lang(update.effective_user.language_code)
    if not allow(update.effective_user.id):
        await update.message.reply_text(tr(context, "rate_limited"))
        return

    try:
        await update.message.chat.send_action(ChatAction.TYPING)
    except Exception:
        pass  # typing indicator is cosmetic; never block the actual request
    try:
        media = await resolve_media(update.message.text)
    except ResolverError as exc:
        await update.message.reply_text(tr(context, exc.code, default=exc.message))
        return
    except Exception:
        log.exception("Unhandled resolve error")
        await update.message.reply_text(tr(context, "unexpected"))
        return

    token = store(media)
    await update.message.reply_text(preview_text(context, media), reply_markup=keyboard_for(token, media))


async def send_variant(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    media: ResolvedMedia,
    variant: Variant,
    item_index: int,
    chat_id: int,
) -> None:
    filename = make_filename(media.handle, media.id, variant.label, item_index, media_item_kind(media, item_index))
    path = temp_path(f"{uuid.uuid4().hex}_{filename}")
    extra: list[Path] = []
    try:
        async with _download_semaphore:
            await download_to_file(variant.url, path)
            if variant.requires_mux and variant.audio_url:
                audio = temp_path(f"{uuid.uuid4().hex}_audio.m4a")
                extra.append(audio)
                await download_to_file(variant.audio_url, audio)
                mixed = temp_path(f"{uuid.uuid4().hex}_mux.mp4")
                extra.append(mixed)
                await mux_audio(path, audio, mixed)
                path = mixed

        kind = media_item_kind(media, item_index)
        caption = f"{media.author} · {variant.label}"
        # Telegram's API can transiently fail through the host proxy; retry uploads.
        for upload_attempt in range(3):
            try:
                with path.open("rb") as handle:
                    if kind == "image":
                        await context.bot.send_photo(chat_id, photo=handle, caption=caption[:1024])
                    elif kind == "audio":
                        await context.bot.send_audio(chat_id, audio=handle, caption=caption[:1024], filename=filename)
                    elif kind == "gif":
                        await context.bot.send_animation(chat_id, animation=handle, caption=caption[:1024], filename=filename)
                    else:
                        await context.bot.send_video(
                            chat_id,
                            video=handle,
                            caption=caption[:1024],
                            filename=filename,
                            supports_streaming=True,
                        )
                break
            except (NetworkError, TimedOut):
                if upload_attempt < 2:
                    await asyncio.sleep(1 + upload_attempt)
                    continue
                raise

        share_url = f"https://t.me/share/url?url=https://t.me/{context.bot.username or 'clipmule_bot'}"
        markup = InlineKeyboardMarkup(
            [[InlineKeyboardButton(tr(context, "share"), url=share_url)]]
        )
        await query.edit_message_text(
            tr(context, "saved", label=variant.label), reply_markup=markup
        )
    except ResolverError as exc:
        await query.edit_message_text(tr(context, exc.code, default=exc.message))
    except Exception:
        log.exception("Failed to deliver media")
        await query.edit_message_text(tr(context, "failed"))
    finally:
        for target in [path, *extra]:
            target.unlink(missing_ok=True)


def media_item_kind(media: ResolvedMedia, item_index: int) -> str:
    for item in media.items:
        if item.index == item_index:
            return item.kind
    return "video"


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()  # must happen fast, before any download
    parts = (query.data or "").split(":")

    if len(parts) == 2 and parts[0] == "lang":
        code = normalize_lang(parts[1])
        context.user_data["lang"] = code
        await query.edit_message_text(tr(context, "lang_set"))
        return

    if len(parts) != 4 or parts[0] != "v":
        return
    try:
        token, item_index, variant_index = parts[1], int(parts[2]), int(parts[3])
    except ValueError:
        return

    media = get(token)
    if not media:
        await query.edit_message_text(tr(context, "expired"))
        return

    item = next((entry for entry in media.items if entry.index == item_index), None)
    if not item or variant_index >= len(item.variants):
        await query.edit_message_text(tr(context, "unavailable"))
        return

    try:
        await context.bot.send_chat_action(query.message.chat_id, ChatAction.UPLOAD_VIDEO)
    except Exception:
        pass  # status indicator is cosmetic
    await send_variant(query, context, media, item.variants[variant_index], item_index, query.message.chat_id)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Bot error", exc_info=context.error)


def build_bot() -> Application:
    settings = get_settings()
    if not settings.bot_token:
        raise RuntimeError("BOT_TOKEN is not set")
    application = ApplicationBuilder().token(settings.bot_token).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_cmd))
    application.add_handler(CommandHandler("privacy", privacy_cmd))
    application.add_handler(CommandHandler("language", language_cmd))
    application.add_handler(CallbackQueryHandler(on_callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    application.add_error_handler(on_error)
    return application
