import pytest

from dashboard.alerts.rules import DEFAULT_RULES, ThresholdRule, evaluate_rule
from dashboard.plugins.server import ServerPlugin


def rule(**overrides) -> ThresholdRule:
    fields = dict(key="k", series="s", op=">", value=10, severity="warning", message="v={value}")
    return ThresholdRule(**{**fields, **overrides})


@pytest.mark.parametrize(
    "op, value, expected",
    [(">", 10, False), (">", 11, True), (">=", 10, True), ("<", 10, False), ("<", 9, True), ("<=", 10, True)],
)
def test_operators(op, value, expected):
    assert evaluate_rule(rule(op=op), {"s": value}) is expected


def test_missing_series_is_not_evaluable():
    assert evaluate_rule(rule(), {}) is None


def test_guard_must_hold_to_breach():
    guarded = rule(when_series="g", when_op=">", when_value=0)
    assert evaluate_rule(guarded, {"s": 50, "g": 1}) is True
    assert evaluate_rule(guarded, {"s": 50, "g": 0}) is False
    assert evaluate_rule(guarded, {"s": 50}) is None


def test_defaults_keys_and_series_exist_in_server_plugin(host_a):
    names = {point.series for point in ServerPlugin(*host_a).collect(1000.0)}
    assert {rule.key for rule in DEFAULT_RULES} == {
        "disk_high",
        "memory_low",
        "swap_high",
        "memory_pressure",
        "battery_low",
        "battery_critical",
    }
    assert {rule.series for rule in DEFAULT_RULES} <= names


def test_defaults_fire_on_a_stressed_snapshot():
    stressed = {
        "server.disk.root.used_percent": 90,
        "server.memory.available_percent": 5,
        "server.swap.used_percent": 60,
        "server.pressure.memory.some_avg10": 9,
        "server.battery.percent": 2,
    }
    fired = {rule.key for rule in DEFAULT_RULES if evaluate_rule(rule, stressed)}
    assert fired == {r.key for r in DEFAULT_RULES}


def test_defaults_quiet_on_healthy_snapshot():
    healthy = {
        "server.disk.root.used_percent": 50,
        "server.memory.available_percent": 60,
        "server.swap.used_percent": 0,
        "server.pressure.memory.some_avg10": 0.1,
        "server.battery.percent": 100,
    }
    assert not [rule.key for rule in DEFAULT_RULES if evaluate_rule(rule, healthy)]


def test_message_formats_value():
    assert rule().render(12.34) == "v=12.3"
