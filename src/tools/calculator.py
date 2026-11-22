"""calculator tool: safe arithmetic (AST-based, no eval of arbitrary code)."""

import ast
import operator

from pydantic import BaseModel, Field

from src.tools.base import Tool, ToolResult

_BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


class CalculatorArgs(BaseModel):
    expression: str = Field(max_length=200, description="Arithmetic expression, e.g. '(120-95)/95*100'")


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent too large")
        return _BIN[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))
    raise ValueError("Only numbers and + - * / ** % // are allowed")


def safe_eval(expression: str) -> float:
    return _eval(ast.parse(expression, mode="eval").body)


def _calculate(expression: str) -> ToolResult:
    return ToolResult({"expression": expression, "result": safe_eval(expression)})


calculator_tool = Tool(
    name="calculator",
    description="Evaluate an arithmetic expression (percentages, growth rates, ratios).",
    args_model=CalculatorArgs,
    func=_calculate,
)
