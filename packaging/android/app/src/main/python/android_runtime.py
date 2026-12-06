"""Connect the Android activity to the packaged Python engine."""
import asyncio
from pathlib import Path


def run(data_root, http_port, ws_port, ready):
    import game_server

    asset_root = Path(__file__).resolve().parent / 'sg_assets'
    game_server.configure_embedded_runtime(asset_root, Path(data_root))
    asyncio.run(game_server.main(host='127.0.0.1', http_port=http_port,
                                 ws_port=ws_port, ready=ready.run))
