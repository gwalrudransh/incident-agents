from datetime import datetime

from incident_system.models import AgentError, TimelineEvent


def event(now: datetime, agent: str, kind: str, message: str) -> TimelineEvent:
    return TimelineEvent(at=now, agent=agent, kind=kind, message=message)


def error(now: datetime, agent: str, error_type: str, message: str, *,
          retryable: bool = False) -> AgentError:
    return AgentError(agent=agent, error_type=error_type, message=message, retryable=retryable,
                      at=now)
