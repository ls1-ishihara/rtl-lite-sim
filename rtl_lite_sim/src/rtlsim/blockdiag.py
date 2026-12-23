"""第一階層ブロック図の生成（外部ツール不要・純Python）。

入力  : rtlsim.structure（extract_scope / load_scope）が出力するスコープJSON（文の読み書き集合＋インスタンス接続）。
        PicoRV32 試行の frontend_pyslang.py（経路B）も同じ形式を出力する
処理  : 1) ブロック化（インスタンス / グルー論理のクラスタ / ソース中の節コメント / 外部ポート群）
        2) 信号の「書く側ブロック → 読む側ブロック」をエッジとして束ねる
        3) 層状レイアウト（閉路除去→最長路で層割当→ダミー節点→重心法で並べ替え→y座標の緩和）
        4) 直交化の後処理（OrthoLayout）: 3) の層と層内順序を保ったまま、入出力ポート群・ブロック・端子の y を置き直し、
           全エッジを水平・垂直の線分だけで、曲がり 0 回（直線）または 2 回（縦線 1 本）で引く
        5) SVG 出力（エッジ番号バッジ＋凡例を同じ SVG 内に描く）。style="curved" で 3) の曲線版も出力できる
使い方: cfg = complete_config(scope, user_cfg); graph = build_graph(scope, cfg); svg, stats = render_svg(graph, cfg)
        CLI は `rtlsim diagram`（rtlsim/__main__.py）
"""
from __future__ import annotations

import html
import math
import random
import re
from collections import Counter, defaultdict, deque

FONT = "Meiryo, 'Yu Gothic', 'Noto Sans CJK JP', sans-serif"
PALETTE = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf", "#8c564b", "#e377c2",
           "#3949ab", "#00897b", "#c0ca33", "#6d4c41", "#5e35b1", "#f4511e"]
STYLE = {
    "port_in": ("#eceff1", "#78909c"),
    "port_out": ("#eceff1", "#78909c"),
    "instance": ("#e3f2fd", "#1565c0"),
    "glue": ("#fff8e1", "#f9a825"),
    "section": ("#e8f5e9", "#2e7d32"),
}
TITLE_FS, SUB_FS = 13, 11
ANCHOR_GAP = 13
LAYER_GAP = 150
NODE_GAP = 26
DUMMY_H = 4


# ---------------------------------------------------------------- 文字列ユーティリティ

def text_w(text: str, size: float, bold: bool = False) -> float:
    width = 0.0
    for ch in text:
        code = ord(ch)
        if code >= 0x2E80:
            width += size * 1.0
        elif ch in "il.,:;|!'()[]{}`":
            width += size * 0.34
        elif ch.isupper() or ch in "mwMW_@%":
            width += size * 0.70
        else:
            width += size * 0.57
    return width * (1.07 if bold else 1.0)


def _natural(name: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name)]


def _ranges(nums: list[int]) -> str:
    nums = sorted(set(nums))
    parts: list[str] = []
    start = prev = nums[0]
    for n in nums[1:] + [None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        parts.append(str(start) if start == prev else f"{start}-{prev}")
        if n is not None:
            start = prev = n
    return ",".join(parts)


def compress_names(names, max_items: int | None = None, family_min: int = 4) -> list[str]:
    """flash_io0_oe..flash_io3_oe → flash_io[0-3]_oe、同じ接頭辞が多い場合は instr_*(N) にまとめる。"""
    groups: dict[tuple, list] = {}
    for name in sorted(set(names), key=_natural):
        match = re.search(r"\d+", name)
        key = (name[:match.start()], name[match.end():]) if match else (name, None)
        groups.setdefault(key, []).append(int(match.group()) if match else None)
    items: list[str] = []
    for (head, tail), nums in groups.items():
        if tail is None:
            items.append(head)
        elif len(nums) == 1:
            items.append(f"{head}{nums[0]}{tail}")
        else:
            items.append(f"{head}[{_ranges(nums)}]{tail}")
    if max_items is not None and len(items) > max_items:
        families: dict[str, list[str]] = defaultdict(list)
        for item in items:
            families[item.split("_", 1)[0] + "_" if "_" in item else item].append(item)
        merged: list[str] = []
        for prefix, members in families.items():
            if len(members) >= family_min and prefix.endswith("_"):
                tokens = [m.split("_") for m in members]
                common = 0
                while all(len(t) > common + 1 and t[common] == tokens[0][common] for t in tokens):
                    common += 1
                merged.append(f"{'_'.join(tokens[0][:common])}_*({len(members)})")
            else:
                merged.extend(members)
        items = merged
    if max_items is not None and len(items) > max_items:
        items = items[:max_items] + [f"…他{len(items) - max_items}"]
    return items


def short_id(stmt_id: str) -> str:
    return stmt_id.rsplit("/", 1)[-1]


def display_signal(name: str) -> str:
    return f"{name.split('.', 1)[1]}(接続式)" if "." in name else name


# ---------------------------------------------------------------- グラフ構築

def _union_find(n: int):
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        parent[find(a)] = find(b)

    return find, union


def complete_config(scope: dict, cfg: dict | None = None, texts: dict[str, str] | None = None) -> dict:
    """作図設定の既定値に cfg を重ねて返す（設定ファイル無しでも作図できるようにする）。

    既定: mode="instances+glue"（インスタンス＋グルー論理の自動クラスタ）、ポート群分けなし、
    clk / resetn は図から省略（global_signals）。mode="sections" で section_file を省略した場合は、
    文が1ファイルだけにあればそのファイルとする。sections の各要素は [行, 見出し] または [行, 見出し, 説明]。
    sections="auto" は texts（表示パス→ソース本文）の section_file から detect_sections で節見出しを拾う
    （説明は section_gloss {見出し: 説明} から引く）。
    """
    merged = {"mode": "instances+glue", "title": f"{scope['module']} 第一階層ブロック図（RTL から自動生成）",
              "port_groups": [], **(cfg or {})}
    if "header_notes" not in merged:
        globals_ = set(merged.get("global_signals", ["clk", "resetn"]))
        omitted = [p["name"] for p in scope["ports"] if p["name"] in globals_]
        merged["header_notes"] = [f"{' / '.join(omitted)} は全ブロックへ分配されるため図から省略。"] if omitted else []
    if merged["mode"] == "sections":
        if "section_file" not in merged:
            files = sorted({s["file"] for s in scope["statements"]})
            if len(files) != 1:
                raise ValueError(f"mode=sections では section_file を指定してください（候補: {', '.join(files)}）")
            merged["section_file"] = files[0]
        sections = merged.get("sections", [])
        if sections == "auto":
            if not texts or merged["section_file"] not in texts:
                raise ValueError(f"sections=auto には {merged['section_file']} のソース本文が必要です")
            sections = detect_sections(texts[merged["section_file"]], scope["module"])
        gloss = merged.get("section_gloss", {})
        merged["sections"] = [(int(s[0]), str(s[1]), str(s[2]) if len(s) > 2 else gloss.get(str(s[1]), ""))
                              for s in sections]
    elif merged["mode"] != "instances+glue":
        raise ValueError(f"未知の mode です: {merged['mode']}（instances+glue / sections）")
    return merged


def detect_sections(text: str, module: str) -> list[tuple[int, str]]:
    """モジュール本体の「前後が空行の単独行コメント // Title」（英大文字始まり）を節見出しとみなし (行, 見出し) を返す。"""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(rf"\s*module\s+{re.escape(module)}\b", line)), None)
    if start is None:
        return []
    end = next((i for i in range(start, len(lines)) if re.match(r"\s*endmodule", lines[i])), len(lines) - 1)
    found = []
    for i in range(start, end):
        match = re.match(r"^\s*//\s*([A-Z][A-Za-z0-9 /&-]*[A-Za-z0-9])\s*$", lines[i])
        if match and not lines[i - 1].strip() and not lines[i + 1].strip():
            found.append((i + 1, match.group(1)))
    return found


