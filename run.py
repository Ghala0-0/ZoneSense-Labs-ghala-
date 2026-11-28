"""ZoneSense server entrypoint supporting HTTP (local dev) and TLS 1.2+ HTTPS (NFR13)."""

from __future__ import annotations

import os
import ssl

from zonesense.app import create_app

app = create_app()


def _build_ssl_context() -> ssl.SSLContext | None:
    cert = os.getenv("TLS_CERT_PATH")
    key = os.getenv("TLS_KEY_PATH")
    if cert and key and os.path.exists(cert) and os.path.exists(key):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2  # NFR13: TLS 1.2 or higher
        ctx.load_cert_chain(certfile=cert, keyfile=key)
        return ctx
    return None


def _find_available_port(host: str, preferred_port: int) -> int:
    import socket

    for port in range(preferred_port, preferred_port + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred_port


if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    preferred_port = int(os.getenv("PORT", "5000"))
    port = _find_available_port(host, preferred_port)
    ssl_ctx = _build_ssl_context()
    scheme = "https" if ssl_ctx else "http"
    print(f"ZoneSense running at {scheme}://localhost:{port}", flush=True)
    app.run(host=host, port=port, debug=False, ssl_context=ssl_ctx)
