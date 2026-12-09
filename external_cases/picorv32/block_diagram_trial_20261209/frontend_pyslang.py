"""経路B: pyslang（slang の Python バインディング）による構造抽出。rtl_lite_sim は使わない。

経路A（rtl_lite_sim 本体の rtlsim.structure。第3ラウンドまでは本フォルダの frontend_rtlsim.py）と同じ JSON 形式で、
スコープごとの「文（読み書き集合）」と「インスタンス接続」を出力する。pyslang を入れた別 venv の python で実行する想定:

    <pyslang-venv>/Scripts/python.exe frontend_pyslang.py --root <repo> --out results/routeB.json
"""
from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path

import pyslang
from pyslang import ast, syntax

SK = ast.SymbolKind
EK = ast.ExpressionKind
# picorv32.v だけが `timescale を持つために出る診断。構造抽出には無関係なので除外して件数だけ記録する。
IGNORED_DIAG_CODES = {"MissingTimeScale"}
LITERALS = {EK.IntegerLiteral, EK.UnbasedUnsizedIntegerLiteral, EK.RealLiteral, EK.StringLiteral}
DIRS = {"In": "input", "Out": "output", "InOut": "inout", "Ref": "ref"}


def const_int(cv) -> int | None:
    try:
        return int(cv.value)
    except Exception:  # noqa: BLE001 - 文字列・実数パラメータ等
        return None


def text_of(expr) -> str:
    while expr is not None and expr.syntax is None and expr.kind == EK.Conversion:
        expr = expr.operand
    return " ".join(str(expr.syntax).split()) if expr is not None and expr.syntax is not None else ""


def named_values(node) -> Counter:
    counts: Counter = Counter()

    def visit(item):
        if isinstance(item, ast.Expression) and item.kind == EK.NamedValue:
            if item.symbol.kind not in (SK.Parameter, SK.Genvar):
                counts[item.symbol.name] += 1

    node.visit(visit)
    return counts


def lhs_roots(expr, out: list[str]) -> None:
    kind = expr.kind
    if kind == EK.NamedValue:
        out.append(expr.symbol.name)
    elif kind in (EK.ElementSelect, EK.RangeSelect, EK.MemberAccess):
        lhs_roots(expr.value, out)
    elif kind == EK.Concatenation:
        for operand in expr.operands:
            lhs_roots(operand, out)
    elif kind == EK.Conversion:
        lhs_roots(expr.operand, out)


def read_write(node) -> tuple[list[str], list[str]]:
    """文/式中の NamedValue を数え、代入左辺の根（被代入変数）の出現分を差し引いたものを読みとする。"""
    counts = named_values(node)
    writes: list[str] = []

    def visit(item):
        if isinstance(item, ast.Expression) and item.kind == EK.Assignment:
            roots: list[str] = []
            lhs_roots(item.left, roots)
            writes.extend(roots)
            if not item.isCompound:
                for name in roots:
                    counts[name] -= 1

    node.visit(visit)
    reads = sorted(name for name, count in counts.items() if count > 0)
    return reads, sorted(set(writes))


def is_constant(expr) -> bool:
    return expr.kind in LITERALS or (expr.kind == EK.Conversion and is_constant(expr.operand))


def is_wiring(expr) -> bool:
    kind = expr.kind
    if kind == EK.Conversion:
        return is_wiring(expr.operand)
    if kind == EK.NamedValue or kind in LITERALS:
        return True
    if kind == EK.ElementSelect:
        return is_wiring(expr.value) and is_constant(expr.selector)
    if kind == EK.RangeSelect:
        return is_wiring(expr.value) and is_constant(expr.left) and is_constant(expr.right)
    if kind == EK.Concatenation:
        return all(is_wiring(operand) for operand in expr.operands)
    if kind == EK.Replication:
        return is_constant(expr.count) and is_wiring(expr.concat)
    return False


