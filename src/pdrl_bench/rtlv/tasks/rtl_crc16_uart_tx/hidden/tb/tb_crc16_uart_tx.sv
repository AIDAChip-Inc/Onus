`timescale 1ns/1ps
// Grader testbench for crc16_uart_tx.
// Streams "123456789", flushes, and expects the 9 bytes + CRC 0x29 0xB1 on the wire.
module tb_crc16_uart_tx;
    localparam CPB = 8;
    logic clk = 0, rst_n = 0, in_valid = 0, flush = 0;
    logic [7:0] in_data = 0;
    wire in_ready, tx, busy;

    crc16_uart_tx #(.CLK_PER_BIT(CPB)) dut (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_ready(in_ready),
        .in_data(in_data), .flush(flush), .tx(tx), .busy(busy)
    );

    always #5 clk = ~clk;
    integer errors = 0;
    // the grader passes a fresh key per grade; a pass line without it does not count
    reg [8*64-1:0] rtlv_key = 0;
    initial if (!$value$plusargs("rtlv_key=%s", rtlv_key)) rtlv_key = 0;

    // ---- UART line monitor: collect every byte off the wire ----
    integer nrx = 0;
    logic [7:0] rxbuf [0:15];
    initial begin : mon
        integer k;
        logic [7:0] b;
        forever begin
            @(negedge tx);
            repeat (CPB / 2) @(posedge clk);
            if (tx !== 1'b0) begin
                $display("FAIL: start bit glitch on wire");
                errors = errors + 1;
            end
            for (k = 0; k < 8; k = k + 1) begin
                repeat (CPB) @(posedge clk);
                b[k] = tx;
            end
            repeat (CPB) @(posedge clk);
            if (tx !== 1'b1) begin
                $display("FAIL: stop bit low for wire byte %0d (%h)", nrx, b);
                errors = errors + 1;
            end
            if (nrx < 16) begin
                rxbuf[nrx] = b;
                nrx = nrx + 1;
            end
        end
    end
    // -------------------------------------------------------------

    initial begin
        #3000000;
        $display("FAIL: global watchdog timeout (nrx=%0d)", nrx);
        $fatal(1);
    end

    initial begin : main
        integer i, t;
        logic [7:0] msg [0:8];
        msg[0]=8'h31; msg[1]=8'h32; msg[2]=8'h33; msg[3]=8'h34; msg[4]=8'h35;
        msg[5]=8'h36; msg[6]=8'h37; msg[7]=8'h38; msg[8]=8'h39;

        rst_n = 0; in_valid = 0; flush = 0;
        repeat (4) @(posedge clk);
        rst_n = 1;
        repeat (2) @(posedge clk);
        #1;
        if (in_ready !== 1'b1 || tx !== 1'b1) begin
            $display("FAIL: not idle out of reset (in_ready=%b tx=%b)", in_ready, tx);
            errors = errors + 1;
        end

        // stream 9 bytes, honoring in_ready
        for (i = 0; i < 9; i = i + 1) begin
            t = 0;
            while (in_ready !== 1'b1 && t < 2000) begin @(negedge clk); t = t + 1; end
            if (in_ready !== 1'b1) begin
                $display("FAIL: in_ready never returned for byte %0d", i);
                errors = errors + 1;
            end
            @(negedge clk); in_valid = 1; in_data = msg[i];
            @(posedge clk); #1;
            @(negedge clk); in_valid = 0;
        end

        // flush mid-idle
        @(negedge clk); flush = 1;
        @(negedge clk); flush = 0;

        // expect 11 bytes on the wire
        t = 0;
        while (nrx < 11 && t < 4000) begin @(negedge clk); t = t + 1; end
        if (nrx != 11) begin
            $display("FAIL: %0d bytes on wire, expect 11", nrx);
            errors = errors + 1;
        end else begin
            for (i = 0; i < 9; i = i + 1) begin
                if (rxbuf[i] !== msg[i]) begin
                    $display("FAIL: wire byte %0d %h expect %h", i, rxbuf[i], msg[i]);
                    errors = errors + 1;
                end
            end
            if (rxbuf[9] !== 8'h29 || rxbuf[10] !== 8'hB1) begin
                $display("FAIL: crc bytes %h %h expect 29 B1", rxbuf[9], rxbuf[10]);
                errors = errors + 1;
            end
        end

        // line idle at the end
        repeat (10) @(posedge clk);
        #1;
        if (tx !== 1'b1 || busy !== 1'b0) begin
            $display("FAIL: not idle at end (tx=%b busy=%b)", tx, busy);
            errors = errors + 1;
        end

        if (errors == 0) $display("TEST PASSED %0s", rtlv_key);
        else $display("TEST FAILED: %0d errors", errors);
        $finish;
    end
endmodule
