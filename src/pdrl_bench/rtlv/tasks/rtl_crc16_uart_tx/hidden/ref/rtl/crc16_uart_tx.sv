// crc16_uart_tx: CRC-16/CCITT-FALSE + UART TX streaming (reference solution).
module crc16_uart_tx #(
    parameter CLK_PER_BIT = 8
) (
    input  logic       clk,
    input  logic       rst_n,
    input  logic       in_valid,
    output logic       in_ready,
    input  logic [7:0] in_data,
    input  logic       flush,
    output logic       tx,
    output logic       busy
);
    localparam S_IDLE    = 3'd0;
    localparam S_WAIT    = 3'd1;  // data byte in flight
    localparam S_WAIT_HI = 3'd2;  // crc[15:8] in flight
    localparam S_WAIT_LO = 3'd3;  // crc[7:0] in flight

    logic [2:0]  state;
    logic [15:0] crc;
    logic        flush_q;
    logic        saw_busy;

    logic        utx_start;
    logic [7:0]  utx_data;
    wire         utx_busy;
    wire         utx_line;

    uart_tx #(.CLK_PER_BIT(CLK_PER_BIT)) u_tx (
        .clk(clk), .rst_n(rst_n), .tx_start(utx_start),
        .tx_data(utx_data), .tx(utx_line), .busy(utx_busy)
    );

    assign tx       = utx_line;
    assign in_ready = (state == S_IDLE);
    assign busy     = (state != S_IDLE) | utx_busy;

    function automatic logic [15:0] crc_upd(input logic [15:0] c, input logic [7:0] d);
        integer i;
        logic [15:0] v;
        begin
            v = c ^ {d, 8'h00};
            for (i = 0; i < 8; i = i + 1)
                v = v[15] ? ((v << 1) ^ 16'h1021) : (v << 1);
            crc_upd = v;
        end
    endfunction

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state     <= S_IDLE;
            crc       <= 16'hFFFF;
            flush_q   <= 1'b0;
            saw_busy  <= 1'b0;
            utx_start <= 1'b0;
            utx_data  <= 8'd0;
        end else begin
            utx_start <= 1'b0;
            if (flush) flush_q <= 1'b1;
            case (state)
                S_IDLE: begin
                    saw_busy <= 1'b0;
                    if (in_valid) begin
                        crc       <= crc_upd(crc, in_data);
                        utx_start <= 1'b1;
                        utx_data  <= in_data;
                        state     <= S_WAIT;
                    end else if (flush || flush_q) begin
                        flush_q   <= 1'b0;
                        utx_start <= 1'b1;
                        utx_data  <= crc[15:8];
                        state     <= S_WAIT_HI;
                    end
                end
                S_WAIT: begin
                    if (utx_busy) saw_busy <= 1'b1;
                    if (saw_busy && !utx_busy) begin
                        saw_busy <= 1'b0;
                        if (flush_q || flush) begin
                            flush_q   <= 1'b0;
                            utx_start <= 1'b1;
                            utx_data  <= crc[15:8];
                            state     <= S_WAIT_HI;
                        end else begin
                            state <= S_IDLE;
                        end
                    end
                end
                S_WAIT_HI: begin
                    if (utx_busy) saw_busy <= 1'b1;
                    if (saw_busy && !utx_busy) begin
                        saw_busy  <= 1'b0;
                        utx_start <= 1'b1;
                        utx_data  <= crc[7:0];
                        state     <= S_WAIT_LO;
                    end
                end
                S_WAIT_LO: begin
                    if (utx_busy) saw_busy <= 1'b1;
                    if (saw_busy && !utx_busy) begin
                        saw_busy <= 1'b0;
                        crc      <= 16'hFFFF;
                        state    <= S_IDLE;
                    end
                end
                default: state <= S_IDLE;
            endcase
        end
    end
endmodule
