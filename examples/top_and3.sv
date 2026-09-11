module and_gate (
    input a,
    input b,
    output y
);
    assign y = a & b;
endmodule

module top_and3 (
    input a,
    input b,
    input c,
    output y
);
    wire ab;
    and_gate u_ab (
        .a(a),
        .b(b),
        .y(ab)
    );
    and_gate u_result (
        .a(ab),
        .b(c),
        .y(y)
    );
endmodule
