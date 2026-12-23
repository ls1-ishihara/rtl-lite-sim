// io_buf の代替モデル（試行用）。
// 元の設計は Quartus の IP（出力バッファ）を想定しており、リポジトリに同梱されていない。
// 論理的には入力をそのまま出力へ渡すだけなので、8 ビットの素通しとして与える。
module io_buf (
    input  [7:0] datain,
    output [7:0] dataout
);
    assign dataout = datain;
endmodule