class Extractor:
    def __init__(self, comp, root: Path) -> None:
        self.comp = comp
        self.sm = comp.sourceManager
        self.root = root

    def where(self, location) -> tuple[str, int]:
        name = Path(str(self.sm.getFileName(location)))
        try:
            rel = (name if name.is_absolute() else (Path.cwd() / name)).resolve().relative_to(self.root).as_posix()
        except ValueError:
            rel = name.as_posix()
        return rel, self.sm.getLineNumber(location)

    @staticmethod
    def width_of(symbol) -> int:
        symbol_type = symbol.type
        if symbol_type.isUnpackedArray:
            return symbol_type.elementType.bitWidth
        return symbol_type.bitWidth

    def members(self, scope):
        """生成されなかった generate ブロックを除き、スコープのメンバを再帰的に列挙する。"""
        for member in scope:
            if member.kind == SK.GenerateBlock:
                if not member.isUninstantiated:
                    yield from self.members(member)
            elif member.kind == SK.GenerateBlockArray:
                for entry in member:
                    if entry.kind == SK.GenerateBlock and not entry.isUninstantiated:
                        yield from self.members(entry)
            else:
                yield member

    def scope(self, body, scope_name: str) -> dict:
        params = {m.name: const_int(m.value) for m in body if m.kind == SK.Parameter}
        ports = [{"name": m.name, "dir": DIRS[m.direction.name], "width": m.type.bitWidth}
                 for m in body if m.kind == SK.Port]
        widths = {p["name"]: p["width"] for p in ports}
        statements: list[dict] = []
        instances: list[dict] = []
        for member in self.members(body):
            kind = member.kind
            if kind in (SK.Net, SK.Variable):
                widths.setdefault(member.name, self.width_of(member))
                if kind == SK.Net and member.initializer is not None:
                    rel, line = self.where(member.location)
                    reads = sorted(named_values(member.initializer))
                    statements.append({"id": f"{rel}:{line}", "kind": "decl_assign", "file": rel, "line": line,
                                       "reads": reads, "writes": [member.name]})
            elif kind == SK.ContinuousAssign:
                rel, line = self.where(member.location)
                reads, writes = read_write(member.assignment)
                statements.append({"id": f"{rel}:{line}", "kind": "assign", "file": rel, "line": line,
                                   "reads": reads, "writes": writes})
            elif kind == SK.ProceduralBlock:
                if member.procedureKind.name in ("Initial", "Final"):
                    continue
                rel, line = self.where(member.location)
                header = str(member.syntax).split("begin", 1)[0]
                block_kind = "always_ff" if re.search(r"@\s*\(\s*(posedge|negedge)", header) else "always_comb"
                reads, writes = read_write(member.body)
                statements.append({"id": f"{rel}:{line}", "kind": block_kind, "file": rel, "line": line,
                                   "reads": reads, "writes": writes})
            elif kind == SK.Instance:
                instances.append(self.instance(member, statements, widths))
        return {
            "scope": scope_name,
            "module": body.name,
            "ports": ports,
            "params": params,
            "widths": widths,
            "statements": sorted(statements, key=lambda s: (s["file"], s["line"], s["id"])),
            "instances": instances,
        }

    def instance(self, inst, statements: list[dict], widths: dict) -> dict:
        header = inst.syntax.parent
        rel, line = self.where(header.sourceRange.start)
        head_text = str(header).split(inst.name, 1)[0]
        override_names = re.findall(r"\.\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(", head_text)
        child_params = {m.name: const_int(m.value) for m in inst.body if m.kind == SK.Parameter}
        ports = []
        for conn in inst.portConnections:
            port = conn.port
            direction = DIRS[port.direction.name]
            record = {"port": port.name, "dir": direction, "width": port.type.bitWidth, "reads": [], "writes": [],
                      "expr": None, "class": "unconnected"}
            expr = conn.expression
            if expr is None:
                ports.append(record)
                continue
            if expr.kind == EK.Assignment:  # 出力ポートは「接続先 = ポート値」の代入として表現される
                expr = expr.left
            refs = sorted(named_values(expr))
            record["expr"] = text_of(expr)
            if not refs:
                record["class"] = "const"
            elif is_wiring(expr):
                record["class"] = "wiring"
                if direction in ("output", "inout"):
                    record["writes"] = refs
                if direction in ("input", "inout"):
                    record["reads"] = refs
            elif direction == "output":
                record["class"] = "output_expr"
                record["writes"] = refs
            else:
                record["class"] = "logic"
                synthetic = f"{inst.name}.{port.name}"
                record["reads"] = [synthetic]
                widths[synthetic] = port.type.bitWidth
                expr_rel, expr_line = self.where(expr.sourceRange.start)
                statements.append({"id": f"conn:{synthetic}", "kind": "conn_logic", "file": expr_rel,
                                   "line": expr_line, "reads": refs, "writes": [synthetic],
                                   "expr": record["expr"]})
            ports.append(record)
        return {"name": inst.name, "module": inst.body.name, "file": rel, "line": line,
                "params": {name: child_params.get(name) for name in override_names}, "ports": ports}


