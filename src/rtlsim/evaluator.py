"""rtl_lite_sim フェーズ1: 組み合わせ回路(assignのみ)の評価器。"""
from __future__ import annotations

from .ast_nodes import (
    Assign,
    BinOp,
    BitSelect,
    BlockingAssign,
    CaseStmt,
    Concat,
    ConcatLValue,
    Expr,
    ForStmt,
    IfStmt,
    IndexedPartSelect,
    LValue,
    NonblockingAssign,
    Number,
    PartSelect,
    ReductionOp,
    Replication,
    SignalRef,
    SignedCast,
    UnsignedCast,
    Clog2,
    Stmt,
    Ternary,
    UnaryOp,
)


class CombinationalLoopError(Exception):
    """assign文が循環依存している場合に送出する。"""


class MultipleDriversError(Exception):
    """同一信号がassignとalways_ffの両方、または複数のalways_ffから駆動されている場合に送出する。"""


def _mask(value: int, width: int) -> int:
    return value & ((1 << width) - 1)


def clog2(value: int) -> int:
    """$clog2: value を表すのに必要なアドレスビット数（ceil(log2(value))。0 と 1 は 0）。"""
    return (value - 1).bit_length() if value > 1 else 0


def collect_signal_refs(expr: Expr) -> set[str]:
    """式が参照する信号名を再帰的に収集する。"""
    if isinstance(expr, SignalRef):
        return {expr.name}
    if isinstance(expr, Number):
        return set()
    if isinstance(expr, BinOp):
        return collect_signal_refs(expr.left) | collect_signal_refs(expr.right)
    if isinstance(expr, UnaryOp):
        return collect_signal_refs(expr.operand)
    if isinstance(expr, ReductionOp):
        return collect_signal_refs(expr.operand)
    if isinstance(expr, SignedCast):
        return collect_signal_refs(expr.operand)
    if isinstance(expr, UnsignedCast):
        return collect_signal_refs(expr.operand)
    if isinstance(expr, Clog2):
        return collect_signal_refs(expr.operand)
    if isinstance(expr, Ternary):
        return (
            collect_signal_refs(expr.cond)
            | collect_signal_refs(expr.then_expr)
            | collect_signal_refs(expr.else_expr)
        )
    if isinstance(expr, Concat):
        refs: set[str] = set()
        for part in expr.parts:
            refs |= collect_signal_refs(part)
        return refs
    if isinstance(expr, Replication):
        refs = collect_signal_refs(expr.count)
        for part in expr.parts:
            refs |= collect_signal_refs(part)
        return refs
    if isinstance(expr, BitSelect):
        return collect_signal_refs(expr.base) | collect_signal_refs(expr.index)
    if isinstance(expr, PartSelect):
        return collect_signal_refs(expr.base)
    if isinstance(expr, IndexedPartSelect):
        return collect_signal_refs(expr.base) | collect_signal_refs(expr.index) | collect_signal_refs(expr.width)
    raise TypeError(f"unknown expression node: {expr!r}")


def expr_width(expr: Expr, widths: dict[str, int]) -> int:
    """concat/replicationの評価に必要なビット幅を推論する（フェーズ1の簡易ルール）。"""
    if isinstance(expr, Number):
        return expr.width if expr.width is not None else 32
    if isinstance(expr, SignalRef):
        return widths[expr.name]
    if isinstance(expr, PartSelect):
        return expr.msb - expr.lsb + 1
    if isinstance(expr, IndexedPartSelect):
        return expr.width.value if isinstance(expr.width, Number) else 32
    if isinstance(expr, BitSelect):
        return 1
    if isinstance(expr, ReductionOp):
        return 1
    if isinstance(expr, SignedCast):
        return expr_width(expr.operand, widths)
    if isinstance(expr, UnsignedCast):
        return expr_width(expr.operand, widths)
    if isinstance(expr, Clog2):
        return 32
    if isinstance(expr, UnaryOp):
        return 1 if expr.op == "!" else expr_width(expr.operand, widths)
    if isinstance(expr, BinOp):
        if expr.op in {"&&", "||", "==", "!=", "<", "<=", ">", ">="}:
            return 1
        return max(expr_width(expr.left, widths), expr_width(expr.right, widths))
    if isinstance(expr, Ternary):
        return max(expr_width(expr.then_expr, widths), expr_width(expr.else_expr, widths))
    if isinstance(expr, Concat):
        return sum(expr_width(part, widths) for part in expr.parts)
    if isinstance(expr, Replication):
        if not isinstance(expr.count, Number):
            raise ValueError("replicationの繰り返し数はリテラルである必要があります")
        return expr.count.value * sum(expr_width(part, widths) for part in expr.parts)
    raise ValueError(f"ビット幅を推論できない式です: {expr!r}")


