"""Service dependency map of the demo system: caller -> what it calls."""

DEPENDENCIES: dict[str, list[str]] = {
    "shop-api": ["orders-svc", "payments-svc"],
    "orders-svc": ["postgres"],
    "payments-svc": ["upstream"],
}
SERVICES = ["shop-api", "orders-svc", "payments-svc"]


def upstream_of(service: str) -> list[str]:
    """Everything `service` depends on, transitively."""
    seen: list[str] = []
    stack = list(DEPENDENCIES.get(service, []))
    while stack:
        s = stack.pop(0)
        if s not in seen:
            seen.append(s)
            stack.extend(DEPENDENCIES.get(s, []))
    return seen


def is_upstream(component: str, of_service: str) -> bool:
    return component in upstream_of(of_service)