def build_graph(scope: dict, cfg: dict) -> dict:
    global_signals = set(cfg.get("global_signals", ["clk", "resetn"]))
    widths = scope["widths"]
    blocks: dict[str, dict] = {}
    notes: dict[str, list] = {"dropped_no_write": [], "dropped_dead": [], "unconnected_instance_ports": [],
                              "unused_signals": [], "undriven_signals": [], "isolated_blocks": []}

    def new_block(bid: str, kind: str, title: str, **extra) -> dict:
        block = {"id": bid, "kind": kind, "title": title, "sub": [], "members": [], "reads": set(),
                 "writes": set(), **extra}
        blocks[bid] = block
        return block

    # 外部ポート（入力群は「書く側」、出力群は「読む側」として扱う）
    def group_of(name: str) -> dict:
        for group in cfg["port_groups"]:
            if any(name == p or name.startswith(p) for p in group["prefixes"]):
                return group
        return {"key": "other", "label": "その他ポート", "prefixes": []}

    for port in scope["ports"]:
        if port["name"] in global_signals:
            continue
        group = group_of(port["name"])
        is_in = port["dir"] == "input"
        bid = ("in:" if is_in else "out:") + group["key"]
        block = blocks.get(bid) or new_block(bid, "port_in" if is_in else "port_out",
                                             group["label"] + ("（入力）" if is_in else "（出力）"), ports=[])
        block["ports"].append(port)
        (block["writes"] if is_in else block["reads"]).add(port["name"])
        block["members"].append({"id": f"port {port['name']}", "reads": [] if is_in else [port["name"]],
                                 "writes": [port["name"]] if is_in else []})

    # インスタンス
    for inst in scope["instances"]:
        title = cfg.get("instance_titles", {}).get(inst["name"], inst["name"])
        block = new_block(f"inst:{inst['name']}", "instance", title, evidence=f"{inst['file']}:{inst['line']}")
        block["sub"] = [f"{inst['name']} : {inst['module']}", *cfg.get("instance_extra", {}).get(inst["name"], []),
                        short_id(f"{inst['file']}:{inst['line']}")]
        unconnected = []
        for port in inst["ports"]:
            reads = [s for s in port["reads"] if s not in global_signals]
            writes = [s for s in port["writes"] if s not in global_signals]
            block["reads"].update(reads)
            block["writes"].update(writes)
            block["members"].append({"id": f"{inst['name']}.{port['port']} ({short_id(inst['file'])}:{inst['line']})",
                                     "reads": reads, "writes": writes})
            if port["class"] == "unconnected":
                unconnected.append(port["port"])
        if unconnected:
            notes["unconnected_instance_ports"].append({"instance": inst["name"], "ports": unconnected})

    # 文: 書き込みの無い文（assert 等）と、誰にも読まれない値だけを作る文（デバッグ用）を除外
    stmts = []
    for stmt in scope["statements"]:
        if not [w for w in stmt["writes"] if w not in global_signals]:
            notes["dropped_no_write"].append(stmt["id"])
        else:
            stmts.append(stmt)
    external_reads = set()
    for block in blocks.values():
        external_reads |= block["reads"]
    alive = {s["id"] for s in stmts}
    changed = True
    while changed:
        changed = False
        for stmt in stmts:
            if stmt["id"] not in alive:
                continue
            others = set(external_reads)
            for other in stmts:
                if other["id"] in alive and other["id"] != stmt["id"]:
                    others.update(other["reads"])
            if not set(stmt["writes"]) & others:
                alive.discard(stmt["id"])
                notes["dropped_dead"].append({"id": stmt["id"], "writes": stmt["writes"]})
                changed = True
    stmts = [s for s in stmts if s["id"] in alive]

    # 文のブロック化
    groups: dict[str, list[dict]] = defaultdict(list)
    if cfg["mode"] == "instances+glue":
        # 同じ外部出力ポート群（例: iomem_*）を駆動する文も同じクラスタとする
        port_group = {p["name"]: group_of(p["name"])["key"] for p in scope["ports"] if p["dir"] != "input"}
        find, union = _union_find(len(stmts))
        for i, a in enumerate(stmts):
            a_r = set(a["reads"]) - global_signals
            a_w = set(a["writes"]) - global_signals
            a_g = {port_group[s] for s in a_w if s in port_group}
            for j in range(i + 1, len(stmts)):
                b = stmts[j]
                b_r = set(b["reads"]) - global_signals
                b_w = set(b["writes"]) - global_signals
                b_g = {port_group[s] for s in b_w if s in port_group}
                if a_w & b_r or b_w & a_r or a_r & b_r or a_g & b_g:
                    union(i, j)
        for i, stmt in enumerate(stmts):
            groups[f"glue:{find(i)}"].append(stmt)
        titles = cfg.get("cluster_titles", {})
        glosses = cfg.get("cluster_gloss", {})
        for key, members in list(groups.items()):
            writes = set().union(*(m["writes"] for m in members))
            title = next((t for sig, t in titles.items() if sig in writes), None)
            gloss = next((g for sig, g in glosses.items() if sig in writes), None)
            new_block(key, "glue", title or ("グルー論理: " + ", ".join(compress_names(writes, 3))), gloss=gloss)
    else:
        sections = cfg["sections"]  # [(line, title, gloss)]
        rules = cfg.get("prefix_rules", [])
        for stmt in stmts:
            key = None
            for rule in rules:
                hits = sum(1 for w in stmt["writes"] if any(w.startswith(p) for p in rule["prefixes"]))
                if hits * 2 > len(stmt["writes"]):
                    key = f"rule:{rule['key']}"
                    break
            if key is None:
                key = "sec:header"
                if stmt["file"] == cfg["section_file"]:
                    for line, title, _ in sections:
                        if stmt["line"] >= line:
                            key = f"sec:{title}"
            groups[key].append(stmt)
        for key in groups:
            if key.startswith("rule:"):
                rule = next(r for r in rules if f"rule:{r['key']}" == key)
                new_block(key, "section", rule["title"], gloss=rule.get("gloss"))
            elif key == "sec:header":
                writes = set().union(*(m["writes"] for m in groups[key]))
                new_block(key, "section", cfg.get("header_title", "モジュール冒頭"),
                          gloss=cfg.get("header_gloss") or "書込み: " + ", ".join(compress_names(writes, 4)))
            else:
                title = key[4:]
                gloss = next((g for _, t, g in sections if t == title), None)
                new_block(key, "section", title, gloss=gloss)
    kind_names = {"assign": "assign", "decl_assign": "wire初期化", "always_ff": "always(FF)",
                  "always_comb": "always@*", "conn_logic": "接続式"}
    for key, members in groups.items():
        block = blocks[key]
        for stmt in members:
            reads = [s for s in stmt["reads"] if s not in global_signals]
            writes = [s for s in stmt["writes"] if s not in global_signals]
            block["reads"].update(reads)
            block["writes"].update(writes)
            block["members"].append({"id": stmt["id"], "reads": reads, "writes": writes, "kind": stmt["kind"],
                                     "expr": stmt.get("expr")})
        counts: dict[str, int] = defaultdict(int)
        for stmt in members:
            counts[kind_names[stmt["kind"]]] += 1
        lines = sorted((m["file"], m["line"]) for m in members)
        files = sorted({f for f, _ in lines})
        span = "; ".join(
            f"{f.rsplit('/', 1)[-1]}:{min(l for g, l in lines if g == f)}–{max(l for g, l in lines if g == f)}"
            for f in files)
        if block.get("gloss"):
            block["sub"].append(block["gloss"])
        block["sub"].append(" / ".join(f"{k}×{v}" for k, v in counts.items()))
        block["sub"].append(span)
        block["evidence"] = span

    for block in blocks.values():
        if block["kind"] in ("port_in", "port_out"):
            block["sub"] = compress_names([p["name"] for p in block["ports"]], 6)

    # エッジ
    writers: dict[str, set] = defaultdict(set)
    readers: dict[str, set] = defaultdict(set)
    for block in blocks.values():
        for sig in block["writes"]:
            writers[sig].add(block["id"])
        for sig in block["reads"]:
            readers[sig].add(block["id"])
    pairs: dict[tuple, set] = defaultdict(set)
    for sig, srcs in writers.items():
        for src in srcs:
            for dst in readers.get(sig, ()):
                if dst != src:
                    pairs[(src, dst)].add(sig)
    notes["unused_signals"] = sorted(s for s in writers if not readers.get(s))
    notes["undriven_signals"] = sorted(s for s in readers if not writers.get(s))
    edges = []
    for (src, dst), sigs in sorted(pairs.items()):
        src_ev = sorted({m["id"] for m in blocks[src]["members"] if set(m["writes"]) & sigs})
        dst_ev = sorted({m["id"] for m in blocks[dst]["members"] if set(m["reads"]) & sigs})
        edges.append({"src": src, "dst": dst, "signals": sorted(sigs, key=_natural),
                      "bits": sum(widths.get(s, 1) for s in sigs), "src_evidence": src_ev, "dst_evidence": dst_ev})
    connected = {e["src"] for e in edges} | {e["dst"] for e in edges}
    for bid in list(blocks):
        if bid not in connected:
            notes["isolated_blocks"].append(bid)
            del blocks[bid]
    out_blocks = []
    for block in blocks.values():
        out_blocks.append({k: (sorted(v, key=_natural) if isinstance(v, set) else v) for k, v in block.items()})
    return {"scope": scope["scope"], "module": scope["module"], "blocks": out_blocks, "edges": edges, "notes": notes}


