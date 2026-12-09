"""Build a multiplayer table with host-authorized filler AI settings."""
import math
import os
from urllib.parse import urlsplit

from .main_engine import MainEngine
from .protocol import PROVIDERS


def validate_ai_config(raw):
    if not isinstance(raw, dict) or set(raw) - {'provider', 'model', 'api_key', 'api_url', 'temperature', 'thinking'}:
        raise ValueError('AI配置字段无效')
    providers = {p['value']: p for p in PROVIDERS}
    provider = raw.get('provider', 'deepseek')
    if not isinstance(provider, str) or provider not in providers:
        raise ValueError('AI供应商无效')
    model = raw.get('model', providers[provider]['default_model'])
    key = raw.get('api_key', '')
    url = raw.get('api_url', '')
    if (not isinstance(model, str) or not model.strip() or len(model) > 200
            or any(ord(c) < 32 or ord(c) == 127 for c in model)):
        raise ValueError('AI模型无效')
    if (not isinstance(key, str) or len(key) > 4096
            or any(ord(c) < 32 or ord(c) == 127 for c in key)):
        raise ValueError('AI密钥无效')
    if not isinstance(url, str) or len(url) > 2048:
        raise ValueError('AI地址无效')
    if url:
        try:
            parsed = urlsplit(url)
            valid_url = (parsed.scheme == 'https' and bool(parsed.hostname)
                         and parsed.username is None and parsed.password is None
                         and not parsed.query and not parsed.fragment
                         and '?' not in url and '#' not in url
                         and not any(ord(c) <= 32 or ord(c) == 127 for c in url)
                         and (parsed.port is None or 1 <= parsed.port <= 65535))
        except ValueError:
            valid_url = False
        allowed = os.environ.get('SANGUOSHA_ROOM_ALLOWED_API_URL', '')
        if not valid_url or url not in (providers[provider]['default_url'], allowed):
            raise ValueError('AI地址未获服务器授权')
    if key and any(key in value for value in (model, provider, url or providers[provider]['default_url'])):
        raise ValueError('AI配置字段无效')
    temperature = raw.get('temperature', 0.8)
    if type(temperature) not in (int, float) or not math.isfinite(temperature) or not 0 <= temperature <= 2:
        raise ValueError('AI温度无效')
    thinking = raw.get('thinking', False)
    if not isinstance(thinking, bool):
        raise ValueError('AI思考选项无效')
    return {'provider': provider, 'model': model, 'api_key': key,
            'api_url': url or providers[provider]['default_url'],
            'temperature': temperature, 'thinking': thinking}


def create_table(room, ai_config=None):
    if not room.seats or len(room.seats) > 5:
        raise ValueError('房间席位数量无效')
    names = [seat.name for seat in room.seats]
    others = [{'name': names[i] if i < len(names) else f'规则AI{i}',
               'api_key': ''} for i in range(1, 5)]
    config = MainEngine.normalize_config({
        'mode': '5人身份局', 'hero_draft': 'standard',
        'player': {'name': names[0], 'is_ai': False},
        'ais': others, 'chat_level': 'quiet',
    })
    for index, ai in enumerate(config['ais'], start=1):
        ai['api_key'] = ''
        if index >= len(names) and ai_config is not None:
            ai.update(ai_config)
            if ai_config['api_key'] and ai_config['api_key'] != 'test_key':
                ai['name'] = f'模型AI{index}'
    engine = MainEngine(config)
    engine.multiplayer_mode = True
    for player in engine.game_state.players[1:len(names)]:
        player.is_ai = False
        player.ai_config = {}
    controllers = {seat.connection: engine.game_state.players[i].id
                   for i, seat in enumerate(room.seats)}
    return engine, controllers
