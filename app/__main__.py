import argparse
from contextlib import contextmanager
import os
import socket
import sys
import threading
import time
import webbrowser

from . import create_app, plugins
from .config import ConfigError, load_dotenv, resolve_server


def port_is_free(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError:
            return False
    return True


@contextmanager
def running_server(app, host="127.0.0.1", port=0, threads=4):
    """Run Waitress in a background thread and close it cleanly on exit."""
    from waitress import create_server

    srv = create_server(app, host=host, port=port, threads=threads)
    bound_port = int(srv.effective_port)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    try:
        yield srv, bound_port
    finally:
        srv.close()
        thread.join(timeout=5.0)


def main(argv=None):
    p = argparse.ArgumentParser(prog="somaari-plan")
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("--dev", action="store_true", help="Flask debug server")
    p.add_argument("--desktop", action="store_true", help="Open standalone pywebview desktop window")
    p.add_argument("--web", action="store_true", help="Open on loopback in default browser")
    p.add_argument("--run-plugin", metavar="NAME", help="Run a plugin one-shot job and exit")
    p.add_argument("--force", action="store_true", help="Bypass schedule/state check for --run-plugin")
    p.add_argument("--dry-run", action="store_true", help="Preview --run-plugin output without sending")
    args = p.parse_args(argv)
    load_dotenv()

    if args.run_plugin:
        app = create_app()
        try:
            msg = plugins.run_once(app, args.run_plugin, force=args.force, dry_run=args.dry_run)
        except plugins.PluginError as e:
            sys.exit(f"somaari-plan: {e}")
        print(msg, flush=True)
        return 0

    try:
        host, port, threads = resolve_server(args.host, args.port)
    except ConfigError as e:
        sys.exit(f"somaari-plan: {e}")

    if args.desktop or args.web:
        app = create_app()
        bind_host = args.host or "127.0.0.1"
        bind_port = args.port if args.port is not None else 0
        with running_server(app, host=bind_host, port=bind_port, threads=threads) as (_srv, actual_port):
            url = f"http://{bind_host}:{actual_port}"
            if args.web:
                print(f"somaari-plan on {url} (Ctrl+C to stop)", flush=True)
                webbrowser.open(url)
                try:
                    while True:
                        time.sleep(1.0)
                except KeyboardInterrupt:
                    return 0

            try:
                import webview
            except ImportError:
                sys.exit("somaari-plan: --desktop requires pywebview (uv sync --extra desktop).")

            webview.create_window(
                "somaari-plan",
                url,
                width=1440,
                height=900,
                min_size=(780, 580),
            )
            webview.start(gui="gtk" if sys.platform != "win32" else "edgechromium")
        return 0

    # The Flask reloader's child re-runs main() while the parent holds the port.
    reloader_child = os.environ.get("WERKZEUG_RUN_MAIN") == "true"
    if not reloader_child and not port_is_free(host, port):
        sys.exit(
            f"somaari-plan: port {port} is already in use. Pick another with "
            f"--port, SOMAARI_PORT or [server] port in config.toml."
        )
    app = create_app()
    print(f"somaari-plan on http://{host}:{port}", flush=True)
    for name in app.config["PLUGINS"]:
        print(f"somaari-plan: plugin {name} loaded", flush=True)
    # Plugin services (D-21) run in the serving process only: not in the --dev reloader parent.
    if not args.dev or reloader_child:
        plugins.start_services(app)
    if args.dev:
        app.run(host=host, port=port, debug=True, load_dotenv=False)  # .env already loaded above
    else:
        from waitress import serve
        serve(app, host=host, port=port, threads=threads)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
