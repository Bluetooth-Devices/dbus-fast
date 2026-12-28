import asyncio

from dbus_fast import Message
from dbus_fast.aio.message_bus import _MessageWriter


class FakeSocket:
    def __init__(self, actions):
        self.actions = list(actions)

    def send(self, data):
        action = self.actions.pop(0)
        if isinstance(action, BaseException):
            raise action
        if action is None:
            return len(data)
        return min(action, len(data))


class FakeLoop:
    def __init__(self):
        self.writers = {}
        self.added = []
        self.removed = []

    def add_writer(self, fd, callback):
        self.writers[fd] = callback
        self.added.append(fd)

    def remove_writer(self, fd):
        self.writers.pop(fd, None)
        self.removed.append(fd)


class FakeBus:
    def __init__(self, loop, sock):
        self.unique_name = ":1.1"
        self._negotiate_unix_fd = False
        self._sock = sock
        self._loop = loop
        self._fd = 7
        self._user_disconnect = False
        self._disconnected = False
        self.finalized = []

    @property
    def connected(self):
        return not (
            self.unique_name is None or self._disconnected or self._user_disconnect
        )

    def _finalize(self, err=None):
        self._disconnected = True
        self.finalized.append(err)


def _message():
    return Message(path="/a", interface="a.b", member="C", serial=1)


def test_blocking_io_keeps_writer_and_resumes():
    async def run():
        loop = asyncio.get_running_loop()
        sock = FakeSocket(
            [4, BlockingIOError(11, "Resource temporarily unavailable"), None, None]
        )
        fake_loop = FakeLoop()
        bus = FakeBus(fake_loop, sock)
        writer = _MessageWriter(bus)
        first = loop.create_future()
        second = loop.create_future()

        writer.messages.append((bytearray(b"a" * 10), None, first))
        writer.write_callback(remove_writer=False)
        assert writer.offset == 4
        assert writer.buf is not None

        writer.schedule_write(_message(), second)

        assert bus.finalized == []
        assert bus.connected
        assert not first.done()
        assert not second.done()
        assert writer.offset == 4
        assert fake_loop.writers.get(7) == writer.write_callback

        fake_loop.writers[7]()

        assert first.result() is None
        assert second.result() is None
        assert writer.buf is None
        assert 7 not in fake_loop.writers

    asyncio.run(run())


def test_write_failure_does_not_add_writer_after_finalize():
    async def run():
        loop = asyncio.get_running_loop()
        sock = FakeSocket([OSError(9, "Bad file descriptor")])
        fake_loop = FakeLoop()
        bus = FakeBus(fake_loop, sock)
        writer = _MessageWriter(bus)
        future = loop.create_future()

        writer.schedule_write(_message(), future)

        assert bus._disconnected
        assert len(bus.finalized) == 1
        assert isinstance(future.exception(), OSError)
        assert fake_loop.added == []

    asyncio.run(run())
