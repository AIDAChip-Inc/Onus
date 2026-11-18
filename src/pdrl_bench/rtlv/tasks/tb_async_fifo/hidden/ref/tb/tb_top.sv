// Reference testbench (grader side) for async_fifo: CDC-aware checks. Two unrelated clocks
// (wclk=10ns, rclk=16ns — posedges never coincide), exact flag-latency checks
// per spec, fill/drain integrity, interleaved bursts.
module tb_top;
    localparam WIDTH = 8;
    localparam DEPTH = 8;

    reg              wclk = 1'b0;
    reg              rclk = 1'b0;
    reg              wrst_n = 1'b0;
    reg              rrst_n = 1'b0;
    reg              w_en = 1'b0;
    reg  [WIDTH-1:0] wdata = {WIDTH{1'b0}};
    wire             full;
    reg              r_en = 1'b0;
    wire [WIDTH-1:0] rdata;
    wire             empty;

    integer errors = 0;
    integer i, k;

    async_fifo #(.WIDTH(WIDTH), .DEPTH(DEPTH), .AW(3)) dut (
        .wclk(wclk), .wrst_n(wrst_n), .w_en(w_en), .wdata(wdata), .full(full),
        .rclk(rclk), .rrst_n(rrst_n), .r_en(r_en), .rdata(rdata), .empty(empty)
    );

    always #5 wclk = ~wclk;
    always #8 rclk = ~rclk;

    // Pulse w_en for exactly one wclk cycle, then count rclk edges from the
    // commit until empty deasserts. Spec: exactly 3 edges (2 sync + 1 flag reg).
    task push_and_check_empty_latency(input [WIDTH-1:0] v);
        integer n;
        begin
            @(negedge wclk);
            w_en = 1'b1; wdata = v;
            @(posedge wclk); #1;              // write commits here
            w_en = 1'b0;
            n = 0;
            while (empty && n < 10) begin
                @(posedge rclk); #1;
                n = n + 1;
            end
            if (n != 3) begin
                $display("ERROR: empty deasserted after %0d rclk edges, expected 3 (t=%0t)",
                         n, $time);
                errors = errors + 1;
            end
        end
    endtask

    // Pulse r_en for exactly one rclk cycle, then count wclk edges from the
    // commit until full deasserts. Spec: exactly 3 edges.
    task pop_and_check_full_latency(input [WIDTH-1:0] exp);
        integer n;
        begin
            @(negedge rclk);
            r_en = 1'b1;
            @(posedge rclk); #1;              // read commits here
            r_en = 1'b0;
            n = 0;
            while (full && n < 10) begin
                @(posedge wclk); #1;
                n = n + 1;
            end
            if (n != 3) begin
                $display("ERROR: full deasserted after %0d wclk edges, expected 3 (t=%0t)",
                         n, $time);
                errors = errors + 1;
            end
            if (rdata !== exp) begin
                $display("ERROR: readback mismatch at t=%0t: expected %h got %h", $time, exp, rdata);
                errors = errors + 1;
            end
        end
    endtask

    task w_push(input [WIDTH-1:0] v);
        begin
            @(negedge wclk);
            w_en = 1'b1; wdata = v;
            @(negedge wclk);
            w_en = 1'b0;
        end
    endtask

    task r_pop_check(input [WIDTH-1:0] exp);
        begin
            @(negedge rclk);
            r_en = 1'b1;
            @(negedge rclk);
            r_en = 1'b0;
            if (rdata !== exp) begin
                $display("ERROR: readback mismatch at t=%0t: expected %h got %h", $time, exp, rdata);
                errors = errors + 1;
            end
        end
    endtask

    initial begin
        // Reset both domains.
        repeat (3) @(negedge wclk);
        wrst_n = 1'b1;
        repeat (3) @(negedge rclk);
        rrst_n = 1'b1;
        repeat (2) @(negedge wclk);
        repeat (2) @(negedge rclk);
        if (!empty || full) begin
            $display("ERROR: flags wrong after reset (empty=%b full=%b)", empty, full);
            errors = errors + 1;
        end

        // --- CDC latency: write -> empty deasserts exactly 3 rclk edges later ---
        push_and_check_empty_latency(8'h11);
        r_pop_check(8'h11);

        // --- Fill completely: full asserts only after the DEPTH-th write ---
        for (i = 0; i < DEPTH - 1; i = i + 1) w_push(8'h20 + i[7:0]);
        @(negedge wclk);
        if (full) begin
            $display("ERROR: full asserted early after %0d writes at t=%0t", DEPTH - 1, $time);
            errors = errors + 1;
        end
        w_push(8'h2F);                        // DEPTH-th write
        @(negedge wclk);
        if (!full) begin
            $display("ERROR: full not set after %0d writes at t=%0t", DEPTH, $time);
            errors = errors + 1;
        end
        w_push(8'hEE);                        // overflow attempt: must be dropped

        // --- CDC latency: read from full -> full deasserts exactly 3 wclk edges ---
        pop_and_check_full_latency(8'h20);

        // --- Drain: strict FIFO order (first entry already popped) ---
        for (i = 1; i < DEPTH - 1; i = i + 1) r_pop_check(8'h20 + i[7:0]);
        r_pop_check(8'h2F);
        repeat (3) @(posedge rclk); #1;
        if (!empty) begin
            $display("ERROR: empty not set after drain at t=%0t", $time);
            errors = errors + 1;
        end

        // --- Interleaved bursts ---
        for (k = 0; k < 4; k = k + 1) begin
            for (i = 0; i < 3; i = i + 1) w_push(8'h40 + k[7:0] * 8'h10 + i[7:0]);
            for (i = 0; i < 3; i = i + 1) r_pop_check(8'h40 + k[7:0] * 8'h10 + i[7:0]);
        end

        if (errors == 0) $display("TEST PASSED");
        else begin
            $display("TEST FAILED: %0d error(s)", errors);
            $fatal(1, "async_fifo TB failed");
        end
        $finish;
    end
endmodule
