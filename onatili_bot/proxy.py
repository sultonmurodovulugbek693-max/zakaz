"""
Render'dagi eski manzil (zakaz-…onrender.com) uchun ko'prik: bot boshqa serverga (Oracle) ko'chgach,
Render'da bot EMAS, faqat shu proksi ishlaydi. Ilova (APK) va eski havolalar Render manziliga keladi —
proksi har bir so'rovni PROXY_TO manziliga (yangi server) o'zgarishsiz uzatadi.

Yoqish: Render → Environment → PROXY_TO=https://yangi-server-manzili  (bo'sh bo'lsa — oddiy bot ishlaydi).
"""

import asyncio
import logging
import os

from aiohttp import ClientSession, ClientTimeout, web

logger = logging.getLogger("proxy")
TARGET = (os.getenv("PROXY_TO") or "").rstrip("/")
# Bular uzatilmaydi: ulanishga tegishli yoki aiohttp o'zi qo'yadi
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "host", "content-length"}


async def forward(request: web.Request) -> web.StreamResponse:
    session: ClientSession = request.app["session"]
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP}
    ip = request.headers.get("X-Forwarded-For") or request.remote or ""
    headers["X-Forwarded-For"] = ip  # mijozning asl IP'si — yangi serverdagi so'rov chegarasi uchun
    body = await request.read() if request.body_exists else None
    try:
        async with session.request(request.method, TARGET + request.path_qs, headers=headers, data=body,
                                   allow_redirects=False) as upstream:
            resp = web.StreamResponse(status=upstream.status, reason=upstream.reason)
            for k, v in upstream.headers.items():
                if k.lower() not in HOP:
                    resp.headers.add(k, v)
            await resp.prepare(request)
            async for chunk in upstream.content.iter_chunked(64 * 1024):
                await resp.write(chunk)
            await resp.write_eof()
            return resp
    except Exception:
        logger.warning("Proksi xatosi: %s %s", request.method, request.path, exc_info=True)
        return web.json_response({"error": "Server vaqtincha javob bermayapti, qaytadan urinib ko'ring"}, status=502)


async def keep_awake() -> None:
    """Render bepul tarifida 15 daqiqa so'rovsiz qolsa uxlaydi — ilova birinchi so'rovda kutib qolmasin."""
    own = os.getenv("RENDER_EXTERNAL_URL")
    if not own:
        return
    async with ClientSession(timeout=ClientTimeout(total=30)) as s:
        while True:
            await asyncio.sleep(600)
            try:
                async with s.get(own.rstrip("/") + "/proxy-health") as r:
                    await r.read()
            except Exception:
                pass


async def health(_request: web.Request) -> web.Response:
    return web.Response(text="ok")


async def run(port: int) -> None:
    app = web.Application(client_max_size=25 * 1024 * 1024)
    app["session"] = ClientSession(timeout=ClientTimeout(total=300, connect=20), auto_decompress=False)
    app.router.add_get("/proxy-health", health)
    app.router.add_route("*", "/{tail:.*}", forward)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    logger.info("Proksi ochildi: %s-port → %s", port, TARGET)
    await keep_awake()
    await asyncio.Event().wait()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run(int(os.getenv("PORT") or 8080)))