# ---------------------------------------------------------------- レイアウト

class Layout:
    def __init__(self, graph: dict, cfg: dict) -> None:
        self.graph = graph
        self.cfg = cfg
        self.blocks = {b["id"]: b for b in graph["blocks"]}
        self.edges = graph["edges"]
        hint = cfg.get("order_hint", [])

        def rank(i: int, bid: str) -> int:
            if bid in hint:
                return hint.index(bid)
            kind = f"kind:{self.blocks[bid]['kind']}"
            return hint.index(kind) if kind in hint else len(hint) + i

        self.rank = {bid: rank(i, bid) for i, bid in enumerate(self.blocks)}
        self._cycle_removal()
        self._layering()
        self._dummies()
        self._ordering()
        self._sizes()
        self._coordinates()
        self._anchors()
        # エッジ番号と色はこの配置から決める（直交化の後処理をしても番号・色が変わらないように）
        self.base_pos = self.pos
        self.base_anchor = self.anchor

    def _cycle_removal(self) -> None:
        out: dict[str, list] = defaultdict(list)
        for i, edge in enumerate(self.edges):
            out[edge["src"]].append(i)
        state: dict[str, int] = {}
        self.reversed: set[int] = set()
        self.discovery: list[str] = []

        def dfs(node: str) -> None:
            state[node] = 1
            self.discovery.append(node)
            for i in sorted(out[node], key=lambda k: self.rank[self.edges[k]["dst"]]):
                dst = self.edges[i]["dst"]
                if state.get(dst) == 1:
                    self.reversed.add(i)
                elif dst not in state:
                    dfs(dst)
            state[node] = 2

        roots = sorted(self.blocks, key=lambda b: (self.blocks[b]["kind"] != "port_in", self.rank[b]))
        for root in roots:
            if root not in state:
                dfs(root)

    def dag_edge(self, i: int) -> tuple[str, str]:
        edge = self.edges[i]
        return (edge["dst"], edge["src"]) if i in self.reversed else (edge["src"], edge["dst"])

    def _layering(self) -> None:
        preds: dict[str, list] = defaultdict(list)
        succs: dict[str, list] = defaultdict(list)
        for i in range(len(self.edges)):
            u, v = self.dag_edge(i)
            preds[v].append(u)
            succs[u].append(v)
        layer: dict[str, int] = {}
        indeg = {b: len(preds[b]) for b in self.blocks}
        queue = [b for b in self.blocks if indeg[b] == 0]
        order = []
        while queue:
            node = queue.pop(0)
            order.append(node)
            for v in succs[node]:
                indeg[v] -= 1
                if indeg[v] == 0:
                    queue.append(v)
        for node in order:
            kind = self.blocks[node]["kind"]
            base = 0 if kind == "port_in" else 1
            layer[node] = max([base] + [layer[u] + 1 for u in preds[node] if self.blocks[u]["kind"] != "port_out"])
        # 後続だけを持つ内部ブロックは、後続の直前の層まで右へ寄せる（入力ポートからの長い線を減らす）
        for node in reversed(order):
            kind = self.blocks[node]["kind"]
            if kind in ("port_in", "port_out") or not succs[node]:
                continue
            inner = [layer[v] for v in succs[node] if self.blocks[v]["kind"] != "port_out"]
            if inner and all(self.blocks[u]["kind"] == "port_in" for u in preds[node]):
                layer[node] = max(layer[node], min(inner) - 1)
        last = max([layer[b] for b in self.blocks if self.blocks[b]["kind"] != "port_out"] + [1]) + 1
        for b in self.blocks:
            if self.blocks[b]["kind"] == "port_out":
                layer[b] = last
        self.layer = layer
        self.n_layers = last + 1

    def _dummies(self) -> None:
        self.chains: dict[int, list[str]] = {}
        self.node_layer = dict(self.layer)
        for i in range(len(self.edges)):
            u, v = self.dag_edge(i)
            chain = [u]
            for lyr in range(self.layer[u] + 1, self.layer[v]):
                dummy = f"~{i}~{lyr}"
                self.node_layer[dummy] = lyr
                chain.append(dummy)
            chain.append(v)
            self.chains[i] = chain

    def segments(self) -> list[tuple[str, str]]:
        return [(c[k], c[k + 1]) for c in self.chains.values() for k in range(len(c) - 1)]

    def _crossings(self, orders) -> int:
        pos = {n: i for order in orders for i, n in enumerate(order)}
        by_layer: dict[int, list] = defaultdict(list)
        for u, v in self.segments():
            by_layer[self.node_layer[u]].append((pos[u], pos[v]))
        total = 0
        for segs in by_layer.values():
            for a in range(len(segs)):
                for b in range(a + 1, len(segs)):
                    if (segs[a][0] - segs[b][0]) * (segs[a][1] - segs[b][1]) < 0:
                        total += 1
        return total

    def _ordering(self) -> None:
        disc = {n: i for i, n in enumerate(self.discovery)}
        orders: list[list[str]] = [[] for _ in range(self.n_layers)]
        for node, lyr in self.node_layer.items():
            orders[lyr].append(node)
        for lyr in range(self.n_layers):
            orders[lyr].sort(key=lambda n: (disc.get(n, 0) if not n.startswith("~") else
                                            disc.get(self.edges[int(n.split("~")[1])]["src"], 0) + 0.5))
        up: dict[str, list] = defaultdict(list)
        down: dict[str, list] = defaultdict(list)
        for u, v in self.segments():
            down[u].append(v)
            up[v].append(u)
        best = [list(o) for o in orders]
        best_cross = self._crossings(best)
        for it in range(24):
            downward = it % 2 == 0
            rng = range(1, self.n_layers) if downward else range(self.n_layers - 2, -1, -1)
            for lyr in rng:
                ref = orders[lyr - 1] if downward else orders[lyr + 1]
                pos = {n: i for i, n in enumerate(ref)}
                cur = {n: i for i, n in enumerate(orders[lyr])}

                def bary(node: str) -> float:
                    nbrs = up[node] if downward else down[node]
                    if not nbrs:
                        return cur[node]
                    return sum(pos[n] for n in nbrs) / len(nbrs)

                orders[lyr].sort(key=lambda n: (bary(n), cur[n]))
            cross = self._crossings(orders)
            if cross < best_cross:
                best, best_cross = [list(o) for o in orders], cross
        self.orders = best
        self.crossings = best_cross

    def _sizes(self) -> None:
        self.size: dict[str, tuple[float, float]] = {}
        sides: dict[tuple[str, str], int] = defaultdict(int)
        for i, edge in enumerate(self.edges):
            if i in self.reversed:
                sides[(edge["src"], "L")] += 1
                sides[(edge["dst"], "R")] += 1
            else:
                sides[(edge["src"], "R")] += 1
                sides[(edge["dst"], "L")] += 1
        for bid, block in self.blocks.items():
            width = max([text_w(block["title"], TITLE_FS, True)] + [text_w(s, SUB_FS) for s in block["sub"]]) + 26
            width = max(width, 130)
            height = 12 + 18 + 15 * len(block["sub"]) + 8
            anchors = max(sides[(bid, "L")], sides[(bid, "R")])
            height = max(height, anchors * ANCHOR_GAP + 18)
            self.size[bid] = (width, height)
        for node in self.node_layer:
            if node.startswith("~"):
                self.size[node] = (0.0, DUMMY_H)

    def _coordinates(self) -> None:
        col_w = [max([self.size[n][0] for n in order] + [40]) for order in self.orders]
        self.col_x = []
        x = 0.0
        for lyr in range(self.n_layers):
            self.col_x.append(x)
            x += col_w[lyr] + LAYER_GAP
        self.col_w = col_w
        self.width = x - LAYER_GAP
        nbrs: dict[str, list] = defaultdict(list)
        for u, v in self.segments():
            nbrs[u].append(v)
            nbrs[v].append(u)
        y: dict[str, float] = {}

        def gap(a: str, b: str) -> float:
            return 10 if a.startswith("~") or b.startswith("~") else NODE_GAP

        def place(order: list[str], desired: dict[str, float]) -> None:
            # 間隔制約つきで desired との二乗誤差を最小化（PAVA による等調回帰）。一方向に押すだけだと全体が漂流する
            offs = [0.0]
            for k in range(1, len(order)):
                offs.append(offs[-1] + self.size[order[k - 1]][1] + gap(order[k - 1], order[k]))
            pools: list[list[float]] = []
            for k, n in enumerate(order):
                pools.append([desired[n] - self.size[n][1] / 2 - offs[k], 1.0])
                while len(pools) > 1 and pools[-2][0] / pools[-2][1] > pools[-1][0] / pools[-1][1]:
                    s, c = pools.pop()
                    pools[-1][0] += s
                    pools[-1][1] += c
            k = 0
            for s, c in pools:
                for _ in range(int(c)):
                    y[order[k]] = s / c + offs[k] + self.size[order[k]][1] / 2
                    k += 1

        # 各層を中央揃えで積み、隣接平均へ緩和する（ダミー節点は減衰なしで追従させ、長い迂回線の階段化を防ぐ）
        for order in self.orders:
            place(order, {n: 0.0 for n in order})
        for it in range(300):
            rng = range(self.n_layers) if it % 2 == 0 else range(self.n_layers - 1, -1, -1)
            for lyr in rng:
                order = self.orders[lyr]
                desired = {}
                for n in order:
                    ys = [y[m] for m in nbrs[n]]
                    if not ys:
                        desired[n] = y[n]
                    elif n.startswith("~"):
                        desired[n] = sum(ys) / len(ys)
                    else:
                        desired[n] = 0.5 * y[n] + 0.5 * sum(ys) / len(ys)
                place(order, desired)
        top = min(y[n] - self.size[n][1] / 2 for n in y)
        self.pos: dict[str, tuple[float, float]] = {}
        for n in y:
            w, h = self.size[n]
            lyr = self.node_layer[n]
            self.pos[n] = (self.col_x[lyr] + (self.col_w[lyr] - w) / 2, y[n] - h / 2 - top)
        self.height = max(self.pos[n][1] + self.size[n][1] for n in self.pos)

    def center_y(self, node: str) -> float:
        return self.pos[node][1] + self.size[node][1] / 2

    def _anchors(self) -> None:
        slots: dict[tuple[str, str], list] = defaultdict(list)
        for i, edge in enumerate(self.edges):
            chain = self.chains[i]
            src_side, dst_side = ("L", "R") if i in self.reversed else ("R", "L")
            src_next = chain[-2] if i in self.reversed else chain[1]
            dst_prev = chain[1] if i in self.reversed else chain[-2]
            slots[(edge["src"], src_side)].append((self.center_y(src_next), i, "src"))
            slots[(edge["dst"], dst_side)].append((self.center_y(dst_prev), i, "dst"))
        self.anchor: dict[tuple[int, str], tuple[float, float]] = {}
        for (node, side), items in slots.items():
            items.sort()
            x0, y0 = self.pos[node]
            w, h = self.size[node]
            k = len(items)
            spacing = min(ANCHOR_GAP * 1.6, (h - 14) / max(k, 1))
            for idx, (_, i, end) in enumerate(items):
                ay = y0 + h / 2 + (idx - (k - 1) / 2) * spacing
                self.anchor[(i, end)] = (x0 + (w if side == "R" else 0), ay)

    def path_points(self, i: int) -> tuple[list[tuple[float, float]], list[bool]]:
        """描画用の点列と、各区間が「ダミー節点の列を水平に横切る直線」かどうか。"""
        chain = self.chains[i]
        mids = chain[1:-1]
        points = [self.anchor[(i, "src")]]
        straight: list[bool] = []
        for dummy in (reversed(mids) if i in self.reversed else mids):
            lyr = self.node_layer[dummy]
            yy = self.center_y(dummy)
            left, right = (self.col_x[lyr], yy), (self.col_x[lyr] + self.col_w[lyr], yy)
            points += [right, left] if i in self.reversed else [left, right]
            straight += [False, True]
        points.append(self.anchor[(i, "dst")])
        straight.append(False)
        return points, straight


