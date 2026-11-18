// Reference testbench (grader side) for spi_master mode 0: slave model + MOSI monitor + rx checks.
module tb_top;
    reg        clk = 1'b0;
    reg        rst_n = 1'b0;
    reg        start = 1'b0;
    reg  [7:0] tx_data = 8'd0;
    reg        miso = 1'b0;
    wire       mosi, sclk, cs_n, done;
    wire [7:0] rx_data;

    integer errors = 0;
    integer n;

    spi_master dut (
        .clk(clk), .rst_n(rst_n), .start(start), .tx_data(tx_data),
        .miso(miso), .mosi(mosi), .sclk(sclk), .cs_n(cs_n),
        .rx_data(rx_data), .done(done)
    );

    always #5 clk = ~clk;

    // --- Slave model: presents bit 7 at cs_n assertion, advances MISO one clk
    //     after each falling edge of sclk (mode-0 slave: change on falling,
    //     master samples on rising) ---
    reg [7:0] slave_sh = 8'd0;
    reg [7:0] slave_byte = 8'd0;

    always @(negedge cs_n) begin
        slave_sh = slave_byte;
        miso = slave_byte[7];
    end

    always @(negedge sclk) begin
        if (!cs_n) begin
            #10 miso = slave_sh[6];
            slave_sh = {slave_sh[6:0], 1'b0};
        end
    end

    // --- MOSI monitor: sample on rising sclk edges of the frame (the 8th edge
    //     coincides with cs_n rising, so track frame activity explicitly) ---
    reg [7:0] mosi_cap = 8'd0;
    integer mosi_bits = 0;
    reg mon_active = 1'b0;
    always @(negedge cs_n) mon_active <= 1'b1;
    always @(posedge sclk) begin
        if (mon_active) begin
            mosi_cap = {mosi_cap[6:0], mosi};
            mosi_bits = mosi_bits + 1;
            if (mosi_bits == 8) mon_active <= 1'b0;
        end
    end

    task xfer(input [7:0] tx, input [7:0] rx_exp);
        integer t;
        begin
            slave_byte = rx_exp;
            mosi_cap = 8'd0;
            mosi_bits = 0;
            mon_active = 1'b0;
            @(negedge clk);
            tx_data = tx;
            start = 1'b1;
            @(negedge clk);
            start = 1'b0;
            t = 0;
            while (!done && t < 400) begin
                @(negedge clk);
                t = t + 1;
            end
            if (!done) begin
                $display("ERROR: done never asserted for tx=%h", tx);
                errors = errors + 1;
            end
            @(negedge clk);
            if (rx_data !== rx_exp) begin
                $display("ERROR: rx_data mismatch for tx=%h at t=%0t: expected %h got %h",
                         tx, $time, rx_exp, rx_data);
                errors = errors + 1;
            end
            if (mosi_bits != 8 || mosi_cap !== tx) begin
                $display("ERROR: MOSI capture mismatch for tx=%h at t=%0t: got %h over %0d bits",
                         tx, $time, mosi_cap, mosi_bits);
                errors = errors + 1;
            end
            if (sclk !== 1'b0 || cs_n !== 1'b1) begin
                $display("ERROR: idle state wrong after xfer (sclk=%b cs_n=%b)", sclk, cs_n);
                errors = errors + 1;
            end
            repeat (4) @(negedge clk);
        end
    endtask

    initial begin
        repeat (3) @(negedge clk);
        rst_n = 1'b1;
        repeat (3) @(negedge clk);
        if (sclk !== 1'b0 || cs_n !== 1'b1) begin
            $display("ERROR: not idle after reset (sclk=%b cs_n=%b)", sclk, cs_n);
            errors = errors + 1;
        end

        xfer(8'hA5, 8'h3C);
        xfer(8'h00, 8'hFF);
        xfer(8'hFF, 8'h00);
        xfer(8'h96, 8'h69);

        if (errors == 0) $display("TEST PASSED");
        else begin
            $display("TEST FAILED: %0d error(s)", errors);
            $fatal(1, "spi_master TB failed");
        end
        $finish;
    end
endmodule
