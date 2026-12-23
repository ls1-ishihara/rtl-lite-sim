module small_counter (
    input clk,
    input rst,
    output [3:0] count
);
    always_ff @(posedge clk) begin
        if (rst)
            count <= 4'b0000;
        else
            count <= count + 1;
    end
endmodule

module top_dual_counter (
    input clk,
    input rst_a,
    input rst_b,
    output eq
);
    wire [3:0] count_a;
    wire [3:0] count_b;

    small_counter u_a (
        .clk(clk),
        .rst(rst_a),
        .count(count_a)
    );
    small_counter u_b (
        .clk(clk),
        .rst(rst_b),
        .count(count_b)
    );

    assign eq = (count_a == count_b);
endmodule