# ---------------------------------------------------------------- 直交化の後処理

ORTHO_PITCH = 16       # ブロックの同じ辺に並ぶ端子の間隔
ORTHO_PAD = 12         # ブロックの角から最初の端子まで
ORTHO_NODE_GAP = 30    # 同じ層のブロックどうしの間隔
ORTHO_LINE_GAP = 14    # 列を横切る線どうし・線とブロックの間隔
ORTHO_TRACK_GAP = 12   # チャネル内の縦線どうしの最小間隔
ORTHO_CH_MARGIN = 34   # チャネルの両端から縦線までの最小距離（矢印とバッジの余地）
ORTHO_LAYER_GAP = 140  # チャネル幅の最小値
ORTHO_TRIALS = 64      # エッジの処理順を変えて整列を試す回数（固定シードの乱数順＋規則順 4 通り）
ORTHO_SEED = 20261209


class _DiffSystem:
    """x[v] >= x[u] + w の連立不等式（差分制約）。

    最小解（仮想始点からの最長路）を保持し、制約を追加するたびに差分だけ再計算する。
    追加で正の閉路ができる（= 矛盾する）場合は追加を取り消して False を返す。
    """

    def __init__(self, names: list, cons: list) -> None:
        self.names = list(names)
        self.idx = {n: k for k, n in enumerate(self.names)}
        self.out: list[list[tuple[int, int]]] = [[] for _ in self.names]
        self.p = [0] * len(self.names)
        if not self.add(cons):
            raise ValueError("基本制約が矛盾しています")

    def add(self, cons: list) -> bool:
        p = list(self.p)
        depth: dict[int, int] = {}
        queue: deque[int] = deque()
        queued: set[int] = set()
        added: list[int] = []
        for u, v, w in cons:
            ui, vi = self.idx[u], self.idx[v]
            self.out[ui].append((vi, w))
            added.append(ui)
            if p[ui] + w > p[vi]:
                p[vi] = p[ui] + w
                depth[vi] = 1
                if vi not in queued:
                    queue.append(vi)
                    queued.add(vi)
        limit = len(self.names) + 1
        while queue:
            u = queue.popleft()
            queued.discard(u)
            for v, w in self.out[u]:
                if p[u] + w > p[v]:
                    p[v] = p[u] + w
                    depth[v] = depth.get(u, 0) + 1
                    if depth[v] > limit:
                        for ui in reversed(added):
                            self.out[ui].pop()
                        return False
                    if v not in queued:
                        queue.append(v)
                        queued.add(v)
        self.p = p
        return True

    def maximal(self, top: int) -> list[int]:
        """全変数 <= top の範囲での最大解。"""
        rin: list[list[tuple[int, int]]] = [[] for _ in self.names]
        for u, outs in enumerate(self.out):
            for v, w in outs:
                rin[v].append((u, w))
        z = [0] * len(self.names)
        queue = deque(range(len(self.names)))
        queued = set(queue)
        while queue:
            v = queue.popleft()
            queued.discard(v)
            for u, w in rin[v]:
                if z[v] + w > z[u]:
                    z[u] = z[v] + w
                    if u not in queued:
                        queue.append(u)
                        queued.add(u)
        return [top - zz for zz in z]


