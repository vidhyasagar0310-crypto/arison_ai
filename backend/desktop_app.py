from __future__ import annotations

import os
import sys
import threading
import time
from typing import Any

import httpx
import pystray
import uvicorn
import webview
from PIL import Image, ImageDraw, ImageFont

HOST = "127.0.0.1"
PORT = 8000
BASE_URL = f"http://{HOST}:{PORT}"


def _is_backend_healthy(timeout_s: float = 1.0) -> bool:
    try:
        resp = httpx.get(f"{BASE_URL}/health", timeout=timeout_s)
        return resp.status_code == 200
    except httpx.HTTPError:
        return False


def _start_uvicorn_daemon() -> uvicorn.Server:
    config = uvicorn.Config("main:app", host=HOST, port=PORT, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="arison-uvicorn", daemon=True)
    thread.start()
    return server


def _wait_for_health(max_wait_s: float = 30.0) -> bool:
    deadline = time.monotonic() + max_wait_s
    while time.monotonic() < deadline:
        if _is_backend_healthy(timeout_s=1.0):
            return True
        time.sleep(0.35)
    return False


def _create_tray_icon_image() -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Rounded indigo badge with emerald status accent and crisp "A"
    draw.rounded_rectangle((4, 4, size - 4, size - 4), radius=14, fill=(79, 70, 229, 255))
    draw.ellipse((size - 18, 6, size - 6, 18), fill=(16, 185, 129, 255))
    font = ImageFont.load_default()
    draw.text((25, 22), "A", fill=(255, 255, 255, 255), font=font)
    return img


def _post_action(path: str) -> None:
    try:
        httpx.post(f"{BASE_URL}{path}", timeout=5.0)
    except httpx.HTTPError:
        return


def main() -> int:
    # Single-Instance Guard: if Arison backend is already running on :8000, reuse it
    server: uvicorn.Server | None = None
    if not _is_backend_healthy(timeout_s=1.0):
        server = _start_uvicorn_daemon()
        if not _wait_for_health(max_wait_s=30.0):
            return 1

    quitting = {"flag": False}
    window = webview.create_window(
        title="Arison OS",
        url=BASE_URL,
        width=1366,
        height=840,
        min_size=(1024, 680),
    )

    def on_closing() -> bool:
        if quitting["flag"]:
            return True
        window.hide()
        return False

    window.events.closing += on_closing

    def _open_window(_icon: Any, _item: Any) -> None:
        window.show()
        try:
            window.restore()
        except Exception:
            pass

    def _unload_vram(_icon: Any, _item: Any) -> None:
        threading.Thread(target=_post_action, args=("/api/models/unload",), daemon=True).start()

    def _emergency_stop(_icon: Any, _item: Any) -> None:
        threading.Thread(target=_post_action, args=("/api/system/emergency-stop",), daemon=True).start()

    def _quit_app(icon: pystray.Icon, _item: Any) -> None:
        quitting["flag"] = True
        icon.stop()
        if server is not None:
            server.should_exit = True
        try:
            window.destroy()
        finally:
            os._exit(0)

    tray = pystray.Icon(
        "ArisonOS",
        _create_tray_icon_image(),
        "Arison OS",
        menu=pystray.Menu(
            pystray.MenuItem("Open Arison", _open_window, default=True),
            pystray.MenuItem("Unload VRAM", _unload_vram),
            pystray.MenuItem("Emergency Stop", _emergency_stop),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", _quit_app),
        ),
    )
    threading.Thread(target=tray.run, name="arison-tray", daemon=True).start()

    webview.start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
