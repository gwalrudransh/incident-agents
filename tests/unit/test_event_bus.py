from incident_system.api.events import EventBus


def test_slow_subscriber_keeps_latest_events_without_growing() -> None:
    bus = EventBus(max_queued=3)
    q = bus.subscribe("inc-1")
    for i in range(5):
        bus.publish("inc-1", {"n": i})
    assert q.qsize() == 3
    assert [q.get_nowait()["n"] for _ in range(3)] == [2, 3, 4]
