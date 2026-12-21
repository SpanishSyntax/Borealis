"""Safe AST rule evaluator for optional user-defined Borealis rules."""

from __future__ import annotations

import ast
import logging
import math
import operator
import random
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("borealis.rules")


class AttrDict(dict):
    """Dictionary subclass that allows safe attribute-style access (e.g. solar.elevation_deg)."""

    def __getattr__(self, name: str) -> Any:
        try:
            val = self[name]
            if isinstance(val, dict) and not isinstance(val, AttrDict):
                val = AttrDict(val)
                self[name] = val
            return val
        except KeyError:
            return None

    def __getitem__(self, key: str) -> Any:
        val = super().get(key)
        if isinstance(val, dict) and not isinstance(val, AttrDict):
            val = AttrDict(val)
            super().__setitem__(key, val)
        return val


_BIN_OPS: Dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS: Dict[type, Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

_CMP_OPS: Dict[type, Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}

_SAFE_FUNCS: Dict[str, Callable[..., Any]] = {
    "random": random.random,
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "len": len,
    "lower": lambda s: str(s).lower(),
}


def safe_eval_expr(expr: str, env: Dict[str, Any]) -> Any:
    """Safely evaluate a boolean/arithmetic rule expression without Python eval()."""
    tree = ast.parse(expr, mode="eval")

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in env:
                return env[node.id]
            if node.id in _SAFE_FUNCS:
                return _SAFE_FUNCS[node.id]
            return None
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                raise ValueError(f"Disallowed attribute access: {node.attr}")
            obj = _eval(node.value)
            if obj is None:
                return None
            if isinstance(obj, dict):
                val = obj.get(node.attr)
                return AttrDict(val) if isinstance(val, dict) else val
            if obj is math and hasattr(math, node.attr):
                return getattr(math, node.attr)
            raise ValueError(f"Disallowed attribute on {type(obj).__name__}: {node.attr}")
        if isinstance(node, ast.Subscript):
            obj = _eval(node.value)
            key = _eval(node.slice)
            return obj[key] if obj is not None else None
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                res: Any = True
                for v in node.values:
                    res = _eval(v)
                    if not res:
                        return res
                return res
            if isinstance(node.op, ast.Or):
                res = False
                for v in node.values:
                    res = _eval(v)
                    if res:
                        return res
                return res
        if isinstance(node, ast.UnaryOp):
            fn = _UNARY_OPS.get(type(node.op))
            if fn is None:
                raise ValueError(f"Unsupported unary op: {type(node.op).__name__}")
            return fn(_eval(node.operand))
        if isinstance(node, ast.BinOp):
            fn = _BIN_OPS.get(type(node.op))
            if fn is None:
                raise ValueError(f"Unsupported binary op: {type(node.op).__name__}")
            return fn(_eval(node.left), _eval(node.right))
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            for op_node, comp in zip(node.ops, node.comparators):
                right = _eval(comp)
                fn = _CMP_OPS.get(type(op_node))
                if fn is None:
                    raise ValueError(f"Unsupported compare op: {type(op_node).__name__}")
                if left is None or right is None:
                    if isinstance(op_node, (ast.Eq, ast.Is)):
                        ok = left is right
                    elif isinstance(op_node, (ast.NotEq, ast.IsNot)):
                        ok = left is not right
                    else:
                        return False
                else:
                    ok = fn(left, right)
                if not ok:
                    return False
                left = right
            return True
        if isinstance(node, ast.Call):
            fn = _eval(node.func)
            if not callable(fn):
                raise ValueError("Attempted to call non-callable in rule expression")
            args = [_eval(a) for a in node.args]
            return fn(*args)
        if isinstance(node, ast.List):
            return [_eval(el) for el in node.elts]
        if isinstance(node, ast.Tuple):
            return tuple(_eval(el) for el in node.elts)
        if isinstance(node, ast.Set):
            return {_eval(el) for el in node.elts}
        if isinstance(node, ast.IfExp):
            return _eval(node.body) if _eval(node.test) else _eval(node.orelse)
        raise ValueError(f"Unsupported expression node: {type(node).__name__}")

    return _eval(tree)


class Rule:
    """User-defined decision override rule with optional OKLab visual hints."""

    def __init__(
        self,
        name: str,
        when: str,
        mood: str,
        priority: int = 50,
        tags: Optional[List[str]] = None,
        weight: float = 1.0,
        description: str = "",
        brightness: Optional[float] = None,
        warmth: Optional[float] = None,
        chroma: Optional[float] = None,
        busyness: Optional[float] = None,
        palette: Optional[List[str]] = None,
    ) -> None:
        self.name = name
        self.when = when
        self.mood = mood
        self.priority = priority
        self.tags = tags or [mood]
        self.weight = weight
        self.description = description
        self.brightness = brightness
        self.warmth = warmth
        self.chroma = chroma
        self.busyness = busyness
        self.palette = list(palette) if palette else []

    def __repr__(self) -> str:
        return f"<Rule {self.name} (pri={self.priority}) -> {self.mood}>"


class RuleEvaluator:
    """Evaluates optional user-defined [[rules]] safely in priority order."""

    def __init__(self, rules: Optional[List[Rule]] = None) -> None:
        self.rules = sorted(rules or [], key=lambda r: r.priority, reverse=True)

    def _build_env(self, context: Dict[str, Any]) -> Dict[str, Any]:
        env: Dict[str, Any] = {"math": math}
        for key, value in context.items():
            env[key] = AttrDict(value) if isinstance(value, dict) else value
        for expected in (
            "location",
            "solar",
            "lunar",
            "weather",
            "air_quality",
            "space",
            "calendar",
            "system",
            "theme",
            "desktop",
            "audio",
            "music",
            "taste",
        ):
            env.setdefault(expected, AttrDict({}))
        return env

    def match_rules(self, context: Dict[str, Any]) -> List[Rule]:
        """Return all user rules matching context in descending priority order."""
        env = self._build_env(context)
        matched: List[Rule] = []
        for rule in self.rules:
            try:
                if bool(safe_eval_expr(rule.when, env)):
                    matched.append(rule)
            except Exception as exc:
                logger.warning(
                    "Rule '%s' failed to evaluate (%s): %s", rule.name, rule.when, exc
                )
        return matched

    def evaluate(self, context: Dict[str, Any]) -> Optional[Rule]:
        """Return highest-priority matching user rule, or None."""
        matched = self.match_rules(context)
        return matched[0] if matched else None