def eval_expr(expr: Expr, env: dict, widths: dict[str, int]) -> int:
    if isinstance(expr, Number):
        return expr.value if expr.width is None else _mask(expr.value, expr.width)
    if isinstance(expr, SignalRef):
        return env[expr.name]
    if isinstance(expr, BinOp):
        left = eval_expr(expr.left, env, widths)
        right = eval_expr(expr.right, env, widths)
        return _eval_binop(expr.op, left, right)
    if isinstance(expr, UnaryOp):
        value = eval_expr(expr.operand, env, widths)
        if expr.op == "~":
            return _mask(~value, expr_width(expr.operand, widths))
        if expr.op == "!":
            return 0 if value != 0 else 1
        if expr.op == "-":
            return -value
        raise ValueError(f"unknown unary operator: {expr.op}")
    if isinstance(expr, ReductionOp):
        value = eval_expr(expr.operand, env, widths)
        width = expr_width(expr.operand, widths)
        masked = _mask(value, width)
        if expr.op == "|":
            return 1 if masked != 0 else 0
        if expr.op == "&":
            return 1 if masked == ((1 << width) - 1) else 0
        if expr.op == "^":
            return masked.bit_count() & 1
        raise ValueError(f"unknown reduction operator: {expr.op}")
    if isinstance(expr, SignedCast):
        width = expr_width(expr.operand, widths)
        value = _mask(eval_expr(expr.operand, env, widths), width)
        sign_bit = 1 << (width - 1)
        return value - (1 << width) if value & sign_bit else value
    if isinstance(expr, UnsignedCast):
        width = expr_width(expr.operand, widths)
        return _mask(eval_expr(expr.operand, env, widths), width)
    if isinstance(expr, Clog2):
        width = expr_width(expr.operand, widths)
        return clog2(_mask(eval_expr(expr.operand, env, widths), width))
    if isinstance(expr, Ternary):
        cond = eval_expr(expr.cond, env, widths)
        branch = expr.then_expr if cond != 0 else expr.else_expr
        return eval_expr(branch, env, widths)
    if isinstance(expr, Concat):
        result = 0
        for part in expr.parts:
            width = expr_width(part, widths)
            value = _mask(eval_expr(part, env, widths), width)
            result = (result << width) | value
        return result
    if isinstance(expr, Replication):
        count = expr.count.value
        chunk_width = sum(expr_width(part, widths) for part in expr.parts)
        chunk = 0
        for part in expr.parts:
            width = expr_width(part, widths)
            value = _mask(eval_expr(part, env, widths), width)
            chunk = (chunk << width) | value
        result = 0
        for _ in range(count):
            result = (result << chunk_width) | chunk
        return result
    if isinstance(expr, BitSelect):
        if isinstance(expr.base, SignalRef) and isinstance(env.get(expr.base.name), list):
            index = eval_expr(expr.index, env, widths)
            memory = env[expr.base.name]
            return memory[index] if 0 <= index < len(memory) else 0
        base = eval_expr(expr.base, env, widths)
        index = eval_expr(expr.index, env, widths)
        return (base >> index) & 1
    if isinstance(expr, PartSelect):
        base = eval_expr(expr.base, env, widths)
        width = expr.msb - expr.lsb + 1
        return _mask(base >> expr.lsb, width)
    if isinstance(expr, IndexedPartSelect):
        base = eval_expr(expr.base, env, widths)
        index = eval_expr(expr.index, env, widths)
        width = eval_expr(expr.width, env, widths)
        lsb = index if expr.direction == "+:" else index - width + 1
        return _mask(base >> lsb, width)
    raise TypeError(f"unknown expression node: {expr!r}")