def compile_set(files: list[str], top: str):
    options = ast.CompilationOptions()
    options.topModules = {top}
    tree = syntax.SyntaxTree.fromFiles(files)
    comp = ast.Compilation(pyslang.Bag([options]))
    comp.addSyntaxTree(tree)
    diags = comp.getAllDiagnostics()
    codes = Counter(str(d.code).removeprefix("DiagCode(").removesuffix(")") for d in diags)
    errors = [d for d in diags if d.isError()]
    blocking = [d for d in errors if str(d.code).removeprefix("DiagCode(").removesuffix(")") not in IGNORED_DIAG_CODES]
    report = pyslang.DiagnosticEngine.reportAll(comp.sourceManager, errors) if errors else ""
    summary = {"files": files, "top": top, "diagnostics": len(diags), "errors": len(errors),
               "blocking_errors": len(blocking), "codes": dict(sorted(codes.items())),
               "error_report": report.replace("\r\n", "\n")}
    return comp, summary


def find_child(body, name: str):
    for member in body:
        if member.kind == SK.Instance and member.name == name:
            return member
    for member in body:
        if member.kind == SK.GenerateBlock and not member.isUninstantiated:
            found = find_child(member, name)
            if found is not None:
                return found
    return None


def hierarchy(inst) -> dict:
    children = []

    def walk(scope):
        for member in scope:
            if member.kind == SK.Instance:
                children.append(hierarchy(member))
            elif member.kind == SK.GenerateBlock and not member.isUninstantiated:
                walk(member)

    walk(inst.body)
    return {"name": inst.name, "module": inst.body.name, "children": children}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="リポジトリルート（相対パス化と cwd に使用）")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    root = Path(args.root).resolve()
    import os

    os.chdir(root)
    soc_files = ["third_party/picorv32/picosoc/picosoc.v", "third_party/picorv32/picorv32.v",
                 "third_party/picorv32/picosoc/spimemio.v", "third_party/picorv32/picosoc/simpleuart.v"]
    result: dict = {"tool": {"pyslang": getattr(pyslang, "__version__", "?")}, "compilations": [], "scopes": {}}

    started = time.perf_counter()
    comp, summary = compile_set(soc_files, "picosoc")
    summary["seconds"] = round(time.perf_counter() - started, 3)
    result["compilations"].append(summary)
    extractor = Extractor(comp, root)
    top = comp.getRoot().topInstances[0]
    result["hierarchy"] = hierarchy(top)
    result["scopes"]["picosoc"] = extractor.scope(top.body, "picosoc")
    cpu = find_child(top.body, "cpu")
    result["scopes"]["picosoc.cpu"] = extractor.scope(cpu.body, "picosoc.cpu")

    started = time.perf_counter()
    comp_core, summary = compile_set(["third_party/picorv32/picorv32.v"], "picorv32")
    summary["seconds"] = round(time.perf_counter() - started, 3)
    result["compilations"].append(summary)
    core = comp_core.getRoot().topInstances[0]
    result["scopes"]["picorv32"] = Extractor(comp_core, root).scope(core.body, "picorv32")

    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"scopes": {k: {"statements": len(v["statements"]), "instances": len(v["instances"])}
                                 for k, v in result["scopes"].items()},
                      "compilations": [{k: c[k] for k in ("top", "errors", "blocking_errors", "seconds")}
                                       for c in result["compilations"]]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
