"""RTLの静的特徴抽出とルールベース分類。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .ast_nodes import (
    Assign,
    AlwaysComb,
    AlwaysFF,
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
    Instance,
    LValue,
    MemoryDecl,
    Module,
    NonblockingAssign,
    PartSelect,
    ReductionOp,
    Replication,
    SignalRef,
    SignedCast,
    Stmt,
    Ternary,
    UnaryOp,
    UnsignedCast,
    Clog2,
)
from .parser import parse_source

CATEGORIES = ("cpu", "datapath", "control", "timing", "bus", "memory", "peripheral")


@dataclass
class FeatureSummary:
    module_name: str
    port_names: list[str] = field(default_factory=list)
    internal_signal_names: list[str] = field(default_factory=list)
    port_widths: dict[str, int] = field(default_factory=dict)
    port_directions: dict[str, str] = field(default_factory=dict)
    operator_counts: dict[str, int] = field(default_factory=dict)
    statement_counts: dict[str, int] = field(default_factory=dict)
    always_ff_count: int = 0
    always_comb_count: int = 0
    assign_count: int = 0
    instance_count: int = 0
    memory_count: int = 0
    memory_depths: dict[str, int] = field(default_factory=dict)
    keyword_hits: dict[str, list[str]] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ClassificationResult:
    status: str
    top: str
    primary_type: str
    scores: dict[str, float]
    mixed: bool
    evidence: list[str]
    features: dict
    recommended_scenario: str
    recommended_checks: list[str]
    unknowns: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def recommend_scenario_template(classification: ClassificationResult) -> dict:
    """分類結果から、人間/AIが具体値を埋めて使うシナリオJSON雛形を返す。"""
    top = classification.top
    ports = classification.features["port_names"]
    directions = classification.features.get("port_directions", {})
    # setできるのは入力ポートのみ（出力をsetするとKeyErrorで停止する）
    inputs = [name for name in ports if directions.get(name, "input") == "input"]
    notes = ["This is a template, not a proof of functional correctness."]
    # 全入力0のままだとactive-lowリセットが解除されず、DUTが動作しない
    release = [name for name in inputs if name.lower() in {"resetn", "rst_n", "rstn", "reset_n", "nreset"}]
    release_step = [{"set": {name: 1 for name in release}}] if release else []
    if release:
        notes.append(f"Active-low reset inputs {release} are released to 1 after the initial ticks.")

    def expect_step(signal: str) -> list[dict]:
        if signal in ports:
            return [{"expect": {"signal": signal, "value": 0}}]
        notes.append(f"Expected signal '{signal}' is absent; add an expect step for a real output port.")
        return []

    if classification.primary_type == "cpu":
        steps = [
            {"set": {name: 0 for name in inputs}},
            {"tick": 4},
            *release_step,
            {"memory_model": {"cycles": 40, "max_bytes": 1024, "words": {}}},
            *expect_step("trap"),
        ]
    elif classification.primary_type == "datapath":
        steps = [
            {"set": {name: 0 for name in inputs}},
            {"tick": 1},
            *expect_step("out_valid"),
        ]
    elif classification.primary_type in {"control", "timing"}:
        steps = [
            {"set": {name: 0 for name in inputs}},
            {"tick": 4},
            *expect_step("done"),
        ]
    elif classification.primary_type == "memory":
        steps = [
            {"set": {name: 0 for name in inputs}},
            {"tick": 1},
            *expect_step("rdata"),
        ]
    else:
        steps = [{"tick": 1}]
    return {
        "schema_version": 1,
        "top": top,
        "description": f"Generated template for {classification.primary_type}; fill signal values and expectations.",
        "steps": steps,
        "recommended_checks": classification.recommended_checks,
        "notes": notes,
    }


def _inc(mapping: dict[str, int], key: str, amount: int = 1) -> None:
    mapping[key] = mapping.get(key, 0) + amount


def _walk_expr(expr: Expr, features: FeatureSummary) -> None:
    if isinstance(expr, SignalRef):
        return
    if isinstance(expr, BinOp):
        _inc(features.operator_counts, expr.op)
        _walk_expr(expr.left, features)
        _walk_expr(expr.right, features)
    elif isinstance(expr, UnaryOp):
        _inc(features.operator_counts, expr.op)
        _walk_expr(expr.operand, features)
    elif isinstance(expr, ReductionOp):
        _inc(features.operator_counts, f"reduction_{expr.op}")
        _walk_expr(expr.operand, features)
    elif isinstance(expr, (SignedCast, UnsignedCast, Clog2)):
        _inc(features.operator_counts, type(expr).__name__)
        _walk_expr(expr.operand, features)
    elif isinstance(expr, Ternary):
        _inc(features.operator_counts, "?:")
        _walk_expr(expr.cond, features)
        _walk_expr(expr.then_expr, features)
        _walk_expr(expr.else_expr, features)
    elif isinstance(expr, (Concat, Replication)):
        _inc(features.operator_counts, "concat" if isinstance(expr, Concat) else "replication")
        parts = expr.parts
        if isinstance(expr, Replication):
            _walk_expr(expr.count, features)
        for part in parts:
            _walk_expr(part, features)
    elif isinstance(expr, BitSelect):
        _inc(features.operator_counts, "bit_select")
        _walk_expr(expr.base, features)
        _walk_expr(expr.index, features)
    elif isinstance(expr, PartSelect):
        _inc(features.operator_counts, "part_select")
        _walk_expr(expr.base, features)
    elif isinstance(expr, IndexedPartSelect):
        _inc(features.operator_counts, "indexed_part_select")
        _walk_expr(expr.base, features)
        _walk_expr(expr.index, features)
        _walk_expr(expr.width, features)


def _walk_lvalue(target, features: FeatureSummary) -> None:
    if isinstance(target, ConcatLValue):
        _inc(features.operator_counts, "concat_lvalue")
        for part in target.parts:
            _walk_lvalue(part, features)
    elif isinstance(target, LValue):
        for index in target.indexes:
            if isinstance(index, tuple):
                _inc(features.operator_counts, "indexed_lvalue")
                for value in index[1:3]:
                    _walk_expr(value, features)
            else:
                _walk_expr(index, features)


def _walk_stmt(stmt: Stmt, features: FeatureSummary) -> None:
    if isinstance(stmt, (NonblockingAssign, BlockingAssign)):
        _inc(features.statement_counts, "nonblocking" if isinstance(stmt, NonblockingAssign) else "blocking")
        _walk_lvalue(stmt.target, features)
        _walk_expr(stmt.expr, features)
    elif isinstance(stmt, IfStmt):
        _inc(features.statement_counts, "if")
        _walk_expr(stmt.cond, features)
        for child in stmt.then_stmts + stmt.else_stmts:
            _walk_stmt(child, features)
    elif isinstance(stmt, CaseStmt):
        _inc(features.statement_counts, "case")
        _walk_expr(stmt.selector, features)
        for item in stmt.items:
            for value in item.values or []:
                _walk_expr(value, features)
            for child in item.stmts:
                _walk_stmt(child, features)
    elif isinstance(stmt, ForStmt):
        _inc(features.statement_counts, "for")
        _walk_stmt(stmt.init, features)
        _walk_expr(stmt.cond, features)
        _walk_stmt(stmt.update, features)
        for child in stmt.body:
            _walk_stmt(child, features)


def _keyword_hits(module: Module) -> dict[str, list[str]]:
    names = [module.name]
    names += [port.name for port in module.ports]
    names += [net_name for net in module.nets for net_name in net.names]
    names += [memory.name for memory in module.memories]
    names += list(module.parameters)
    names += [instance.module_name for instance in module.instances]
    lowered = {name.lower() for name in names}
    groups = {
        "cpu": ("cpu", "core", "riscv", "rv32", "picorv", "instr", "opcode", "regfile", "trap", "pc"),
        "datapath": ("data", "sample", "pixel", "alu", "filter", "fir", "mac", "product", "sum", "pipe", "stage"),
        "control": ("state", "next_state", "start", "busy", "done", "enable", "counter", "timer", "clear"),
        "timing": ("hsync", "vsync", "frame", "line", "de", "sync"),
        "bus": ("valid", "ready", "addr", "wdata", "rdata", "wstrb", "axi", "wishbone", "apb", "ahb", "ack", "stb"),
        "memory": ("mem", "memory", "ram", "rom", "fifo", "wr_ptr", "rd_ptr", "empty", "full", "regs"),
        "peripheral": ("uart", "spi", "i2c", "gpio", "pwm"),
    }
    return {category: sorted({name for name in lowered if any(token in name for token in tokens)}) for category, tokens in groups.items()}


def extract_features(source: str, top: str | None = None) -> FeatureSummary:
    modules = parse_source(source)
    if top is None:
        if "top" in modules:
            top = "top"
        elif "picorv32" in modules:
            top = "picorv32"
        elif len(modules) == 1:
            top = next(iter(modules))
        else:
            instantiated = {
                instance.module_name
                for module in modules.values()
                for instance in module.instances
            }
            candidates = [name for name in modules if name not in instantiated]
            top = candidates[0] if len(candidates) == 1 else None
    if top is None or top not in modules:
        raise ValueError("分類対象のトップモジュールを決定できません。topを指定してください")
    module = modules[top]
    features = FeatureSummary(module_name=module.name)
    features.port_names = [port.name for port in module.ports]
    features.port_widths = {port.name: port.width for port in module.ports}
    features.port_directions = {port.name: port.direction for port in module.ports}
    features.internal_signal_names = [name for net in module.nets for name in net.names]
    features.internal_signal_names += [memory.name for memory in module.memories]
    features.assign_count = len(module.assigns)
    features.always_ff_count = len(module.always_blocks)
    features.always_comb_count = len(module.always_comb_blocks)
    features.instance_count = len(module.instances)
    features.memory_count = len(module.memories)
    features.memory_depths = {memory.name: memory.depth for memory in module.memories}
    for assign in module.assigns:
        _inc(features.statement_counts, "assign")
        _walk_expr(assign.expr, features)
    for block in module.always_blocks:
        for stmt in block.body:
            _walk_stmt(stmt, features)
    for block in module.always_comb_blocks:
        for stmt in block.body:
            _walk_stmt(stmt, features)
    features.keyword_hits = _keyword_hits(module)
    return features


def _score_features(features: FeatureSummary) -> tuple[dict[str, float], list[str]]:
    scores = {category: 0.0 for category in CATEGORIES}
    evidence: list[str] = []
    hits = features.keyword_hits

    def add(category: str, amount: float, reason: str) -> None:
        scores[category] = min(1.0, scores[category] + amount)
        if reason not in evidence:
            evidence.append(reason)

    if hits["cpu"]:
        add("cpu", 0.45, f"CPU-like names: {', '.join(hits['cpu'][:6])}")
    cpu_ports = {name.lower() for name in features.port_names}
    if {"mem_valid", "mem_ready"}.issubset(cpu_ports) or {"mem_valid", "mem_addr"}.issubset(cpu_ports):
        add("cpu", 0.4, "CPU/native memory interface port bundle detected")
        add("bus", 0.3, "valid/address/data memory interface detected")
    if any(token in cpu_ports for token in ("irq", "trap", "pcpi_valid")):
        add("cpu", 0.2, "interrupt/trap or coprocessor interface detected")
    if hits["bus"]:
        add("bus", 0.25, f"protocol-like names: {', '.join(hits['bus'][:6])}")
    arithmetic = sum(features.operator_counts.get(op, 0) for op in ("+", "-", "*", ">>>", "<<", ">>"))
    if arithmetic >= 2:
        add("datapath", min(0.45, 0.15 + arithmetic * 0.03), f"arithmetic/shift operators: {arithmetic}")
    if features.port_widths and max(features.port_widths.values()) >= 8:
        add("datapath", 0.15, "wide data ports detected")
    if hits["datapath"]:
        add("datapath", 0.25, f"datapath-like names: {', '.join(hits['datapath'][:6])}")
    control_count = sum(features.statement_counts.get(name, 0) for name in ("if", "case", "for"))
    if control_count:
        add("control", min(0.4, 0.1 + control_count * 0.04), f"procedural control statements: {control_count}")
    if features.always_ff_count:
        add("control", 0.1, "clocked procedural logic detected")
    if hits["control"]:
        add("control", 0.3, f"control-like names: {', '.join(hits['control'][:6])}")
    if features.instance_count and hits["control"]:
        add("control", 0.1, "hierarchical control modules detected")
    if hits["timing"]:
        add("timing", 0.55, f"timing-like names: {', '.join(hits['timing'][:6])}")
    if features.memory_count:
        add("memory", 0.55, f"memory declarations detected: {features.memory_count}")
    if hits["memory"]:
        add("memory", 0.2, f"memory-like names: {', '.join(hits['memory'][:6])}")
    if hits["peripheral"]:
        add("peripheral", 0.6, f"peripheral-like names: {', '.join(hits['peripheral'][:6])}")
    if scores["timing"] >= 0.5 and scores["control"] < 0.4:
        scores["control"] = max(scores["control"], 0.35)
    return scores, evidence


def classify_rtl(source: str, top: str | None = None) -> ClassificationResult:
    features = extract_features(source, top=top)
    scores, evidence = _score_features(features)
    primary = max(scores, key=scores.get)
    strong = [category for category, score in scores.items() if score >= 0.55 and category != primary]
    mixed = len([score for score in scores.values() if score >= 0.55]) >= 2
    if primary == "cpu":
        scenario = "memory_model"
        checks = ["memory_transaction_trace", "trap_stability", "ifetch_sequence"]
    elif primary == "datapath":
        scenario = "vector_stream"
        checks = ["latency_check", "scoreboard", "throughput_check"]
    elif primary in {"control", "timing"}:
        scenario = "pulse/window/sequence_check"
        checks = ["pulse_check", "window_check", "sequence_check"]
    elif primary == "bus":
        scenario = "bus_transaction_trace"
        checks = ["valid_ready_check", "response_order_check"]
    elif primary == "memory":
        scenario = "read_write_sequence"
        checks = ["readback_check", "write_enable_check"]
    else:
        scenario = "manual_review"
        checks = ["signal_activity_review"]
    unknowns = ["classification is static and does not prove functional correctness"]
    if not features.always_ff_count and not features.always_comb_count:
        unknowns.append("sequential behavior was not observed")
    return ClassificationResult(
        status="ok",
        top=features.module_name,
        primary_type=primary,
        scores={name: round(value, 3) for name, value in scores.items()},
        mixed=mixed,
        evidence=evidence,
        features=features.to_dict(),
        recommended_scenario=scenario,
        recommended_checks=checks,
        unknowns=unknowns + [f"secondary evidence: {', '.join(strong)}"] if strong else unknowns,
    )
