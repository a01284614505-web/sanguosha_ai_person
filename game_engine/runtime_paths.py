"""Separate immutable distributed assets from writable local player data."""
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parents[1]
_embedded_assets = None
_embedded_data = None


def configure(asset_root, data_root):
    """Configure once before starting the packaged, single-process runtime."""
    global _embedded_assets, _embedded_data
    assets, data = Path(asset_root).resolve(), Path(data_root).resolve()
    if not (assets / "frontend/index.html").is_file() or not (assets / "data/heroes.json").is_file():
        raise ValueError("安装包缺少网页或武将数据")
    if data == assets or assets in data.parents:
        raise ValueError("存档目录必须与安装资源分开")
    data.mkdir(parents=True, exist_ok=True)
    _embedded_assets, _embedded_data = assets, data


def embedded():
    return _embedded_assets is not None


def asset_root(project_root=None):
    return Path(project_root).resolve() if project_root else _embedded_assets or _SOURCE_ROOT


def writable_root(project_root=None):
    root = asset_root(project_root)
    return _embedded_data if root == _embedded_assets else root
