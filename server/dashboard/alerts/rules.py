import operator
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

Severity = Literal["warning", "critical"]
Comparison = Literal[">", ">=", "<", "<="]

COMPARATORS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le}


class ThresholdRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    series: str
    op: Comparison
    value: float
    sustained: int = 1
    severity: Severity
    message: str
    when_series: str | None = None
    when_op: Comparison | None = None
    when_value: float | None = None

    def render(self, value: float) -> str:
        return self.message.format(value=f"{value:.1f}")


@dataclass
class AlertSignal:
    key: str
    firing: bool
    severity: Severity
    message: str


@dataclass
class AlertState:
    key: str
    severity: Severity
    message: str
    since: float
    resolved_at: float | None = None
    sent_fire: bool = False
    sent_resolve: bool = False
    id: int | None = None


@dataclass
class AlertEvent:
    kind: Literal["fire", "resolve"]
    state: AlertState


def evaluate_rule(rule: ThresholdRule, latest: dict[str, float]) -> bool | None:
    value = latest.get(rule.series)
    if value is None:
        return None
    if rule.when_series is not None:
        guard = latest.get(rule.when_series)
        if guard is None:
            return None
        if not COMPARATORS[rule.when_op](guard, rule.when_value):
            return False
    return COMPARATORS[rule.op](value, rule.value)


# server.battery.percent has no discharging companion series, so the battery rules carry no discharge guard
DEFAULT_RULES = [
    ThresholdRule(key="disk_high", series="server.disk.root.used_percent", op=">", value=85,
                  severity="warning", message="Root disk {value}% used"),
    ThresholdRule(key="memory_low", series="server.memory.available_percent", op="<", value=10, sustained=2,
                  severity="warning", message="Memory available {value}%"),
    ThresholdRule(key="swap_high", series="server.swap.used_percent", op=">", value=50, sustained=2,
                  severity="warning", message="Swap {value}% used"),
    ThresholdRule(key="memory_pressure", series="server.pressure.memory.some_avg10", op=">", value=5,
                  sustained=2, severity="warning", message="Memory pressure avg10 {value}"),
    ThresholdRule(key="battery_low", series="server.battery.percent", op="<", value=15, sustained=2,
                  severity="warning", message="Battery {value}%"),
    ThresholdRule(key="battery_critical", series="server.battery.percent", op="<", value=3,
                  severity="critical", message="Battery {value}%"),
]
