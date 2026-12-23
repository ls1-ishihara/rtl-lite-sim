module shift_register (
    input clk,
    input rst,
    input shift_enable,
    input serial_in,
    output [7:0] data
);
    always_ff @(posedge clk) begin
        if (rst)
            data <= 8'b0;
        else if (shift_enable)
            data <= {data[6:0], serial_in};
    end
endmodule
