
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class HealthHandler(BaseHTTPRequestHandler):
    bot = None

    def do_GET(self):
        if self.path == "/healthz":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")
            return

        if self.path == "/readyz":
            ready = (
                self.bot is not None
                and self.bot.is_ready()
                and not self.bot.is_closed()
            )

            self.send_response(200 if ready else 503)
            self.end_headers()
            self.wfile.write(b"READY" if ready else b"NOT READY")
            return

        self.send_response(404)
        self.end_headers()

    def log_message(self, format, *args):
        pass


def start_health_server(bot, port=8080):
    handler = type(
        "BotHealthHandler",
        (HealthHandler,),
        {"bot": bot}
    )

    server = ThreadingHTTPServer(
        ("0.0.0.0", port),
        handler
    )

    thread = threading.Thread(
        target=server.serve_forever,
        daemon=True
    )
    thread.start()

    return server
