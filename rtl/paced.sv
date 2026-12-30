// Shared-timer version of the eight-row serial controller. This port is
// pulse-driven. After reset, brownout recovery, a slot change or a write,
// the host parks clk low for 32 us AFTER the row becomes stable.
// The next pulse arms the row. Only a subsequent pulse may issue a grant.
// Writes require one program_busy pulse while idle. The FRAM controller
// samples retire and the old slot together, then marks that row consumed.
module paced (
    input wire clk, rst_n, brownout, ctrl_ready, ready, task_done, program_busy,
    input wire [23:0] fram_row,
    output reg [2:0] slot,
    output wire retire, grant, armed,
    output wire [3:0] task_id, profile_id,
    output wire [5:0] vref_code
);
    assign task_id = fram_row[23:20];
    assign profile_id = fram_row[13:10];
    assign vref_code = fram_row[9:4];
    wire live = fram_row[3] && !fram_row[2];
    wire supply_ok = rst_n && !brownout;
    reg owned, settled;
    assign grant = supply_ok && owned;
    assign armed = supply_ok && settled && live && !owned && !program_busy;
    assign retire = grant && task_done && !fram_row[14];
    wire skip = armed && ctrl_ready && !ready && fram_row[15];
    wire advance = retire || (!owned && !program_busy && (!live || skip));

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) slot <= 0;
        else if (advance && !brownout) slot <= slot + 1'b1;
    end
    always @(posedge clk or negedge supply_ok) begin
        if (!supply_ok) begin
            settled <= 0;
            owned <= 0;
        end else begin
            settled <= !advance && !program_busy;
            owned <= !task_done && (owned || (armed && ctrl_ready && ready));
        end
    end
endmodule
