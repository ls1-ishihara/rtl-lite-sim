module counter (
    input clk,
    input rst,
    input enable,
    output [3:0] count
);
    always_ff @(posedge clk) begin
        if (rst)
            count <= 4'b0000;
        else if (enable)
            count <= count + 1;
    end
endmodule
