// A recurring descriptor stays in slot zero. The host holds row and quota
// stable across power qualification and the entire session. Pulse clk on
// arm, wake, each completion and the four intervening MCU reset clocks.
module resident (
    input wire clk, rst_n, brownout, ctrl_ready, ready, task_done,
    input wire [23:0] row,
    input wire [3:0] quota,
    output wire [3:0] task_id, profile_id,
    output wire [5:0] vref_code,
    output wire powered, run, armed
);
    reg [3:0] remaining;
    reg [2:0] gap;
    wire good = rst_n && !brownout;
    wire valid = (quota != 0) && row[14] && !row[15];
    wire grant, retire;
    wire [2:0] slot;
    assign powered = good && grant;
    assign run = powered && gap == 0;
    // Count additional launches. A single task leaves the counter at zero.
    wire final_done = task_done && run && remaining == 0;

    always @(posedge clk or negedge good) begin
        if (!good) begin
            remaining <= 0;
            gap <= 0;
        // Single-job sessions already start with remaining == 0. Keep the
        // counter's clock gate closed instead of writing another zero.
        end else if (armed && ready && (|quota[3:1]) && row[14] && !row[15] &&
                     ctrl_ready && !task_done) begin
            remaining <= quota - 1'b1;
        end else if (gap != 0) begin
            gap <= gap - 1'b1;
        end else if (run && task_done && remaining != 0) begin
            remaining <= remaining - 1'b1;
            gap <= 4;
        end
    end

`ifdef ROUTED
    supply1 VDD;
    supply0 VSS;
    serial core (.VDD(VDD), .VSS(VSS),
`else
    paced core (
`endif
        .clk(clk), .rst_n(rst_n), .brownout(brownout),
        .ctrl_ready(ctrl_ready), .ready(ready && valid && !task_done),
        .task_done(final_done), .program_busy(1'b0), .fram_row(row),
        .slot(slot), .retire(retire), .grant(grant), .armed(armed),
        .task_id(task_id), .profile_id(profile_id), .vref_code(vref_code)
    );
endmodule
