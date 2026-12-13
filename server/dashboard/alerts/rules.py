import operator
import string
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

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

    @model_validator(mode="after")
    def validate_rule(self) -> "ThresholdRule":
        if ":" in self.key:
            raise ValueError(f"rule key {self.key!r} must not contain ':'")
        guard = (self.when_series, self.when_op, self.when_value)
        if any(part is not None for part in guard) and any(part is None for part in guard):
            raise ValueError(f"rule {self.key}: when_series, when_op and when_value must be set together")
        for _, field_name, format_spec, conversion in string.Formatter().parse(self.message):
            if field_name not in (None, "value") or format_spec or conversion:
                raise ValueError(f"rule {self.key}: message may only use the plain {{value}} placeholder")
        try:
            self.render(0)
        except (KeyError, IndexError, ValueError) as error:
            raise ValueError(f"rule {self.key}: invalid message ({type(error).__name__})") from None
        return self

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
    fired_silent: bool = False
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
