# -*- coding: utf-8 -*-
"""计算器插件：用 AST 白名单安全求值，不执行任意代码。"""
import ast
import math
import operator

TOOLS = [{
    "name": "calculator",
    "description": "计算数学表达式，如 (128+64)*1.13、sqrt(2)、800*15%",
    "parameters": {"type": "object",
                   "properties": {"expression": {"type": "string"}},
                   "required": ["expression"]},
}]

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod, ast.Pow: operator.pow}
_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {"sqrt": math.sqrt, "abs": abs, "round": round, "sin": math.sin,
          "cos": math.cos, "tan": math.tan, "log": math.log,
          "log10": math.log10, "exp": math.exp, "floor": math.floor,
          "ceil": math.ceil, "min": min, "max": max}
_CONSTS = {"pi": math.pi, "e": math.e}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        return _BIN[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UN:
        return _UN[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id in _FUNCS:
        return _FUNCS[node.func.id](*[_eval(a) for a in node.args])
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    raise ValueError("表达式里有不支持的内容")


def calculator(args, ctx):
    expr = str(args.get("expression", "")).strip()
    if not expr:
        return "请给我要算的表达式。"
    cleaned = expr.replace("×", "*").replace("÷", "/").replace("^", "**") \
                  .replace("，", "").replace(",", "").replace(" ", "")
    # 百分比：15% -> (15/100)，但取模写法 a%b 保持原样很难区分，约定 % 后面跟运算符或结尾才是百分比
    import re
    cleaned = re.sub(r"(\d+(?:\.\d+)?)%(?=$|[+\-*/)])", r"(\1/100)", cleaned)
    try:
        value = _eval(ast.parse(cleaned, mode="eval"))
    except ZeroDivisionError:
        return "不能除以 0。"
    except Exception:
        return "算不了这个表达式：%s（支持 + - * / 括号 乘方 sqrt/sin/cos/log 百分比）" % expr
    if isinstance(value, float):
        value = round(value, 10)
        if value.is_integer():
            value = int(value)
    return "%s = %s" % (expr, value)


def call_tool(name, args, ctx):
    if name == "calculator":
        return calculator(args, ctx)
    return "未知工具：%s" % name
