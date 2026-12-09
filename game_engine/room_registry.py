"""In-memory waiting rooms; transport and game state remain separate."""

from dataclasses import dataclass, field
import hashlib
import hmac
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
    public: bool = False
    password_salt: bytes = field(default=b'', repr=False)
    password_hash: bytes = field(default=b'', repr=False)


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

    @staticmethod
    def _password(password):
        if not isinstance(password, str) or len(password) > 64:
            raise ValueError('房间密码须为 0 至 64 个字符')
        try:
            password.encode('utf-8')
        except UnicodeEncodeError:
            raise ValueError('房间密码包含无效字符') from None
        return password

    def create(self, connection, name, public=False, password=''):
        name = self._name(name)
        password = self._password(password)
        if type(public) is not bool:
            raise ValueError('房间公开状态无效')
        if connection in self.membership:
            raise ValueError('已经加入房间')
        if len(self.rooms) >= self.max_rooms:
            raise ValueError('房间已满')
        while True:
            code = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(8))
            if code not in self.rooms:
                break
        room = Room(code, connection, [Seat(connection, name)])
        room.public = public
        if password:
            room.password_salt = secrets.token_bytes(16)
            room.password_hash = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), room.password_salt, 100000)
        self.rooms[code] = room
        self.membership[connection] = code
        return room

    def join(self, connection, code, name, password=''):
        name = self._name(name)
        password = self._password(password)
        if connection in self.membership:
            raise ValueError('已经加入房间')
        room = self.rooms.get(str(code).strip().upper())
        if room is None or room.started:
            raise ValueError('房间不存在或已开局')
        if room.password_hash:
            candidate = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), room.password_salt, 100000)
            if not hmac.compare_digest(room.password_hash, candidate):
                raise ValueError('房间密码不正确')
        if len(room.seats) >= self.capacity:
            raise ValueError('房间已满')
        room.seats.append(Seat(connection, name))
        self.membership[connection] = room.code
        return room

    def public_rooms(self):
        return [{'code': room.code, 'host': room.seats[0].name,
                 'players': len(room.seats), 'capacity': self.capacity,
                 'password_required': bool(room.password_hash)}
                for room in self.rooms.values()
                if room.public and not room.started and room.seats]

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
