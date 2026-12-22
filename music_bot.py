import asyncio
import logging
import os
import tempfile
import threading
import time
from collections import OrderedDict

import yt_dlp
from aiogram import Bot, Dispatcher, types
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.filters import CommandStart
from aiogram.types import FSInputFile

logger = logging.getLogger(__name__)


def load_env_file(path: str = ".env") -> None:
    """Loads simple KEY=VALUE entries from a local .env file."""
    if not os.path.exists(path):
        return

    with open(path, encoding="utf-8") as env_file:
        for raw_line in env_file:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue

            key, separator, value = line.partition("=")
            if not separator:
                continue

            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            os.environ.setdefault(key, value)


load_env_file()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN muhit o'zgaruvchisi topilmadi")

dp = Dispatcher()
MEDIA_CACHE_MAX = 100
MEDIA_CACHE_TTL_SECONDS = 5 * 60 * 60
media_cache: OrderedDict[str, tuple[float, str, str]] = OrderedDict()
media_cache_lock = threading.Lock()
download_semaphore = asyncio.Semaphore(4)
inflight_downloads: dict[str, asyncio.Task[tuple[str, str]]] = {}


def get_ytdlp_cookie_file() -> str | None:
    """Create a temporary Netscape cookie file from the environment."""
    cookie_data = os.getenv("YT_DLP_COOKIES")
    if not cookie_data:
        return None

    cookie_file = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="",
        prefix="yt-dlp-cookies-",
        suffix=".txt",
        delete=False,
    )
    try:
        cookie_file.write(cookie_data)
    finally:
        cookie_file.close()

    return cookie_file.name


def get_nodejs_runtime() -> str | None:
    """Return the Node.js executable bundled by nodejs-wheel-binaries."""
    try:
        from nodejs_wheel.executable import ROOT_DIR
    except ImportError:
        return None

    node_path = os.path.join(
        ROOT_DIR,
        "node.exe" if os.name == "nt" else os.path.join("bin", "node"),
    )
    return node_path if os.path.isfile(node_path) else None


def download_audio(query: str) -> tuple[str, str]:
    """YouTube'dan qo'shiqni tezkor formatda yuklab, mahalliy fayl qaytaradi."""
    cache_key = query.strip().casefold()
    with media_cache_lock:
        cached = media_cache.get(cache_key)
        if (
            cached
            and time.monotonic() - cached[0] < MEDIA_CACHE_TTL_SECONDS
            and os.path.exists(cached[1])
        ):
            media_cache.move_to_end(cache_key)
            return cached[1], cached[2]

    os.makedirs("downloads", exist_ok=True)
    ydl_opts = {
        "format": (
            "bestaudio[ext=m4a][abr<=64]/bestaudio[ext=mp3][abr<=64]/"
            "bestaudio[ext=m4a][abr<=96]/bestaudio[ext=mp3][abr<=96]/"
            "bestaudio[ext=m4a]/bestaudio[ext=mp3]"
        ),
        "outtmpl": "downloads/%(id)s.%(ext)s",
        "noplaylist": True,
        "quiet": True,
        "default_search": "ytsearch1",
        "concurrent_fragment_downloads": 4,
        "fragment_retries": 3,
        "retries": 3,
        "http_chunk_size": 10 * 1024 * 1024,
        "remote_components": ["ejs:github"],
    }
    node_path = get_nodejs_runtime()
    if node_path:
        ydl_opts["js_runtimes"] = {"node": {"path": node_path}}

    cookie_file = get_ytdlp_cookie_file()
    if cookie_file:
        ydl_opts["cookiefile"] = cookie_file

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(query, download=True)
            entry = info["entries"][0] if "entries" in info else info
            title = entry.get("title", query)
            file_path = ydl.prepare_filename(entry)
    finally:
        if cookie_file:
            os.remove(cookie_file)

    with media_cache_lock:
        media_cache[cache_key] = (time.monotonic(), file_path, title)
        media_cache.move_to_end(cache_key)
        while len(media_cache) > MEDIA_CACHE_MAX:
            _, (_, old_path, _) = media_cache.popitem(last=False)
            if os.path.exists(old_path):
                os.remove(old_path)

    return file_path, title


async def get_audio(query: str) -> tuple[str, str]:
    """Bir xil qidiruvni bir marta yuklaydi va ko'p foydalanuvchilarga beradi."""
    cache_key = query.strip().casefold()
    task = inflight_downloads.get(cache_key)
    if task is None:
        async def download_with_limit() -> tuple[str, str]:
            async with download_semaphore:
                return await asyncio.to_thread(download_audio, query)

        task = asyncio.create_task(download_with_limit())
        inflight_downloads[cache_key] = task

    try:
        return await task
    finally:
        if task.done():
            inflight_downloads.pop(cache_key, None)


@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    await message.answer(
        "Salom! Qo‘shiq nomini yoki ijrochini yozing, men uni topib yuboraman."
    )


@dp.message()
async def search_and_send_music(message: types.Message):
    if not message.text:
        return

    wait_msg = await message.answer("Qidirilmoqda...")

    try:
        file_path, title = await get_audio(message.text)
        extension = os.path.splitext(file_path)[1]
        await message.answer_audio(
            audio=FSInputFile(file_path, filename=f"{title}{extension}"),
            title=title,
        )
    except Exception as e:
        logger.exception("Qo'shiqni yuklab bo'lishda xatolik")
        await message.answer(f"Xatolik yuz berdi: {e}")
    finally:
        await wait_msg.delete()


async def main():
    proxy = (
        os.getenv("TELEGRAM_PROXY")
        or os.getenv("https_proxy")
        or os.getenv("HTTPS_PROXY")
        or os.getenv("http_proxy")
        or os.getenv("HTTP_PROXY")
    )
    bot = Bot(token=TOKEN, session=AiohttpSession(proxy=proxy))
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())