def _eval_binop(op: str, left: int, right: int) -> int:
    if op == "+":
        return left + right
    if op == "-":
        return left - right
    if op == "*":
        return left * right
    if op == "/":
        return 0 if right == 0 else left // right
    if op == "%":
        return 0 if right == 0 else left % right
    if op == "&":
        return left & right
    if op == "|":
        return left | right
    if op == "^":
        return left ^ right
    if op == "<<":
        return left << right
    if op == ">>":
        return left >> right
    if op == ">>>":
        return left >> right
    if op == "&&":
        return 1 if (left != 0 and right != 0) else 0
    if op == "||":
        return 1 if (left != 0 or right != 0) else 0
    if op == "==":
        return 1 if left == right else 0
    if op == "!=":
        return 1 if left != right else 0
    if op == "<":
        return 1 if left < right else 0
    if op == "<=":
        return 1 if left <= right else 0
    if op == ">":
        return 1 if left > right else 0
    if op == ">=":
        return 1 if left >= right else 0
    raise ValueError(f"unknown binary operator: {op}")


def _case_item_matches(kind: str, item_expr: Expr, selector: int, env: dict, widths: dict[str, int]) -> bool:
    """case項目の一致判定。casezはz/?桁、casexはさらにx桁を比較対象から外す（リテラル項目のみ）。"""
    value = eval_expr(item_expr, env, widths)
    if kind != "case" and isinstance(item_expr, Number):
        ignore = item_expr.zmask | (item_expr.xmask if kind == "casex" else 0)
        return (value & ~ignore) == (selector & ~ignore)
    return value == selector


def _lhs_slices(lhs, widths: dict[str, int]) -> list[tuple[str, int, int]]:
    """定数添字の左辺を (信号名, msb, lsb) の並び（MSB側から）へ展開する。"""
    if isinstance(lhs, ConcatLValue):
        slices: list[tuple[str, int, int]] = []
        for part in lhs.parts:
            slices.extend(_lhs_slices(part, widths))
        return slices
    if lhs.name not in widths:
        raise KeyError(f"未宣言の信号がassignの左辺にあります: {lhs.name}")
    if not lhs.indexes:
        return [(lhs.name, widths[lhs.name] - 1, 0)]
    if len(lhs.indexes) != 1:
        raise ValueError(f"assignの左辺は1段のビット/部分選択のみサポートします: {lhs.name}")
    index = lhs.indexes[0]
    if isinstance(index, tuple) and index[0] == "part" and isinstance(index[1], Number) and isinstance(index[2], Number):
        return [(lhs.name, index[1].value, index[2].value)]
    if isinstance(index, Number):
        return [(lhs.name, index.value, index.value)]
    raise ValueError(f"assignの左辺の添字は定数である必要があります: {lhs.name}")


def merge_assigns(assigns: list[Assign], widths: dict[str, int]) -> dict[str, Assign]:
    """assign文を駆動先信号ごとに1つへまとめる（ターゲット信号名 -> Assign）。

    左辺がビット選択・部分選択・連結のassignは信号ごとの部分代入に分解し、
    `{未駆動ビット(0), 部分の右辺, ...}` の連結式へ合成する。部分代入どうしの重なりや、
    同じ信号への全体代入との併用は多重駆動として MultipleDriversError にする。
    全体代入どうしの重複は従来どおり後勝ちとする。
    """
    full: dict[str, Assign] = {}
    pieces: dict[str, list[tuple[int, int, Expr]]] = {}
    for assign in assigns:
        if assign.lhs is None:
            full[assign.target] = assign
            continue
        slices = _lhs_slices(assign.lhs, widths)
        offset = 0
        for name, msb, lsb in reversed(slices):
            width = msb - lsb + 1
            if lsb < 0 or msb >= widths[name] or width <= 0:
                raise ValueError(f"assignの左辺 {name}[{msb}:{lsb}] が信号の範囲外です（幅{widths[name]}）")
            pieces.setdefault(name, []).append((msb, lsb, PartSelect(base=assign.expr, msb=offset + width - 1, lsb=offset)))
            offset += width

    merged: dict[str, Assign] = dict(full)
    for name, parts in pieces.items():
        if name in full:
            raise MultipleDriversError(f"信号 '{name}' が全体のassignと部分のassignの両方から駆動されています")
        parts.sort(key=lambda piece: piece[0], reverse=True)
        concat_parts: list[Expr] = []
        next_msb = widths[name] - 1
        for msb, lsb, expr in parts:
            if msb > next_msb:
                raise MultipleDriversError(f"信号 '{name}' のビット[{msb}:{lsb}]が複数のassignから駆動されています")
            if msb < next_msb:
                concat_parts.append(Number(value=0, width=next_msb - msb))
            concat_parts.append(expr)
            next_msb = lsb - 1
        if next_msb >= 0:
            concat_parts.append(Number(value=0, width=next_msb + 1))
        merged[name] = Assign(target=name, expr=concat_parts[0] if len(concat_parts) == 1 else Concat(parts=concat_parts))
    return merged


