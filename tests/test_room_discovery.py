import asyncio
import json

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from game_engine.room_registry import RoomRegistry
from multiplayer_server import RoomOnlyServer


def test_public_room_listing_and_password():
    registry = RoomRegistry()
    host, guest, private_host = object(), object(), object()
    room = registry.create(host, 'Host', public=True, password='秘密')
    private = registry.create(private_host, 'Private')
    listing = registry.public_rooms()
    assert listing == [{'code': room.code, 'host': 'Host', 'players': 1,
                        'capacity': 5, 'password_required': True}]
    assert private.code not in str(listing) and '秘密' not in str(listing)
    with pytest.raises(ValueError, match='密码'):
        registry.join(guest, room.code, 'Guest', 'wrong')
    assert guest not in registry.membership
    registry.join(guest, room.code, 'Guest', '秘密')
    assert registry.public_rooms()[0]['players'] == 2
    registry.ready(guest, True)
    registry.start(host)
    assert not registry.public_rooms()


def test_public_room_protocol_over_real_websockets():
    async def scenario():
        server = RoomOnlyServer()
        async with serve(server.handle, '127.0.0.1', 0) as listener:
            port = listener.sockets[0].getsockname()[1]
            async with connect(f'ws://127.0.0.1:{port}') as host, connect(f'ws://127.0.0.1:{port}') as guest:
                async def send(ws, value):
                    await ws.send(json.dumps(value))

                async def recv(ws):
                    return json.loads(await asyncio.wait_for(ws.recv(), 3))

                await send(host, {'type': 'room_create', 'name': 'Host', 'public': True, 'password': 'abc'})
                room = (await recv(host))['room']
                await send(guest, {'type': 'room_list'})
                listing = await recv(guest)
                assert listing['rooms'][0]['code'] == room['code']
                assert listing['rooms'][0]['password_required'] is True
                await send(guest, {'type': 'room_join', 'name': 'Guest', 'code': room['code'], 'password': 'bad'})
                assert (await recv(guest))['type'] == 'error'
                await send(guest, {'type': 'room_join', 'name': 'Guest', 'code': room['code'], 'password': 'abc'})
                assert (await recv(host))['type'] == 'room_state'
                assert (await recv(guest))['room']['you'] == 1

    asyncio.run(scenario())
