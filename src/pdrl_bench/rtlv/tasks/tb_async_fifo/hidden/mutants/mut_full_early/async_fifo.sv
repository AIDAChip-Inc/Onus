// Grader-side variant of async_fifo with one seeded defect: full is computed one write early.
// async_fifo: dual-clock FIFO, 8 x 8, Gray-coded pointers with 2-flop
// synchronizers in both directions (Cummings style, registered flags).
// Capacity is DEPTH entries: full asserts after the DEPTH-th write commits.
// Flag latency: after a write commits on wclk, empty deasserts exactly 3 rclk
// rising edges after the first rclk edge that can sample the new write pointer
// (2 synchronizer stages + 1 flag register).
module async_fifo #(
    parameter WIDTH = 8,
    parameter DEPTH = 8,
    parameter AW    = 3
) (
    input  wire             wclk,
    input  wire             wrst_n,
    input  wire             w_en,
    input  wire [WIDTH-1:0] wdata,
    output wire             full,
    input  wire             rclk,
    input  wire             rrst_n,
    input  wire             r_en,
    output reg  [WIDTH-1:0] rdata,
    output wire             empty
);
    reg [WIDTH-1:0] mem [0:DEPTH-1];
    reg [AW:0] wbin = {AW+1{1'b0}};
    reg [AW:0] rbin = {AW+1{1'b0}};

    wire [AW:0] wgray = (wbin >> 1) ^ wbin;
    wire [AW:0] rgray = (rbin >> 1) ^ rbin;

    // 2-flop synchronizers
    reg [AW:0] rq1_w = {AW+1{1'b0}};
    reg [AW:0] rq2_w = {AW+1{1'b0}};
    reg [AW:0] wq1_r = {AW+1{1'b0}};
    reg [AW:0] wq2_r = {AW+1{1'b0}};

    always @(posedge wclk or negedge wrst_n) begin
        if (!wrst_n) {rq2_w, rq1_w} <= {2*(AW+1){1'b0}};
        else         {rq2_w, rq1_w} <= {rq1_w, rgray};
    end

    always @(posedge rclk or negedge rrst_n) begin
        if (!rrst_n) {wq2_r, wq1_r} <= {2*(AW+1){1'b0}};
        else         {wq2_r, wq1_r} <= {wq1_r, wgray};
    end

    wire do_wr = w_en && !full;
    wire do_rd = r_en && !empty;

    wire [AW:0] wbin_next  = wbin + {{AW{1'b0}}, do_wr};
    wire [AW:0] wgray_next = (wbin_next >> 1) ^ wbin_next;
    wire [AW:0] wbin_look  = wbin_next + 1'b1;
    wire [AW:0] wgray_look = (wbin_look >> 1) ^ wbin_look;
    wire [AW:0] rbin_next  = rbin + {{AW{1'b0}}, do_rd};
    wire [AW:0] rgray_next = (rbin_next >> 1) ^ rbin_next;

    reg full_r = 1'b0;
    always @(posedge wclk or negedge wrst_n) begin
        if (!wrst_n) full_r <= 1'b0;
        else         full_r <= (wgray_look == {~rq2_w[AW:AW-1], rq2_w[AW-2:0]});
    end
    assign full = full_r;

    reg empty_r = 1'b1;
    always @(posedge rclk or negedge rrst_n) begin
        if (!rrst_n) empty_r <= 1'b1;
        else         empty_r <= (rgray_next == wq2_r);
    end
    assign empty = empty_r;

    always @(posedge wclk or negedge wrst_n) begin
        if (!wrst_n) begin
            wbin <= {AW+1{1'b0}};
        end else if (do_wr) begin
            mem[wbin[AW-1:0]] <= wdata;
            wbin <= wbin + 1'b1;
        end
    end

    always @(posedge rclk or negedge rrst_n) begin
        if (!rrst_n) begin
            rbin  <= {AW+1{1'b0}};
            rdata <= {WIDTH{1'b0}};
        end else if (do_rd) begin
            rdata <= mem[rbin[AW-1:0]];
            rbin  <= rbin + 1'b1;
        end
    end
endmodule
