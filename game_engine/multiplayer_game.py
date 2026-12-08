"""Build a multiplayer table without accepting client-controlled AI credentials."""
from .main_engine import MainEngine


def create_table(room):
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
    # Do not inherit a server operator's default model key for filler seats.
    for ai in config['ais']:
        ai['api_key'] = ''
    engine = MainEngine(config)
    engine.multiplayer_mode = True
    for player in engine.game_state.players[1:len(names)]:
        player.is_ai = False
        player.ai_config = {}
    controllers = {seat.connection: engine.game_state.players[i].id
                   for i, seat in enumerate(room.seats)}
    return engine, controllers