def topo_sort(assigns: dict[str, Assign]) -> list[str]:
    """assignのターゲット間の依存関係をトポロジカルソートする。循環は例外にする。"""
    graph = {
        target: collect_signal_refs(assign.expr) & assigns.keys()
        for target, assign in assigns.items()
    }
    order: list[str] = []
    state: dict[str, int] = {}  # 0=未訪問, 1=訪問中, 2=完了

    def visit(name: str, path: list[str]) -> None:
        status = state.get(name, 0)
        if status == 2:
            return
        if status == 1:
            cycle = " -> ".join(path[path.index(name):] + [name])
            raise CombinationalLoopError(f"組み合わせループを検出しました: {cycle}")
        state[name] = 1
        for dep in graph[name]:
            visit(dep, path + [name])
        state[name] = 2
        order.append(name)

    for name in assigns:
        visit(name, [])
    return order


def evaluate_combinational(
    assigns: dict[str, Assign],
    order: list[str],
    widths: dict[str, int],
    inputs: dict,
) -> dict[str, int]:
    env: dict[str, int] = dict(inputs)
    for target in order:
        value = eval_expr(assigns[target].expr, env, widths)
        env[target] = _mask(value, widths[target])
    return env


def collect_assign_targets(stmts: list[Stmt]) -> set[str]:
    """always_ffブロック内でノンブロッキング代入される信号名を再帰的に収集する。"""
    targets: set[str] = set()
    for stmt in stmts:
        if isinstance(stmt, NonblockingAssign | BlockingAssign):
            targets |= _collect_lvalue_targets(stmt.target)
        elif isinstance(stmt, IfStmt):
            targets |= collect_assign_targets(stmt.then_stmts)
            targets |= collect_assign_targets(stmt.else_stmts)
        elif isinstance(stmt, CaseStmt):
            for item in stmt.items:
                targets |= collect_assign_targets(item.stmts)
        elif isinstance(stmt, ForStmt):
            targets |= collect_assign_targets(stmt.body)
        else:
            raise TypeError(f"unknown statement node: {stmt!r}")
    return targets


def exec_stmts(
    stmts: list[Stmt],
    env: dict,
    widths: dict[str, int],
    pending: dict,
) -> None:
    """always_ff本体を順に実行し、ノンブロッキング代入の結果をpendingに集約する。

    ノンブロッキング代入のRHSは常にクロックエッジ直前の`env`を参照し、pendingへの
    書き込みはenvには反映しない（非ブロッキング代入の意味論）。
    """
    for stmt in stmts:
        if isinstance(stmt, NonblockingAssign):
            value = eval_expr(stmt.expr, env, widths)
            _queue_nonblocking(pending, stmt.target, value, env, widths)
        elif isinstance(stmt, BlockingAssign):
            value = eval_expr(stmt.expr, env, widths)
            _assign_lvalue(env, stmt.target, value, widths)
        elif isinstance(stmt, IfStmt):
            cond = eval_expr(stmt.cond, env, widths)
            branch = stmt.then_stmts if cond != 0 else stmt.else_stmts
            exec_stmts(branch, env, widths, pending)
        elif isinstance(stmt, CaseStmt):
            selector = eval_expr(stmt.selector, env, widths)
            default_item = None
            matched = False
            for item in stmt.items:
                if item.values is None:
                    default_item = item
                    continue
                if any(_case_item_matches(stmt.kind, v, selector, env, widths) for v in item.values):
                    exec_stmts(item.stmts, env, widths, pending)
                    matched = True
                    break
            if not matched and default_item is not None:
                exec_stmts(default_item.stmts, env, widths, pending)
        elif isinstance(stmt, ForStmt):
            _exec_for_stmt(stmt, env, widths, lambda body: exec_stmts(body, env, widths, pending))
        else:
            raise TypeError(f"unknown statement node: {stmt!r}")


