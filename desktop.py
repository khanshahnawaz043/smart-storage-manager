import os
import socket
import threading
import time
import urllib.request

import webview

from app import create_app


def _find_free_port(preferred: int = 5050) -> int:
    """Use preferred port if free (avoids macOS AirPlay on 5000), else pick an ephemeral port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_server(url: str, timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                if resp.status < 500:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


def main() -> None:
    os.environ["SSM_DESKTOP_MODE"] = "1"
    preferred_port = int(os.environ.get("PORT", "5050"))
    port = _find_free_port(preferred_port)
    base_url = f"http://127.0.0.1:{port}"

    app = create_app()

    server_thread = threading.Thread(
        target=lambda: app.run(
            host="127.0.0.1",
            port=port,
            debug=False,
            use_reloader=False,
            threaded=True,
        ),
        daemon=True,
    )
    server_thread.start()

    _wait_for_server(f"{base_url}/welcome")

    webview.create_window(
        title="Smart Storage Manager",
        url=base_url,
        width=1160,
        height=780,
        min_size=(860, 620),
    )
    webview.start(private_mode=False)


if __name__ == "__main__":
    main()
