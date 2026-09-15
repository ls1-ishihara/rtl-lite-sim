"""rtl_lite_sim フェーズ3: モジュール階層(インスタンス化・パラメータ)をフラット化する。

インスタンスの内部信号名は `<インスタンス名>.<信号名>` にリネームし、ポート接続は
親スコープとの間を結ぶ`assign`として追加する。パラメータは定数を駆動する`assign`に
変換する。これにより、既存のフェーズ1/2評価器(単一モジュール前提)をそのまま再利用できる。

制限事項: ビット幅そのもののパラメータ化は非対応（境界値ではなく定数式としてのみ使用可）。
"""
from __future__ import annotations

from .ast_nodes import (
    Assign,
    AlwaysComb,
    AlwaysFF,
    BinOp,
    BitSelect,
    BlockingAssign,
    CaseItem,
    CaseStmt,
    Concat,
    ConcatLValue,
    Expr,
    ForStmt,
    IfStmt,
    IndexedPartSelect,
    LValue,
    MemoryDecl,
    Module,
    NetDecl,
    NonblockingAssign,
    Number,
    PartSelect,
    ReductionOp,
    Replication,
    SignalRef,
    SignedCast,
    UnsignedCast,
    Stmt,
    Ternary,
    UnaryOp,
)


class ElaborationError(Exception):
    """モジュール階層の解決に失敗した場合に送出する。"""


def _rename_expr(expr: Expr, rename, symbols: set[str]) -> Expr:
    if isinstance(expr, Number):
        return expr
    if isinstance(expr, SignalRef):
        name = rename(expr.name) if expr.name in symbols else expr.name
        return SignalRef(name=name)
    if isinstance(expr, BinOp):
        return BinOp(
            op=expr.op,
            left=_rename_expr(expr.left, rename, symbols),
            right=_rename_expr(expr.right, rename, symbols),
        )
    if isinstance(expr, UnaryOp):
        return UnaryOp(op=expr.op, operand=_rename_expr(expr.operand, rename, symbols))
    if isinstance(expr, ReductionOp):
        return ReductionOp(op=expr.op, operand=_rename_expr(expr.operand, rename, symbols))
    if isinstance(expr, SignedCast):
        return SignedCast(operand=_rename_expr(expr.operand, rename, symbols))
    if isinstance(expr, UnsignedCast):
        return UnsignedCast(operand=_rename_expr(expr.operand, rename, symbols))
    if isinstance(expr, Ternary):
        return Ternary(
            cond=_rename_expr(expr.cond, rename, symbols),
            then_expr=_rename_expr(expr.then_expr, rename, symbols),
            else_expr=_rename_expr(expr.else_expr, rename, symbols),
        )
    if isinstance(expr, Concat):
        return Concat(parts=[_rename_expr(p, rename, symbols) for p in expr.parts])
    if isinstance(expr, Replication):
        return Replication(
            count=_rename_expr(expr.count, rename, symbols),
            parts=[_rename_expr(p, rename, symbols) for p in expr.parts],
        )
    if isinstance(expr, BitSelect):
        return BitSelect(
            base=_rename_expr(expr.base, rename, symbols),
            index=_rename_expr(expr.index, rename, symbols),
        )
    if isinstance(expr, PartSelect):
        return PartSelect(base=_rename_expr(expr.base, rename, symbols), msb=expr.msb, lsb=expr.lsb)
    if isinstance(expr, IndexedPartSelect):
        return IndexedPartSelect(
            base=_rename_expr(expr.base, rename, symbols),
            index=_rename_expr(expr.index, rename, symbols),
            width=_rename_expr(expr.width, rename, symbols),
            direction=expr.direction,
        )
    raise TypeError(f"unknown expression node: {expr!r}")


def _rename_stmts(stmts: list[Stmt], rename, symbols: set[str]) -> list[Stmt]:
    result: list[Stmt] = []
    for stmt in stmts:
        if isinstance(stmt, NonblockingAssign):
            target = _rename_lvalue(stmt.target, rename, symbols)
            result.append(NonblockingAssign(target=target, expr=_rename_expr(stmt.expr, rename, symbols)))
        elif isinstance(stmt, BlockingAssign):
            target = _rename_lvalue(stmt.target, rename, symbols)
            result.append(BlockingAssign(target=target, expr=_rename_expr(stmt.expr, rename, symbols)))
        elif isinstance(stmt, IfStmt):
            result.append(
                IfStmt(
                    cond=_rename_expr(stmt.cond, rename, symbols),
                    then_stmts=_rename_stmts(stmt.then_stmts, rename, symbols),
                    else_stmts=_rename_stmts(stmt.else_stmts, rename, symbols),
                )
            )
        elif isinstance(stmt, CaseStmt):
            items = [
                CaseItem(
                    values=None if item.values is None else [_rename_expr(v, rename, symbols) for v in item.values],
                    stmts=_rename_stmts(item.stmts, rename, symbols),
                )
                for item in stmt.items
            ]
            result.append(CaseStmt(selector=_rename_expr(stmt.selector, rename, symbols), items=items))
        elif isinstance(stmt, ForStmt):
            result.append(
                ForStmt(
                    init=BlockingAssign(
                        target=_rename_lvalue(stmt.init.target, rename, symbols),
                        expr=_rename_expr(stmt.init.expr, rename, symbols),
                    ),
                    cond=_rename_expr(stmt.cond, rename, symbols),
                    update=BlockingAssign(
                        target=_rename_lvalue(stmt.update.target, rename, symbols),
                        expr=_rename_expr(stmt.update.expr, rename, symbols),
                    ),
                    body=_rename_stmts(stmt.body, rename, symbols),
                )
            )
        else:
            raise TypeError(f"unknown statement node: {stmt!r}")
    return result