def _eval_lvalue_index(index, env: dict, widths: dict[str, int]):
    if isinstance(index, tuple) and index[0] == "part":
        return ("part", eval_expr(index[1], env, widths), eval_expr(index[2], env, widths))
    if isinstance(index, tuple) and index[0] == "indexed_part":
        base = eval_expr(index[1], env, widths)
        width = eval_expr(index[2], env, widths)
        msb = base + width - 1 if index[3] == "+:" else base
        lsb = base if index[3] == "+:" else base - width + 1
        return ("part", msb, lsb)
    return eval_expr(index, env, widths)


def _resolve_lvalue_key(target: LValue, env: dict, widths: dict[str, int]):
    if not target.indexes:
        return target.name
    first = _eval_lvalue_index(target.indexes[0], env, widths)
    if isinstance(env.get(target.name), list):
        if len(target.indexes) == 1:
            return ("mem", target.name, first)
        second = _eval_lvalue_index(target.indexes[1], env, widths)
        if isinstance(second, tuple):
            return ("mem_part", target.name, first, second[1], second[2])
        return ("mem_bit", target.name, first, second)
    if len(target.indexes) == 1:
        if isinstance(first, tuple):
            return ("part", target.name, first[1], first[2])
        return ("bit", target.name, first)
    raise ValueError(f"未対応の代入先です: {target!r}")


def _collect_lvalue_targets(target) -> set[str]:
    if isinstance(target, ConcatLValue):
        names: set[str] = set()
        for part in target.parts:
            names |= _collect_lvalue_targets(part)
        return names
    return {target.name}


def _lvalue_width(target, env: dict, widths: dict[str, int]) -> int:
    if isinstance(target, ConcatLValue):
        return sum(_lvalue_width(part, env, widths) for part in target.parts)
    if not target.indexes:
        return widths[target.name]
    if isinstance(env.get(target.name), list):
        if len(target.indexes) == 1:
            return widths[target.name]
        second = _eval_lvalue_index(target.indexes[1], env, widths)
        if isinstance(second, tuple):
            return second[1] - second[2] + 1
        return 1
    first = _eval_lvalue_index(target.indexes[0], env, widths)
    if isinstance(first, tuple):
        return first[1] - first[2] + 1
    return 1


def _assign_lvalue(env: dict, target, value: int, widths: dict[str, int]) -> None:
    if isinstance(target, ConcatLValue):
        remaining = value
        for part in reversed(target.parts):
            width = _lvalue_width(part, env, widths)
            _assign_lvalue(env, part, remaining & ((1 << width) - 1), widths)
            remaining >>= width
        return
    _apply_lvalue_key(env, _resolve_lvalue_key(target, env, widths), value, widths)


def _queue_nonblocking(pending: dict, target, value: int, env: dict, widths: dict[str, int]) -> None:
    if isinstance(target, ConcatLValue):
        remaining = value
        for part in reversed(target.parts):
            width = _lvalue_width(part, env, widths)
            _queue_nonblocking(pending, part, remaining & ((1 << width) - 1), env, widths)
            remaining >>= width
        return
    key = _resolve_lvalue_key(target, env, widths)
    target_name = key[1] if isinstance(key, tuple) else key
    pending[key] = _mask(value, widths[target_name])