def _order_tracks(items: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
    """1 つのチャネル内の縦線（エッジ i が y1 から y2 へ移る）を左から並べる順序。

    a を b の左に置くと、a の右側の水平線が b の縦線を横切るか、b の左側の水平線が a の縦線を横切る。
    その数を費用として、規則的な初期順序から隣接交換の局所探索で減らす。同じ高さの水平線が重なる順序は禁止。
    """
    def inside(v: int, it) -> bool:
        lo, hi = sorted((it[1], it[2]))
        return lo < v < hi

    def cost(a, b) -> int:
        if b[1] == a[2]:
            return 1000
        return int(inside(a[2], b)) + int(inside(b[1], a))

    def total(order) -> int:
        return sum(cost(order[x], order[z]) for x in range(len(order)) for z in range(x + 1, len(order)))

    down = [it for it in items if it[2] > it[1]]
    up = [it for it in items if it[2] < it[1]]
    starts = [sorted(down, key=lambda it: (-it[1], it[0])) + sorted(up, key=lambda it: (it[1], it[0])),
              sorted(up, key=lambda it: (it[1], it[0])) + sorted(down, key=lambda it: (-it[1], it[0])),
              sorted(items, key=lambda it: (it[1], it[0])),
              sorted(items, key=lambda it: (-it[1], it[0]))]
    best, best_cost = None, None
    for order in starts:
        order = list(order)
        improved = True
        while improved:
            improved = False
            for k in range(len(order) - 1):
                if cost(order[k + 1], order[k]) < cost(order[k], order[k + 1]):
                    order[k], order[k + 1] = order[k + 1], order[k]
                    improved = True
        c = total(order)
        if best_cost is None or c < best_cost:
            best, best_cost = order, c
    return best or []


def _simplify(path: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for p in path:
        if out and abs(p[0] - out[-1][0]) < 1e-6 and abs(p[1] - out[-1][1]) < 1e-6:
            continue
        if len(out) >= 2:
            a, b = out[-2], out[-1]
            if (abs(a[0] - b[0]) < 1e-6 and abs(b[0] - p[0]) < 1e-6) or \
                    (abs(a[1] - b[1]) < 1e-6 and abs(b[1] - p[1]) < 1e-6):
                out[-1] = p
                continue
        out.append(p)
    return out


class OrthoLayout(Layout):
    """直交化の後処理。Layout の層割当と層内の順序はそのまま使い、y 方向の配置と経路をやり直す。

    1. ブロックの上端・下端、各エッジの両端の端子、ダミー節点（層をまたぐ線の通過点）の y を整数の変数とし、
       ブロックの最小の高さ、端子の並び順と間隔、同じ層の要素どうしの重なり禁止を差分制約で表す。
    2. エッジの経路上で隣り合う 2 点の y を等しくする（= その区間を水平にする）等式を、矛盾しない範囲で貪欲に足す。
       第 1 段でエッジ全体の直線化（曲がり 0 回）を試み、第 2 段で残りのエッジを 1 区間だけ残して揃える
       （縦線 1 本 = 曲がり 2 回）。エッジの処理順を変えて ORTHO_TRIALS 回試し、
       曲がり 3 回以上のエッジの本数→曲がりの総数→図の高さ の順に小さいものを採る。
    3. 各変数を、取りうる範囲（最小解と最大解）の中点に置く。ブロックは端子を囲む最小の高さに縮め、端子群の中央に寄せる。
    4. 層間のチャネルに縦線のトラックを割り当てる。縦線の多いチャネルは広げる。
    """

    def __init__(self, graph: dict, cfg: dict) -> None:
        super().__init__(graph, cfg)
        self._ortho_variables()
        self._ortho_align()
        self._ortho_place()
        self._ortho_route()

    @staticmethod
    def _top(node: str) -> tuple:
        return ("D", node) if node.startswith("~") else ("T", node)

    @staticmethod
    def _bottom(node: str) -> tuple:
        return ("D", node) if node.startswith("~") else ("B", node)

    def _ortho_variables(self) -> None:
        rank = {n: k for order in self.orders for k, n in enumerate(order)}
        names: list[tuple] = []
        cons: list[tuple] = []
        self.hmin: dict[str, int] = {}
        for bid, block in self.blocks.items():
            names += [("T", bid), ("B", bid)]
            self.hmin[bid] = 12 + 18 + 15 * len(block["sub"]) + 8
            cons.append((("T", bid), ("B", bid), self.hmin[bid]))
        sides: dict[tuple[str, str], list] = defaultdict(list)
        self.pts: dict[int, list[tuple]] = {}
        for i, chain in self.chains.items():
            names += [("A", i, 0), ("A", i, 1)]
            sides[(chain[0], "R")].append((rank[chain[1]], i, ("A", i, 0)))
            sides[(chain[-1], "L")].append((rank[chain[-2]], i, ("A", i, 1)))
            self.pts[i] = [("A", i, 0)] + [("D", d) for d in chain[1:-1]] + [("A", i, 1)]
        names += [("D", n) for n in self.node_layer if n.startswith("~")]
        for (bid, _), items in sides.items():
            items.sort()
            vs = [v for _, _, v in items]
            cons.append((("T", bid), vs[0], ORTHO_PAD))
            cons.append((vs[-1], ("B", bid), ORTHO_PAD))
            cons += [(a, b, ORTHO_PITCH) for a, b in zip(vs, vs[1:])]
        for order in self.orders:
            for u, v in zip(order, order[1:]):
                both_blocks = not u.startswith("~") and not v.startswith("~")
                cons.append((self._bottom(u), self._top(v), ORTHO_NODE_GAP if both_blocks else ORTHO_LINE_GAP))
        self.var_names = names
        self.base_cons = cons

    def _pairs(self, i: int) -> list[tuple[tuple, tuple]]:
        pts = self.pts[i]
        return list(zip(pts, pts[1:]))

    @staticmethod
    def _eq(pairs) -> list[tuple]:
        return [(a, b, 0) for a, b in pairs] + [(b, a, 0) for a, b in pairs]

    def _align_trial(self, order: list[int]):
        system = _DiffSystem(self.var_names, self.base_cons)
        plan: dict[int, tuple[int, ...]] = {}
        for i in order:
            if system.add(self._eq(self._pairs(i))):
                plan[i] = ()
        jogs: Counter = Counter()
        for i in order:
            if i in plan:
                continue
            pairs = self._pairs(i)
            chain = self.chains[i]
            m = len(pairs)
            pref = list(dict.fromkeys([m - 1, 0] + list(range(1, m - 1))))
            cands = sorted(range(m), key=lambda k: (jogs[self.node_layer[chain[k]]], pref.index(k)))
            for k in cands:
                if system.add(self._eq(pairs[:k] + pairs[k + 1:])):
                    plan[i] = (k,)
                    jogs[self.node_layer[chain[k]]] += 1
                    break
            else:
                plan[i] = tuple(k for k in range(m) if not system.add(self._eq([pairs[k]])))
        bends = sum(2 * len(v) for v in plan.values())
        over = sum(1 for v in plan.values() if len(v) > 1)
        return (over, bends, max(system.p)), plan, system

    def _ortho_align(self) -> None:
        n = len(self.edges)
        span = {i: len(self.pts[i]) - 1 for i in range(n)}
        bits = {i: self.edges[i]["bits"] for i in range(n)}
        orders = [sorted(range(n), key=lambda i: (-bits[i], i)),
                  sorted(range(n), key=lambda i: (span[i], -bits[i], i)),
                  sorted(range(n), key=lambda i: (-span[i], -bits[i], i)),
                  list(range(n))]
        rnd = random.Random(ORTHO_SEED)
        while len(orders) < ORTHO_TRIALS:
            order = list(range(n))
            rnd.shuffle(order)
            orders.append(order)
        best = None
        for order in orders:
            result = self._align_trial(order)
            if best is None or result[0] < best[0]:
                best = result
        (self.align_over2, self.align_bends, self.align_height), self.align_plan, self.system = best
        self.align_trials = len(orders)

    def _ortho_place(self) -> None:
        system = self.system
        lo = system.p
        hi = system.maximal(max(lo))
        y = {name: (lo[k] + hi[k]) // 2 for k, name in enumerate(system.names)}
        anchors_of: dict[str, list[int]] = defaultdict(list)
        for i, pts in self.pts.items():
            anchors_of[self.chains[i][0]].append(y[pts[0]])
            anchors_of[self.chains[i][-1]].append(y[pts[-1]])
        for bid in self.blocks:
            t0, b0 = y[("T", bid)], y[("B", bid)]
            ys = anchors_of.get(bid)
            if ys:
                a0, a1 = min(ys), max(ys)
                need = max(self.hmin[bid], a1 - a0 + 2 * ORTHO_PAD)
                lo_t = max(t0, a1 + ORTHO_PAD - need)
                hi_t = min(b0 - need, a0 - ORTHO_PAD)
                t = min(max((a0 + a1) // 2 - need // 2, lo_t), hi_t)
            else:
                need = self.hmin[bid]
                t = (t0 + b0 - need) // 2
            y[("T", bid)], y[("B", bid)] = t, t + need
        top = min(y.values())
        self.y = {k: v - top for k, v in y.items()}

    def _ortho_route(self) -> None:
        y = self.y
        jogs: dict[int, list] = defaultdict(list)
        for i, pts in self.pts.items():
            chain = self.chains[i]
            for k in range(len(pts) - 1):
                y1, y2 = y[pts[k]], y[pts[k + 1]]
                if y1 != y2:
                    jogs[self.node_layer[chain[k]]].append((i, y1, y2))
        self.track_order = {c: _order_tracks(items) for c, items in jogs.items()}
        chan_w = [max(ORTHO_LAYER_GAP, 2 * ORTHO_CH_MARGIN + (len(jogs.get(c, [])) - 1) * ORTHO_TRACK_GAP)
                  for c in range(self.n_layers - 1)]
        self.col_x = []
        x = 0.0
        for lyr in range(self.n_layers):
            self.col_x.append(x)
            x += self.col_w[lyr] + (chan_w[lyr] if lyr < self.n_layers - 1 else 0)
        self.width = x
        track_x: dict[tuple[int, int], float] = {}
        for c, order in self.track_order.items():
            x0, x1 = self.col_x[c] + self.col_w[c], self.col_x[c + 1]
            k = len(order)
            step = min(2 * ORTHO_TRACK_GAP, (x1 - x0 - 2 * ORTHO_CH_MARGIN) / (k - 1)) if k > 1 else 0.0
            start = (x0 + x1) / 2 - step * (k - 1) / 2
            for idx, (i, _, _) in enumerate(order):
                track_x[(c, i)] = start + idx * step
        self.pos = {}
        self.size = dict(self.size)
        for node, lyr in self.node_layer.items():
            if node.startswith("~"):
                self.pos[node] = (self.col_x[lyr], float(y[("D", node)]))
                self.size[node] = (self.col_w[lyr], 0.0)
            else:
                w = self.size[node][0]
                t, b = y[("T", node)], y[("B", node)]
                self.pos[node] = (self.col_x[lyr] + (self.col_w[lyr] - w) / 2, float(t))
                self.size[node] = (w, float(b - t))
        self.height = max(self.pos[n][1] + self.size[n][1] for n in self.blocks)
        self.anchor = {}
        self.routes: dict[int, list[tuple[float, float]]] = {}
        for i, pts in self.pts.items():
            chain = self.chains[i]
            left, right = chain[0], chain[-1]
            xl = self.pos[left][0] + self.size[left][0]
            xr = self.pos[right][0]
            left_end, right_end = ("dst", "src") if i in self.reversed else ("src", "dst")
            self.anchor[(i, left_end)] = (xl, float(y[pts[0]]))
            self.anchor[(i, right_end)] = (xr, float(y[pts[-1]]))
            path = [(xl, float(y[pts[0]]))]
            for k in range(len(pts) - 1):
                c = self.node_layer[chain[k]]
                y1, y2 = float(y[pts[k]]), float(y[pts[k + 1]])
                if y1 != y2:
                    path += [(track_x[(c, i)], y1), (track_x[(c, i)], y2)]
                nxt = chain[k + 1]
                if nxt.startswith("~"):
                    path += [(self.col_x[c + 1], y2), (self.col_x[c + 1] + self.col_w[c + 1], y2)]
                else:
                    path.append((xr, y2))
            path = _simplify(path)
            if i in self.reversed:
                path.reverse()
            self.routes[i] = path


# ---------------------------------------------------------------- 経路の計測（曲線版・直交版の比較用）

def _orient(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _proper_cross(p1, p2, q1, q2) -> bool:
    d1, d2 = _orient(p1, p2, q1), _orient(p1, p2, q2)
    d3, d4 = _orient(q1, q2, p1), _orient(q1, q2, p2)
    eps = 1e-9
    return ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and \
        ((d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps))


def _seg_hits_rect(p, q, rect) -> bool:
    """線分 pq が矩形の内部（境界から 1px 内側）を通るか（Liang–Barsky）。"""
    x0, y0, x1, y1 = rect[0] + 1, rect[1] + 1, rect[2] - 1, rect[3] - 1
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dy, p[1] - y0), (dy, y1 - p[1])):
        if abs(pp) < 1e-12:
            if qq < 0:
                return False
            continue
        t = qq / pp
        if pp < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return t1 - t0 > 1e-9


def _bbox(points) -> tuple[float, float, float, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def measure_routes(polylines: dict[int, list[tuple[float, float]]], bends: dict[int, int],
                   rects: list[tuple[float, float, float, float]]) -> dict:
    """エッジ経路の比較指標: 曲がり回数、直線のエッジ数、エッジどうしの交差数、線の重なり、ブロック貫通。"""
    segs = {i: [(a, b) for a, b in zip(pl, pl[1:])] for i, pl in polylines.items()}
    boxes = {i: _bbox(pl) for i, pl in polylines.items()}
    crossings = 0
    overlaps = 0
    keys = sorted(segs)
    for x, i in enumerate(keys):
        for j in keys[x + 1:]:
            bi, bj = boxes[i], boxes[j]
            if bi[2] < bj[0] or bj[2] < bi[0] or bi[3] < bj[1] or bj[3] < bi[1]:
                continue
            for a, b in segs[i]:
                for c, d in segs[j]:
                    if max(a[0], b[0]) < min(c[0], d[0]) or max(c[0], d[0]) < min(a[0], b[0]) or \
                            max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1]):
                        continue
                    if _proper_cross(a, b, c, d):
                        crossings += 1
                    elif abs(a[1] - b[1]) < 0.5 and abs(c[1] - d[1]) < 0.5 and abs(a[1] - c[1]) < 0.5:
                        if min(max(a[0], b[0]), max(c[0], d[0])) - max(min(a[0], b[0]), min(c[0], d[0])) > 0.5:
                            overlaps += 1
                    elif abs(a[0] - b[0]) < 0.5 and abs(c[0] - d[0]) < 0.5 and abs(a[0] - c[0]) < 0.5:
                        if min(max(a[1], b[1]), max(c[1], d[1])) - max(min(a[1], b[1]), min(c[1], d[1])) > 0.5:
                            overlaps += 1
    block_hits = sum(1 for i in keys if any(_seg_hits_rect(a, b, r) for a, b in segs[i] for r in rects))
    values = [bends[i] for i in keys]
    return {"bends_total": sum(values), "bends_max": max(values, default=0),
            "straight_edges": sum(1 for v in values if v == 0),
            "edges_over_2_bends": sum(1 for v in values if v > 2),
            "edge_crossings": crossings, "line_overlaps": overlaps, "edges_through_blocks": block_hits}


# ---------------------------------------------------------------- SVG

def _bezier(p0, p1, t: float) -> tuple[float, float]:
    dx = (p1[0] - p0[0]) / 2
    c0 = (p0[0] + dx, p0[1])
    c1 = (p1[0] - dx, p1[1])
    mt = 1 - t
    x = mt ** 3 * p0[0] + 3 * mt * mt * t * c0[0] + 3 * mt * t * t * c1[0] + t ** 3 * p1[0]
    yy = mt ** 3 * p0[1] + 3 * mt * mt * t * c0[1] + 3 * mt * t * t * c1[1] + t ** 3 * p1[1]
    return x, yy


def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def _wrap(text: str, size: float, max_w: float) -> list[str]:
    words = text.split(" ")
    lines: list[str] = []
    cur = ""
    for word in words:
        trial = word if not cur else cur + " " + word
        if text_w(trial, size) > max_w and cur:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def render_svg(graph: dict, cfg: dict, style: str = "ortho") -> tuple[str, dict]:
    """style="ortho": 直交化の後処理を適用した図。style="curved": 後処理前の曲線の図（比較用）。"""
    lay = OrthoLayout(graph, cfg) if style == "ortho" else Layout(graph, cfg)
    blocks = lay.blocks
    color_of: dict[str, str] = {}
    for bid in sorted(blocks, key=lambda b: (lay.layer[b], lay.base_pos[b][1])):
        color_of[bid] = "#607d8b" if blocks[bid]["kind"] == "port_in" else PALETTE[len(color_of) % len(PALETTE)]

    # エッジ番号: 始点の層→始点y の順（後処理前の配置で決める）
    order = sorted(range(len(lay.edges)), key=lambda i: (lay.layer[lay.edges[i]["src"]],
                                                         lay.base_pos[lay.edges[i]["src"]][1],
                                                         lay.base_anchor[(i, "src")][1]))
    number = {i: k + 1 for k, i in enumerate(order)}
    for i, edge in enumerate(lay.edges):
        edge["no"] = number[i]
        edge["direction"] = "backward" if i in lay.reversed else "forward"

    margin = 30
    notes = cfg.get("header_notes", [])
    header_h = 46 + 17 * len(notes)
    boundary_pad = 26
    inner = [b for b in blocks if blocks[b]["kind"] not in ("port_in", "port_out")]
    boundary = None
    if inner:
        bx0 = min(lay.pos[b][0] for b in inner) - boundary_pad
        bx1 = max(lay.pos[b][0] + lay.size[b][0] for b in inner) + boundary_pad
        by0 = min(lay.pos[b][1] for b in inner) - boundary_pad - 8
        by1 = max(lay.pos[b][1] + lay.size[b][1] for b in inner) + boundary_pad
        bx0 = min(bx0, min(lay.col_x[lyr] for lyr in range(1, lay.n_layers - 1)) - boundary_pad)
        bx1 = max(bx1, max(lay.col_x[lyr] + lay.col_w[lyr] for lyr in range(1, lay.n_layers - 1)) + boundary_pad)
        boundary = (bx0, min(by0, -12), bx1, max(by1, lay.height + 12))
    # 境界ラベル（境界上端の 8px 上）がヘッダ注記と重ならない位置から図を始める
    diagram_top = header_h + 34 + max(0.0, -(boundary[1] if boundary else 0.0) - 12)
    diagram_h = max(lay.height, boundary[3] if boundary else 0.0)
    ox, oy = margin + 10, diagram_top
    total_w = lay.width + 2 * margin + 20

    # 凡例
    legend_rows = []
    legend_w = max(total_w - 2 * margin, 900)
    for i in order:
        edge = lay.edges[i]
        names = compress_names([display_signal(s) for s in edge["signals"]], cfg.get("legend_max_items", 14))
        head = f"{blocks[edge['src']]['title']} → {blocks[edge['dst']]['title']}（{edge['bits']} bit）: "
        lines = _wrap(head + ", ".join(names), SUB_FS, legend_w - 60)
        legend_rows.append((i, lines))
    legend_h = 40 + sum(16 * len(lines) + 4 for _, lines in legend_rows)
    total_w = max(total_w, legend_w + 2 * margin)
    total_h = diagram_top + diagram_h + 40 + legend_h

    out: list[str] = []
    out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w:.0f}" height="{total_h:.0f}" '
               f'viewBox="0 0 {total_w:.0f} {total_h:.0f}" font-family="{_esc(FONT)}">')
    out.append("<defs>")
    for color in sorted(set(color_of.values())):
        cid = color.lstrip("#")
        out.append(f'<marker id="arr{cid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="{color}"/></marker>')
    out.append("</defs>")
    out.append(f'<rect x="0" y="0" width="{total_w:.0f}" height="{total_h:.0f}" fill="#ffffff"/>')
    out.append(f'<text x="{margin}" y="32" font-size="19" font-weight="bold" fill="#212121">{_esc(cfg["title"])}</text>')
    for k, note in enumerate(notes):
        out.append(f'<text x="{margin}" y="{54 + 17 * k}" font-size="12" fill="#455a64">{_esc(note)}</text>')

    def P(x: float, yy: float) -> tuple[float, float]:
        return ox + x, oy + yy

    # モジュール境界
    if boundary:
        bx0, by0, bx1, by1 = boundary
        (x0, y0), (x1, y1) = P(bx0, by0), P(bx1, by1)
        out.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}" rx="10" '
                   f'fill="#fafafa" stroke="#90a4ae" stroke-width="1.5" stroke-dasharray="7 4"/>')
        out.append(f'<text x="{x0 + 10:.1f}" y="{y0 - 8:.1f}" font-size="13" font-weight="bold" fill="#546e7a">'
                   f'{_esc(cfg.get("boundary_label", graph["module"]))}</text>')

    # エッジ
    badges: list[tuple[float, float, int, str]] = []
    rects = [(P(*lay.pos[b]), lay.size[b]) for b in blocks]
    ortho = isinstance(lay, OrthoLayout)
    verticals: list[tuple[float, float, float]] = []
    if ortho:
        for route in lay.routes.values():
            for a, b in zip(route, route[1:]):
                if abs(a[0] - b[0]) < 1e-6:
                    verticals.append((ox + a[0], oy + min(a[1], b[1]), oy + max(a[1], b[1])))

    def free(x: float, yy: float) -> bool:
        for bx, by, _, _ in badges:
            if abs(bx - x) < 21 and abs(by - yy) < 21:
                return False
        for (rx, ry), (w, h) in rects:
            if rx - 10 < x < rx + w + 10 and ry - 10 < yy < ry + h + 10:
                return False
        for vx, vy0, vy1 in verticals:
            if abs(vx - x) < 12 and vy0 - 2 < yy < vy1 + 2:
                return False
        return True

    polylines: dict[int, list[tuple[float, float]]] = {}
    bends: dict[int, int] = {}
    for i in sorted(range(len(lay.edges)), key=lambda k: -lay.edges[k]["bits"]):
        edge = lay.edges[i]
        color = color_of[edge["src"]]
        if ortho:
            pts = [P(*p) for p in lay.routes[i]]
            d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}" + "".join(f" L{x:.1f},{yy:.1f}" for x, yy in pts[1:])
            polylines[i] = pts
            bends[i] = len(pts) - 2
            hsegs = sorted(((a, b) for a, b in zip(pts, pts[1:]) if abs(a[1] - b[1]) < 1e-6),
                           key=lambda ab: -abs(ab[1][0] - ab[0][0]))
            spot = None
            for a, b in hsegs:
                for t in (0.5, 0.35, 0.65, 0.22, 0.78, 0.12, 0.88):
                    cand = (a[0] + (b[0] - a[0]) * t, a[1])
                    if free(*cand):
                        spot = cand
                        break
                if spot:
                    break
            if spot is None:
                a, b = hsegs[0]
                spot = ((a[0] + b[0]) / 2, a[1])
        else:
            raw, straight = lay.path_points(i)
            pts = [P(*p) for p in raw]
            d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
            curves = []
            sampled = [pts[0]]
            n_bends = 0
            for a, b, is_straight in zip(pts, pts[1:], straight):
                if is_straight:
                    d += f" L{b[0]:.1f},{b[1]:.1f}"
                    sampled.append(b)
                else:
                    dx = (b[0] - a[0]) / 2
                    d += f" C{a[0] + dx:.1f},{a[1]:.1f} {b[0] - dx:.1f},{b[1]:.1f} {b[0]:.1f},{b[1]:.1f}"
                    curves.append((a, b))
                    sampled += [_bezier(a, b, k / 16) for k in range(1, 17)]
                    # S 字カーブ 1 つ（始点と終点の高さが違う）を曲がり 2 回と数える
                    n_bends += 2 if abs(b[1] - a[1]) > 0.5 else 0
            polylines[i] = sampled
            bends[i] = n_bends
            seg = max(curves, key=lambda ab: abs(ab[1][0] - ab[0][0])) if curves else (pts[0], pts[-1])
            spot = None
            for t in (0.5, 0.38, 0.62, 0.28, 0.72, 0.2, 0.8, 0.12, 0.88):
                cand = _bezier(seg[0], seg[1], t)
                if free(*cand):
                    spot = cand
                    break
            if spot is None:
                spot = _bezier(seg[0], seg[1], 0.5)
        sw = min(1.3 + 0.75 * math.log2(max(edge["bits"], 1)), 6.0)
        dash = ' stroke-dasharray="6 3"' if i in lay.reversed else ""
        out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw:.2f}" stroke-opacity="0.85"'
                   f'{dash} marker-end="url(#arr{color.lstrip("#")})"><title>{_esc(", ".join(edge["signals"]))}'
                   f'</title></path>')
        badges.append((spot[0], spot[1], number[i], color))

    # ブロック
    for bid, block in blocks.items():
        (x, yy), (w, h) = P(*lay.pos[bid]), lay.size[bid]
        fill, stroke = STYLE[block["kind"]]
        if block["kind"] in ("port_in", "port_out"):
            out.append(f'<rect x="{x:.1f}" y="{yy:.1f}" width="{w:.1f}" height="{h:.1f}" rx="3" fill="{fill}" '
                       f'stroke="{stroke}" stroke-width="1.4" stroke-dasharray="4 2"/>')
        else:
            out.append(f'<rect x="{x:.1f}" y="{yy:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" fill="{fill}" '
                       f'stroke="{stroke}" stroke-width="1.8"/>')
        text_h = 18 + 15 * len(block["sub"])
        ty = yy + (h - text_h) / 2 + 14
        out.append(f'<text x="{x + w / 2:.1f}" y="{ty:.1f}" font-size="{TITLE_FS}" font-weight="bold" '
                   f'text-anchor="middle" fill="#212121">{_esc(block["title"])}</text>')
        for k, sub in enumerate(block["sub"]):
            out.append(f'<text x="{x + w / 2:.1f}" y="{ty + 17 + 15 * k:.1f}" font-size="{SUB_FS}" '
                       f'text-anchor="middle" fill="#455a64">{_esc(sub)}</text>')

    for bx, by, no, color in badges:
        out.append(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="9.5" fill="{color}" stroke="#ffffff" stroke-width="1.5"/>')
        out.append(f'<text x="{bx:.1f}" y="{by + 3.8:.1f}" font-size="10.5" font-weight="bold" text-anchor="middle" '
                   f'fill="#ffffff">{no}</text>')

    # 凡例
    ly = diagram_top + diagram_h + 40
    out.append(f'<line x1="{margin}" y1="{ly - 14:.1f}" x2="{total_w - margin:.1f}" y2="{ly - 14:.1f}" '
               f'stroke="#cfd8dc"/>')
    out.append(f'<text x="{margin}" y="{ly + 6:.1f}" font-size="13" font-weight="bold" fill="#37474f">'
               f'エッジ凡例（番号 = 図中のバッジ。実線: 左→右、破線: 右→左に戻る接続。線幅 ∝ log2(ビット幅)）</text>')
    ly += 28
    for i, lines in legend_rows:
        color = color_of[lay.edges[i]["src"]]
        out.append(f'<circle cx="{margin + 10}" cy="{ly - 4:.1f}" r="9" fill="{color}"/>')
        out.append(f'<text x="{margin + 10}" y="{ly:.1f}" font-size="10" font-weight="bold" text-anchor="middle" '
                   f'fill="#ffffff">{number[i]}</text>')
        for k, line in enumerate(lines):
            out.append(f'<text x="{margin + 28}" y="{ly + 16 * k:.1f}" font-size="{SUB_FS}" fill="#263238">'
                       f'{_esc(line)}</text>')
        ly += 16 * len(lines) + 4
    out.append("</svg>")
    stats = {"style": style, "layers": lay.n_layers, "crossings": lay.crossings, "edges": len(lay.edges),
             "backward_edges": len(lay.reversed), "blocks": len(blocks), "width": round(total_w),
             "height": round(total_h)}
    stats["route"] = measure_routes(polylines, bends, [(x, yy, x + w, yy + h) for (x, yy), (w, h) in rects])
    if ortho:
        stats["ortho"] = {"trials": lay.align_trials, "tracks": sum(len(v) for v in lay.track_order.values()),
                          "bends_by_edge": {number[i]: bends[i] for i in sorted(bends, key=lambda k: number[k])}}
    stats["layer_of"] = {b: lay.layer[b] for b in blocks}
    return "\n".join(out) + "\n", stats
