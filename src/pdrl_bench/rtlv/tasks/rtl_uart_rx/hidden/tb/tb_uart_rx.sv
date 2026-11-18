`timescale 1ns/1ps
// Grader testbench for uart_rx (8N1, 16x oversampling).
module tb_uart_rx;
    logic clk = 0, rst_n = 0, rx = 1;
    wire [7:0] data;
    wire data_valid, framing_err;

    uart_rx dut (
        .clk(clk), .rst_n(rst_n), .rx(rx),
        .data(data), .data_valid(data_valid), .framing_err(framing_err)
    );

    always #5 clk = ~clk;
    integer errors = 0;
    // the grader passes a fresh key per grade; a pass line without it does not count
    reg [8*64-1:0] rtlv_key = 0;
    initial if (!$value$plusargs("rtlv_key=%s", rtlv_key)) rtlv_key = 0;
    integer n_valid = 0, n_ferr = 0;
    logic [7:0] last_data = 0;

    always @(posedge clk) begin
        if (data_valid) begin
            n_valid = n_valid + 1;
            last_data = data;
        end
        if (framing_err) n_ferr = n_ferr + 1;
    end

    initial begin
        #500000;
        $display("FAIL: global watchdog timeout");
        $fatal(1);
    end

    task send_byte(input [7:0] b, input stop_ok);
        integer k;
        begin
            @(negedge clk); rx = 0;              // start bit
            repeat (15) @(negedge clk);
            for (k = 0; k < 8; k = k + 1) begin
                rx = b[k];                        // data bits LSB first
                repeat (16) @(negedge clk);
            end
            rx = stop_ok;                         // stop bit
            repeat (16) @(negedge clk);
            rx = 1;                               // idle
            repeat (8) @(negedge clk);
        end
    endtask

    task expect_byte(input [7:0] b);
        integer t;
        begin
            t = 0;
            while (n_valid == 0 && t < 400) begin @(negedge clk); t = t + 1; end
            if (n_valid == 0) begin
                $display("FAIL: no data_valid for byte %h", b);
                errors = errors + 1;
            end else begin
                if (last_data !== b) begin
                    $display("FAIL: got %h expect %h", last_data, b);
                    errors = errors + 1;
                end
                n_valid = n_valid - 1;
            end
        end
    endtask

    initial begin
        rst_n = 0; rx = 1;
        repeat (4) @(posedge clk);
        rst_n = 1;
        repeat (4) @(posedge clk);

        send_byte(8'h00, 1'b1); expect_byte(8'h00);
        send_byte(8'hFF, 1'b1); expect_byte(8'hFF);
        send_byte(8'hA5, 1'b1); expect_byte(8'hA5);
        send_byte(8'h3C, 1'b1); expect_byte(8'h3C);

        // false start: 3-clock glitch must not produce a byte
        @(negedge clk); rx = 0;
        repeat (3) @(negedge clk);
        rx = 1;
        repeat (60) @(negedge clk);
        if (n_valid != 0 || n_ferr != 0) begin
            $display("FAIL: false start produced output (valid=%0d ferr=%0d)", n_valid, n_ferr);
            errors = errors + 1;
        end

        // framing error: bad stop bit
        send_byte(8'h55, 1'b0);
        if (n_ferr != 1) begin $display("FAIL: framing_err not pulsed (n=%0d)", n_ferr); errors = errors + 1; end
        if (n_valid != 0) begin $display("FAIL: data_valid on bad stop"); errors = errors + 1; end
        if (last_data !== 8'h3C) begin $display("FAIL: data clobbered on framing error"); errors = errors + 1; end

        // recovery: good byte after framing error
        send_byte(8'hC3, 1'b1); expect_byte(8'hC3);

        if (errors == 0) $display("TEST PASSED %0s", rtlv_key);
        else $display("TEST FAILED: %0d errors", errors);
        $finish;
    end
endmodule
