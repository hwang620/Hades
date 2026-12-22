// Shared-rail controller. Host memory presents the persistent cursor
// and the corresponding immutable descriptor before the settling interval.
// The routed implementation replaces only the paced controller core.
// A certified warm successor uses an 8 us hold with the same arm protocol.
module hades (
    input wire clk, rst_n, brownout, ctrl_ready, ready, task_done,
    input wire [3:0] cursor,
    input wire [23:0] descriptor,
    output wire [3:0] next_cursor, task_id, profile_id,
    output wire [5:0] vref_code,
    output wire [2:0] slot,
    output wire write, armed, grant,
    output reg powered
);
    wire [23:0] fram_row;
    wire valid, retire;

    // Bit 0 requests power through the next row's settling interval. The
    // MCU remains in reset without grant. A failed first sample drops
    // power immediately. Page reloads and masked slots always start cold.
    wire good = rst_n && !brownout;
    always @(posedge clk or negedge good) begin
        if (!good)
            powered <= 0;
        else if (write)
            powered <= descriptor[0] && cursor != 7 && cursor != 13;
        else if (!valid)
            powered <= 0;
        else if (armed)
            powered <= ctrl_ready && ready && !task_done;
    end

    page_cursor adapter (
        .cursor(cursor), .slot(slot), .descriptor(descriptor), .retire(retire),
        .valid(valid), .fram_row(fram_row), .write(write), .next_cursor(next_cursor)
    );

`ifdef ROUTED
    supply1 VDD;
    supply0 VSS;
    serial controller (.VDD(VDD), .VSS(VSS),
`else
    paced controller (
`endif
        .clk(clk), .rst_n(rst_n), .brownout(brownout), .ctrl_ready(ctrl_ready),
        .ready(ready), .task_done(task_done), .program_busy(1'b0),
        .fram_row(fram_row), .slot(slot), .retire(retire), .grant(grant),
        .armed(armed), .task_id(task_id), .profile_id(profile_id), .vref_code(vref_code)
    );
endmodule
