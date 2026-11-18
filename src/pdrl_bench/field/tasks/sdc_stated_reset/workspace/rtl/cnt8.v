// cnt8: 8-bit synchronous up-counter
module cnt8 (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       en,
    output reg  [7:0] q
);
    // reset synchroniser: asynchronous assertion, synchronous release
    reg rst_s1, rst_s2;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rst_s1 <= 1'b0;
            rst_s2 <= 1'b0;
        end else begin
            rst_s1 <= 1'b1;
            rst_s2 <= rst_s1;
        end
    end

    always @(posedge clk or negedge rst_s2) begin
        if (!rst_s2)
            q <= 8'd0;
        else if (en)
            q <= q + 8'd1;
    end
endmodule