def _rename_lvalue(target: LValue, rename, symbols: set[str]) -> LValue:
    if isinstance(target, ConcatLValue):
        return ConcatLValue(parts=[_rename_lvalue(part, rename, symbols) for part in target.parts])
    name = rename(target.name) if target.name in symbols else target.name
    indexes = []
    for index in target.indexes:
        if isinstance(index, tuple) and index[0] == "part":
            indexes.append(("part", _rename_expr(index[1], rename, symbols), _rename_expr(index[2], rename, symbols)))
        elif isinstance(index, tuple) and index[0] == "indexed_part":
            indexes.append(("indexed_part", _rename_expr(index[1], rename, symbols), _rename_expr(index[2], rename, symbols), index[3]))
        else:
            indexes.append(_rename_expr(index, rename, symbols))
    return LValue(name=name, indexes=indexes)


def flatten(modules: dict[str, Module], top_name: str) -> Module:
    """トップモジュールを起点に階層を単一Moduleへフラット化する。"""
    if top_name not in modules:
        raise ElaborationError(f"トップモジュール '{top_name}' が見つかりません")
    top = modules[top_name]
    flat = Module(name=top.name, ports=list(top.ports))
    _flatten_into(modules, top, prefix="", param_overrides={}, flat=flat, stack=set())
    return flat


def _flatten_into(
    modules: dict[str, Module],
    module: Module,
    prefix: str,
    param_overrides: dict[str, int],
    flat: Module,
    stack: set[str],
) -> None:
    if module.name in stack:
        raise ElaborationError(f"モジュールの再帰的インスタンス化を検出しました: {module.name}")
    stack = stack | {module.name}
    is_top = prefix == ""

    def rename(name: str) -> str:
        return name if is_top else f"{prefix}.{name}"

    symbols = set(module.parameters.keys())
    symbols |= {port.name for port in module.ports}
    for net in module.nets:
        symbols |= set(net.names)

    for pname, default in module.parameters.items():
        value = param_overrides.get(pname, default)
        flat.assigns.append(Assign(target=rename(pname), expr=Number(value=value, width=None)))
        flat.nets.append(NetDecl(names=[rename(pname)], msb=31, lsb=0))

    if not is_top:
        for port in module.ports:
            flat.nets.append(NetDecl(names=[rename(port.name)], msb=port.msb, lsb=port.lsb))

    for net in module.nets:
        flat.nets.append(NetDecl(names=[rename(n) for n in net.names], msb=net.msb, lsb=net.lsb))

    for memory in module.memories:
        flat.memories.append(
            MemoryDecl(
                name=rename(memory.name),
                msb=memory.msb,
                lsb=memory.lsb,
                first_index=memory.first_index,
                last_index=memory.last_index,
            )
        )

    for assign in module.assigns:
        flat.assigns.append(
            Assign(target=rename(assign.target), expr=_rename_expr(assign.expr, rename, symbols))
        )

    for block in module.always_blocks:
        flat.always_blocks.append(
            AlwaysFF(
                clock_signal=rename(block.clock_signal) if block.clock_signal in symbols else block.clock_signal,
                clock_edge=block.clock_edge,
                body=_rename_stmts(block.body, rename, symbols),
            )
        )

    for block in module.always_comb_blocks:
        flat.always_comb_blocks.append(AlwaysComb(body=_rename_stmts(block.body, rename, symbols)))

    for inst in module.instances:
        if inst.module_name not in modules:
            raise ElaborationError(f"未知のモジュールをインスタンス化しています: {inst.module_name}")
        child_module = modules[inst.module_name]
        child_prefix = rename(inst.instance_name)
        _flatten_into(modules, child_module, child_prefix, inst.param_overrides, flat, stack)

        child_ports = {port.name: port for port in child_module.ports}
        for port_name, connected in inst.connections.items():
            if port_name not in child_ports:
                raise ElaborationError(
                    f"'{inst.module_name}' に存在しないポート '{port_name}' へ接続しています"
                )
            child_port = child_ports[port_name]
            child_signal = f"{child_prefix}.{port_name}"
            if isinstance(connected, int):
                if child_port.direction != "input":
                    raise ElaborationError(
                        f"出力ポート '{port_name}' に定数は接続できません ({inst.instance_name})"
                    )
                flat.assigns.append(Assign(target=child_signal, expr=Number(value=connected, width=None)))
            else:
                parent_signal = rename(connected) if connected in symbols else connected
                if child_port.direction == "input":
                    flat.assigns.append(Assign(target=child_signal, expr=SignalRef(name=parent_signal)))
                else:
                    flat.assigns.append(Assign(target=parent_signal, expr=SignalRef(name=child_signal)))
