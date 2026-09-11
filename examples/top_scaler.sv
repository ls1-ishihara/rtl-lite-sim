module scaler (
    input [7:0] x,
    output [7:0] y
);
    parameter SHIFT = 1;
    assign y = x << SHIFT;
endmodule

module top_scaler (
    input [7:0] x,
    output [7:0] y
);
    scaler #(.SHIFT(2)) u_scaler (
        .x(x),
        .y(y)
    );
endmodule
