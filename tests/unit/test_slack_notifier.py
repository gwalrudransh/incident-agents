import httpx

from incident_system.notify.service import Notification, SlackNotifier

N = Notification(incident_id="inc-1", kind="opened", team="platform", target="Ada",
                 text="orders-svc is down", url="http://dash/#inc-1")


async def test_posts_text_and_an_open_button_and_reports_success() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, text="ok")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await SlackNotifier("https://hooks.example/x", http).send(N) is True
    body = seen[0].read().decode()
    assert "orders-svc is down" in body and "http://dash/#inc-1" in body


async def test_a_refusal_or_an_outage_is_a_failed_delivery_not_an_exception() -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda r: httpx.Response(404, text="no_service"))) as http:
        assert await SlackNotifier("https://hooks.example/x", http).send(N) is False

    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    async with httpx.AsyncClient(transport=httpx.MockTransport(boom)) as http:
        assert await SlackNotifier("https://hooks.example/x", http).send(N) is False
