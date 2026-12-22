// Zero-delay functional view of the GF180 low-transparent gate.
// The Liberty reader skips this cell's internal state table. Timing and
// energy still use the pinned GF180 Liberty arcs.
module gf180mcu_fd_sc_mcu7t5v0__icgtp_1(input CLK, E, TE, output Q);
    reg enable;
    always @* if (!CLK) enable <= E | TE;
    assign Q = CLK & enable;
endmodule
