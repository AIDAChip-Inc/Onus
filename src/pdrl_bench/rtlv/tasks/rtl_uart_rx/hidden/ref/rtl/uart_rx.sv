// uart_rx: UART receiver, 8N1, 16x oversampling (reference solution).
module uart_rx (
    input  logic       clk,
    input  logic       rst_n,
    input  logic       rx,
    output logic [7:0] data,
    output logic       data_valid,
    output logic       framing_err
);
    localparam S_IDLE  = 2'd0;
    localparam S_START = 2'd1;
    localparam S_DATA  = 2'd2;
    localparam S_STOP  = 2'd3;

    logic [1:0] state;
    logic [3:0] tcount;
    logic [2:0] bcount;
    logic [7:0] shreg;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state       <= S_IDLE;
            tcount      <= 4'd0;
            bcount      <= 3'd0;
            shreg       <= 8'd0;
            data        <= 8'd0;
            data_valid  <= 1'b0;
            framing_err <= 1'b0;
        end else begin
            data_valid  <= 1'b0;
            framing_err <= 1'b0;
            case (state)
                S_IDLE: begin
                    if (!rx) begin
                        state  <= S_START;
                        tcount <= 4'd0;
                    end
                end
                S_START: begin
                    if (tcount == 4'd7) begin
                        if (!rx) begin
                            state  <= S_DATA;
                            tcount <= 4'd0;
                            bcount <= 3'd0;
                        end else begin
                            state <= S_IDLE;  // false start (glitch)
                        end
                    end else begin
                        tcount <= tcount + 4'd1;
                    end
                end
                S_DATA: begin
                    if (tcount == 4'd15) begin
                        tcount <= 4'd0;
                        shreg  <= {rx, shreg[7:1]};
                        if (bcount == 3'd7) state <= S_STOP;
                        bcount <= bcount + 3'd1;
                    end else begin
                        tcount <= tcount + 4'd1;
                    end
                end
                S_STOP: begin
                    if (tcount == 4'd15) begin
                        state  <= S_IDLE;
                        tcount <= 4'd0;
                        if (rx) begin
                            data       <= shreg;
                            data_valid <= 1'b1;
                        end else begin
                            framing_err <= 1'b1;
                        end
                    end else begin
                        tcount <= tcount + 4'd1;
                    end
                end
                default: state <= S_IDLE;
            endcase
        end
    end
endmodule
