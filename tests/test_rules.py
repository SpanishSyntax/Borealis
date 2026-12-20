"""Tests for Borealis safe AST rules engine and AttrDict context."""

from borealis.rules.evaluator import AttrDict, Rule, RuleEvaluator


def test_attr_dict():
    d = AttrDict({"solar": {"elevation_deg": 15.5}, "mode": "dark"})
    assert d.mode == "dark"
    assert d.solar.elevation_deg == 15.5
    assert d["solar"]["elevation_deg"] == 15.5
    assert d.nonexistent is None


def test_rule_evaluator_matching_and_priority():
    r1 = Rule(
        name="night_rule",
        when="solar.elevation_deg < 0",
        mood="night",
        priority=100,
        tags=["night", "dark"],
    )
    r2 = Rule(
        name="day_rule",
        when="solar.elevation_deg >= 0",
        mood="daylight",
        priority=50,
        tags=["day", "bright"],
    )
    evaluator = RuleEvaluator([r2, r1])
    assert evaluator.rules[0].name == "night_rule"

    matched_night = evaluator.evaluate({"solar": {"elevation_deg": -10.0}})
    assert matched_night is not None
    assert matched_night.name == "night_rule"

    matched_day = evaluator.evaluate({"solar": {"elevation_deg": 25.0}})
    assert matched_day is not None
    assert matched_day.name == "day_rule"


def test_rule_evaluator_empty_returns_none():
    evaluator = RuleEvaluator([])
    assert evaluator.evaluate({"solar": {"elevation_deg": -15.0}}) is None
