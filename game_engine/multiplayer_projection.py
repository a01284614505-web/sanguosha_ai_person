"""Project a limited set of engine events to one authenticated player.

Unknown events are deliberately withheld until their payload is reviewed.
"""
from .card_knowledge import sees_move_face
from .protocol import ENGINE_EVENT, ENGINE_EVENT_MAP
from .seats import seat_of


def project_event(engine, viewer_id, event, data):
    if viewer_id not in {p.id for p in engine.game_state.players if not p.is_ai}:
        return None
    payload = dict(data)
    if event == ENGINE_EVENT.STATE_CHANGED:
        payload = {'state': engine.serialize(viewer_id=viewer_id)}
    elif event in (ENGINE_EVENT.YOUR_TURN, ENGINE_EVENT.REQUIRE_RESPONSE,
                   ENGINE_EVENT.SELECTION_RESULT, ENGINE_EVENT.ACTION_RESULT):
        if payload.get('player_id') != viewer_id:
            return None
    elif event == ENGINE_EVENT.CARD_MOVE:
        move = dict(payload.get('move') or {})
        src = (move.get('from_owner'), move.get('from_zone'))
        dst = (move.get('to_owner'), move.get('to_zone'))
        if not sees_move_face(viewer_id, src, dst, move.get('visibility')):
            move['card_id'] = None
        payload['move'] = move
    elif event == ENGINE_EVENT.CARD_ANIMATION:
        payload.pop('await_ui', None)
        if payload.get('event_kind') == 'draw' and payload.get('actor_id') != viewer_id:
            payload['cards'] = None
        return {'type': 'event_notification', **payload}
    elif event == ENGINE_EVENT.EVENT_NOTIFICATION and payload.get('event_kind') == 'phase':
        payload = {key: payload[key] for key in ('event_kind', 'player_id', 'player_name', 'phase', 'skipped') if key in payload}
    elif event == ENGINE_EVENT.CHAT:
        payload = {key: payload[key] for key in ('message', 'from_id', 'kind', 'ts') if key in payload}
        source = data.get('from_id')
        payload['from'] = str(data.get('from_', ''))[:100]
        payload['seat'] = seat_of(engine.game_state, source) if type(source) is int else None
        payload['is_self'] = source == viewer_id
    else:
        return None
    return {'type': ENGINE_EVENT_MAP.get(event, event), **payload}
