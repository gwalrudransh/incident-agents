from incident_system.notify.service import Notification


class FakeNotifier:
    def __init__(self, ok: bool = True) -> None:
        self.sent: list[Notification] = []
        self.ok = ok

    async def send(self, n: Notification) -> bool:
        self.sent.append(n)
        return self.ok
