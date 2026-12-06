"""Windows onedir launcher: serve the installed game on the loopback interface."""
import argparse
import asyncio
import os
import sys
import webbrowser
from pathlib import Path


def port_number(value):
    port = int(value)
    if not 1024 <= port < 65535:
        raise argparse.ArgumentTypeError("HTTP port must be 1024–65534")
    return port


def run():
    parser = argparse.ArgumentParser(description="三国杀酒馆 · Windows 单机版")
    parser.add_argument("--http-port", type=port_number, default=8888)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    assets = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    data = (args.data_dir or local / "SanguoshaTavern").expanduser().resolve()
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, str(assets))
    import game_server

    url = f"http://127.0.0.1:{args.http_port}/"

    def ready():
        print(f"SGS_READY {url}", flush=True)
        print("关闭此窗口会停止游戏服务。", flush=True)
        if not args.no_browser:
            try:
                if os.name == "nt":
                    os.startfile(url)
                else:
                    webbrowser.open(url)
            except (OSError, webbrowser.Error):
                print(f"无法自动打开浏览器，请手动访问 {url}", flush=True)

    try:
        game_server.configure_embedded_runtime(assets, data)
        game_server.configure_logging()
        asyncio.run(game_server.main(host="127.0.0.1", http_port=args.http_port,
                                     ws_port=args.http_port + 1, ready=ready))
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"无法启动：{exc}。请检查数据目录及 {args.http_port}/{args.http_port + 1} 端口。",
              file=sys.stderr, flush=True)
        if os.name == "nt" and not args.no_browser and sys.stdin.isatty():
            try:
                input("按回车退出…")
            except (EOFError, KeyboardInterrupt):
                pass
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
