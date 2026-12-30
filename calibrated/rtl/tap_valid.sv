// External TAP driver interface for the 8 MHz four-bank macro.
// Feed a synchronized receiver signal and deassert reset synchronously.
// Reference hardware must also meet the measured settling requirement.
module tap_valid #(parameter integer QUIET=384)(
    input wire clk, rst_n, brownout, backup_ok,
    input wire [5:0] vref_code,
    input wire rx,
    output wire ready
);
    localparam W=$clog2(QUIET+1);
    reg [W-1:0] left;
    reg [5:0] previous;
    wire healthy=rst_n && backup_ok && !brownout;
    wire changed=(previous!=vref_code);
    always @(posedge clk or negedge healthy)
        if(!healthy) begin previous<=0;left<=QUIET;end
        else begin
            previous<=vref_code;
            if(changed) left<=QUIET-1;
            else if(left!=0) left<=left-1'b1;
        end
    assign ready=healthy && !changed && (left==0) && rx;
endmodule