def _insert_bits(original: int, value: int, msb: int, lsb: int) -> int:
    width = msb - lsb + 1
    mask = ((1 << width) - 1) << lsb
    return (original & ~mask) | ((value & ((1 << width) - 1)) << lsb)


def _apply_lvalue_key(env: dict, key, value: int, widths: dict[str, int]) -> None:
    if isinstance(key, str):
        env[key] = _mask(value, widths[key])
        return
    kind = key[0]
    name = key[1]
    if kind == "mem":
        index = key[2]
        if 0 <= index < len(env[name]):
            env[name][index] = _mask(value, widths[name])
        return
    if kind == "bit":
        index = key[2]
        env[name] = _insert_bits(env.get(name, 0), value, index, index)
        return
    if kind == "part":
        env[name] = _insert_bits(env.get(name, 0), value, key[2], key[3])
        return
    if kind == "mem_bit":
        mem_index, bit_index = key[2], key[3]
        if 0 <= mem_index < len(env[name]):
            env[name][mem_index] = _insert_bits(env[name][mem_index], value, bit_index, bit_index)
        return
    if kind == "mem_part":
        mem_index, msb, lsb = key[2], key[3], key[4]
        if 0 <= mem_index < len(env[name]):
            env[name][mem_index] = _insert_bits(env[name][mem_index], value, msb, lsb)
        return
    raise ValueError(f"未対応の代入先キーです: {key!r}")


def collect_blocking_targets(stmts: list[Stmt]) -> set[str]:
    targets: set[str] = set()
    for stmt in stmts:
        if isinstance(stmt, BlockingAssign):
            targets |= _collect_lvalue_targets(stmt.target)
        elif isinstance(stmt, IfStmt):
            targets |= collect_blocking_targets(stmt.then_stmts)
            targets |= collect_blocking_targets(stmt.else_stmts)
        elif isinstance(stmt, CaseStmt):
            for item in stmt.items:
                targets |= collect_blocking_targets(item.stmts)
        elif isinstance(stmt, ForStmt):
            targets.add(stmt.init.target.name)
            targets.add(stmt.update.target.name)
            targets |= collect_blocking_targets(stmt.body)
    return targets


def exec_comb_stmts(stmts: list[Stmt], env: dict, widths: dict[str, int]) -> None:
    for stmt in stmts:
        if isinstance(stmt, BlockingAssign):
            value = eval_expr(stmt.expr, env, widths)
            _assign_lvalue(env, stmt.target, value, widths)
        elif isinstance(stmt, NonblockingAssign):
            raise ValueError("always_comb/always @*内の非ブロッキング代入は未対応です")
        elif isinstance(stmt, IfStmt):
            branch = stmt.then_stmts if eval_expr(stmt.cond, env, widths) != 0 else stmt.else_stmts
            exec_comb_stmts(branch, env, widths)
        elif isinstance(stmt, CaseStmt):
            selector = eval_expr(stmt.selector, env, widths)
            default_item = None
            matched = False
            for item in stmt.items:
                if item.values is None:
                    default_item = item
                    continue
                if any(_case_item_matches(stmt.kind, v, selector, env, widths) for v in item.values):
                    exec_comb_stmts(item.stmts, env, widths)
                    matched = True
                    break
            if not matched and default_item is not None:
                exec_comb_stmts(default_item.stmts, env, widths)
        elif isinstance(stmt, ForStmt):
            _exec_for_stmt(stmt, env, widths, lambda body: exec_comb_stmts(body, env, widths))
        else:
            raise TypeError(f"unknown statement node: {stmt!r}")


def _exec_for_stmt(stmt: ForStmt, env: dict, widths: dict[str, int], body_runner) -> None:
    _assign_lvalue(env, stmt.init.target, eval_expr(stmt.init.expr, env, widths), widths)
    iterations = 0
    while eval_expr(stmt.cond, env, widths) != 0:
        body_runner(stmt.body)
        _assign_lvalue(env, stmt.update.target, eval_expr(stmt.update.expr, env, widths), widths)
        iterations += 1
        if iterations > 100000:
            raise RuntimeError("forループの反復回数が100000を超えました")
