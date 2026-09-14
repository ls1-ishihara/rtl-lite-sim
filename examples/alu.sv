module alu (
    input clk,
    input rst,
    input [1:0] op,
    input [7:0] a,
    input [7:0] b,
    output [7:0] result
);
    always_ff @(posedge clk) begin
        if (rst) begin
            result <= 8'b0;
        end else begin
            case (op)
                2'b00: result <= a + b;
                2'b01: result <= a - b;
                2'b10: result <= a & b;
                2'b11: result <= a | b;
            endcase
        end
    end
endmodule
