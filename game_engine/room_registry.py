"""In-memory waiting rooms; transport and game state remain separate."""

from dataclasses import dataclass, field
import secrets
import string


@dataclass
class Seat:
    connection: object
    name: str
    ready: bool = False


@dataclass
class Room:
    code: str
    host: object
    seats: list[Seat] = field(default_factory=list)
    started: bool = False


class RoomRegistry:
    """A connection can occupy one waiting room and never selects another's seat."""

    def __init__(self, max_rooms=100, capacity=5):
        self.max_rooms = max_rooms
        self.capacity = capacity
        self.rooms: dict[str, Room] = {}
        self.membership: dict[object, str] = {}

    @staticmethod
    def _name(name):
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 24:
            raise ValueError('昵称须为 1 至 24 个字符')
        return name.strip()

    def _room_for(self, connection):
        room = self.rooms.get(self.membership.get(connection))
        if room is None:
            raise ValueError('尚未加入房间')
        return room

    def create(self, connection, name):
        name = self._name(name)
        if connection in self.membership:
            raise ValueError('已经加入房间')
        if len(self.rooms) >= self.max_rooms:
            raise ValueError('房间已满')
        while True:
            code = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(8))
            if code not in self.rooms:
                break
        room = Room(code, connection, [Seat(connection, name)])
        self.rooms[code] = room
        self.membership[connection] = code
        return room

    def join(self, connection, code, name):
        name = self._name(name)
        if connection in self.membership:
            raise ValueError('已经加入房间')
        room = self.rooms.get(str(code).strip().upper())
        if room is None or room.started:
            raise ValueError('房间不存在或已开局')
        if len(room.seats) >= self.capacity:
            raise ValueError('房间已满')
        room.seats.append(Seat(connection, name))
        self.membership[connection] = room.code
        return room

    def ready(self, connection, value):
        room = self._room_for(connection)
        if room.started or type(value) is not bool:
            raise ValueError('准备状态无效')
        next(seat for seat in room.seats if seat.connection is connection).ready = value
        return room

    def start(self, connection):
        room = self._room_for(connection)
        if room.host is not connection:
            raise ValueError('只有房主可以开局')
        if room.started or any(not s.ready for s in room.seats if s.connection is not room.host):
            raise ValueError('房间已开局或有玩家未准备')
        room.started = True
        return room

    def leave(self, connection):
        code = self.membership.pop(connection, None)
        room = self.rooms.get(code)
        if room is None:
            return None
        room.seats = [s for s in room.seats if s.connection is not connection]
        if not room.seats:
            del self.rooms[room.code]
            return None
        if room.host is connection:
            room.host = room.seats[0].connection
            room.seats[0].ready = False
        return room

    def close(self, room):
        """Close without transferring the host; return the still-connected seats."""
        self.rooms.pop(room.code, None)
        connected = [seat.connection for seat in room.seats if seat.connection is not None]
        for connection in connected:
            self.membership.pop(connection, None)
        return connected

    def snapshot(self, room, viewer):
        if self.membership.get(viewer) != room.code:
            raise ValueError('不属于此房间')
        return {'code': room.code, 'started': room.started, 'capacity': self.capacity,
                'you': next(i for i, s in enumerate(room.seats) if s.connection is viewer),
                'seats': [{'name': s.name, 'ready': s.ready, 'host': s.connection is room.host}
                          for s in room.seats]}
