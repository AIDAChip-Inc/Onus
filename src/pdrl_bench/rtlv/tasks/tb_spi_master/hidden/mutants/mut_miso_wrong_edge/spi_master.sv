// Grader-side variant of spi_master with one seeded defect: MISO is sampled on the falling edge of sclk.
// spi_master: SPI master, mode 0 (CPOL=0, CPHA=0), MSB first, 8-bit frames.
// sclk = clk / 4, idles low. MOSI is presented at cs_n assertion and advanced on
// the falling edge of sclk; MISO is sampled on the rising edge of sclk.
module spi_master (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       start,
    input  wire [7:0] tx_data,
    input  wire       miso,
    output reg        mosi,
    output reg        sclk,
    output reg        cs_n,
    output reg  [7:0] rx_data,
    output reg        done
);
    reg [7:0] tx_sh = 8'd0;
    reg [7:0] rx_sh = 8'd0;
    reg [3:0] nbits = 4'd0;
    reg [1:0] pr = 2'd0;
    reg       busy = 1'b0;

    always @(posedge clk) begin
        if (!rst_n) begin
            busy    <= 1'b0;
            sclk    <= 1'b0;
            cs_n    <= 1'b1;
            done    <= 1'b0;
            mosi    <= 1'b0;
            rx_data <= 8'd0;
            tx_sh   <= 8'd0;
            rx_sh   <= 8'd0;
            nbits   <= 4'd0;
            pr      <= 2'd0;
        end else begin
            done <= 1'b0;
            if (!busy) begin
                sclk <= 1'b0;
                pr   <= 2'd0;
                if (start) begin
                    busy  <= 1'b1;
                    cs_n  <= 1'b0;
                    mosi  <= tx_data[7];
                    tx_sh <= {tx_data[6:0], 1'b0};
                    nbits <= 4'd0;
                end
            end else if (pr == 2'd1) begin
                pr   <= 2'd0;
                sclk <= ~sclk;
                if (sclk == 1'b0) begin
                    // rising edge of sclk: advance MOSI
                    mosi  <= tx_sh[7];
                    tx_sh <= {tx_sh[6:0], 1'b0};
                end else begin
                    // falling edge of sclk: sample MISO
                    rx_sh <= {rx_sh[6:0], miso};
                    if (nbits == 4'd7) begin
                        busy    <= 1'b0;
                        cs_n    <= 1'b1;
                        done    <= 1'b1;
                        rx_data <= {rx_sh[6:0], miso};
                        nbits   <= 4'd0;
                    end else begin
                        nbits <= nbits + 1'b1;
                    end
                end
            end else begin
                pr <= pr + 1'b1;
            end
        end
    end
endmodule
