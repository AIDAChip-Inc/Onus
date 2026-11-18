// uart_tx: UART transmitter, 8N1 (reference solution).
module uart_tx #(
    parameter CLK_PER_BIT = 8
) (
    input  logic       clk,
    input  logic       rst_n,
    input  logic       tx_start,
    input  logic [7:0] tx_data,
    output logic       tx,
    output logic       busy
);
    localparam S_IDLE  = 2'd0;
    localparam S_START = 2'd1;
    localparam S_DATA  = 2'd2;
    localparam S_STOP  = 2'd3;

    logic [1:0]  state;
    logic [15:0] divcnt;
    logic [2:0]  bitidx;
    logic [7:0]  shreg;
    logic        tx_r, busy_r;

    assign tx   = tx_r;
    assign busy = busy_r;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state  <= S_IDLE;
            tx_r   <= 1'b1;
            busy_r <= 1'b0;
            divcnt <= 16'd0;
            bitidx <= 3'd0;
            shreg  <= 8'd0;
        end else begin
            case (state)
                S_IDLE: begin
                    tx_r   <= 1'b1;
                    busy_r <= 1'b0;
                    if (tx_start) begin
                        shreg  <= tx_data;
                        tx_r   <= 1'b0;
                        busy_r <= 1'b1;
                        divcnt <= 16'd0;
                        bitidx <= 3'd0;
                        state  <= S_START;
                    end
                end
                S_START: begin
                    if (divcnt == CLK_PER_BIT - 1) begin
                        divcnt <= 16'd0;
                        tx_r   <= shreg[0];
                        shreg  <= {1'b0, shreg[7:1]};
                        bitidx <= 3'd0;
                        state  <= S_DATA;
                    end else begin
                        divcnt <= divcnt + 16'd1;
                    end
                end
                S_DATA: begin
                    if (divcnt == CLK_PER_BIT - 1) begin
                        divcnt <= 16'd0;
                        if (bitidx == 3'd7) begin
                            tx_r  <= 1'b1;
                            state <= S_STOP;
                        end else begin
                            tx_r   <= shreg[0];
                            shreg  <= {1'b0, shreg[7:1]};
                            bitidx <= bitidx + 3'd1;
                        end
                    end else begin
                        divcnt <= divcnt + 16'd1;
                    end
                end
                S_STOP: begin
                    if (divcnt == CLK_PER_BIT - 1) begin
                        state  <= S_IDLE;
                        busy_r <= 1'b0;
                        divcnt <= 16'd0;
                    end else begin
                        divcnt <= divcnt + 16'd1;
                    end
                end
                default: state <= S_IDLE;
            endcase
        end
    end
endmodule
