"""Jalankan KRTI GCS:  python -m krti_gcs  [--port 8000] [--no-browser] [--connect COM5]"""
from __future__ import annotations

import argparse
import logging
import threading
import webbrowser


def main() -> None:
    ap = argparse.ArgumentParser(prog="krti-gcs", description="KRTI GCS & Preset Manager")
    ap.add_argument("--host", default="127.0.0.1", help="alamat server (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true", help="jangan buka browser otomatis")
    ap.add_argument("--connect", help="langsung hubungkan ke perangkat (mis. COM5, udp:0.0.0.0:14550)")
    ap.add_argument("--baud", type=int)
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    import uvicorn

    from .api.app import create_app

    app = create_app()
    if args.connect:
        app.state.ctx.conn.connect(args.connect, args.baud)
    url = f"http://{args.host}:{args.port}"
    print(f"KRTI GCS berjalan di {url}  (API docs: {url}/docs). Tekan Ctrl+C untuk berhenti.")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info" if args.debug else "warning")


if __name__ == "__main__":
    main()
