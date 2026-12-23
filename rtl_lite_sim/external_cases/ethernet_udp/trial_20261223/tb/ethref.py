"""Ethernet / IPv4 / UDP フレームの参照モデル（RTL とは独立に、規格どおりの値を作る）。

FCS は zlib.crc32（IEEE 802.3 と同じ多項式・初期値・反転）で計算し、下位バイトから送る。
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

PREAMBLE = bytes([0x55] * 7 + [0xD5])


def ip_checksum(header: bytes) -> int:
    total = sum(struct.unpack(f"!{len(header) // 2}H", header))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def ip_checksum_single_fold(header: bytes) -> int:
    """udp_send.v と同じく、桁上がりの折り返しを 1 回だけ行う計算（比較用）。"""
    total = sum(struct.unpack(f"!{len(header) // 2}H", header)) & 0xFFFFFFFF
    total = ((total >> 16) + (total & 0xFFFF)) & 0xFFFF
    return ~total & 0xFFFF


def fcs(data: bytes) -> bytes:
    return struct.pack("<I", zlib.crc32(data) & 0xFFFFFFFF)


@dataclass
class UdpFrame:
    dst_mac: int
    src_mac: int
    src_ip: int
    dst_ip: int
    src_port: int
    dst_port: int
    payload: bytes
    ttl: int = 128
    ip_id: int = 0
    df: int = 0
    mf: int = 0
    frag_offset: int = 0
    ethertype: int = 0x0800
    protocol: int = 0x11
    fields: dict = field(default_factory=dict, init=False)

    def ip_header(self, checksum: int | None = None) -> bytes:
        total_len = 20 + 8 + len(self.payload)
        flags = (self.df << 14) | (self.mf << 13) | (self.frag_offset & 0x1FFF)
        header = struct.pack("!BBHHHBBHII", 0x45, 0, total_len, self.ip_id, flags, self.ttl,
                             self.protocol, 0, self.src_ip, self.dst_ip)
        value = ip_checksum(header) if checksum is None else checksum
        return header[:10] + struct.pack("!H", value) + header[12:]

    def udp_header(self) -> bytes:
        return struct.pack("!HHHH", self.src_port, self.dst_port, 8 + len(self.payload), 0)

    def mac_header(self) -> bytes:
        return self.dst_mac.to_bytes(6, "big") + self.src_mac.to_bytes(6, "big") + struct.pack("!H", self.ethertype)

    def body(self) -> bytes:
        """プリアンブルと FCS を除いた部分（FCS の計算範囲）。"""
        return self.mac_header() + self.ip_header() + self.udp_header() + self.payload

    def wire(self) -> bytes:
        body = self.body()
        return PREAMBLE + body + fcs(body)

    def layout(self) -> list[tuple[str, int, int]]:
        """wire() 上の各フィールドの (名前, 開始, 長さ)。差分の報告に使う。"""
        items = [("preamble+SFD", 8), ("dst_mac", 6), ("src_mac", 6), ("ethertype", 2),
                 ("ip.ver_ihl", 1), ("ip.tos", 1), ("ip.total_len", 2), ("ip.id", 2), ("ip.flags_frag", 2),
                 ("ip.ttl", 1), ("ip.protocol", 1), ("ip.checksum", 2), ("ip.src", 4), ("ip.dst", 4),
                 ("udp.src_port", 2), ("udp.dst_port", 2), ("udp.length", 2), ("udp.checksum", 2),
                 ("payload", len(self.payload)), ("fcs", 4)]
        result = []
        offset = 0
        for name, size in items:
            result.append((name, offset, size))
            offset += size
        return result


def field_diff(expected: UdpFrame, actual: bytes) -> list[dict]:
    """参照フレームと実際の送信バイト列をフィールド単位で比べる。"""
    wire = expected.wire()
    diffs = []
    for name, start, size in expected.layout():
        want = wire[start:start + size]
        got = actual[start:start + size]
        if want != got:
            diffs.append({"field": name, "offset": start, "expected": want.hex(" "), "actual": got.hex(" ")})
    if len(actual) != len(wire):
        diffs.append({"field": "length", "expected": len(wire), "actual": len(actual)})
    return diffs


def rtl_fcs_variants(body: bytes) -> dict[str, str]:
    """送信された本体から考えられる FCS の候補を作る（RTL の FCS がどれに当たるかを判定する）。"""
    full = fcs(body)
    without_last = fcs(body[:-1])

    def dup_bit(value: bytes) -> bytes:
        # udp_send.v は 4 バイト目を ~{crc[0], crc[1], crc[1], crc[3], ...} で作る（正しくは crc[2]）。
        # 連結の 3 番目はバイトのビット 5 に当たり、2 番目（ビット 6）と同じ値になる。
        last = value[3]
        return value[:3] + bytes([(last & ~0x20) | (((last >> 6) & 1) << 5)])

    return {
        "standard": full.hex(" "),
        "standard_dup_crc1": dup_bit(full).hex(" "),
        "without_last_byte": without_last.hex(" "),
        "without_last_byte_dup_crc1": dup_bit(without_last).hex(" "),
    }
