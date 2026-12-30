// Four sources and BANKS independent storage banks. Window comparators are external analog
// inputs. below / inside / preferred use bit BANKS*source+bank.
module substrate #(parameter integer SETTLE=256, STARTUP=4, FAST=0, PULSE=0,
                   BANKS=4, parameter bit PER_TASK=0) (
    input wire clk, rst_n, brownout, backup_ok, enable, ready, task_done,
    input wire serial_valid, serial_start, serial_bit,
    input wire [3:0] present,
`ifdef BANK_WINDOW
    // Bank comparator outputs, not sampled voltages. The legacy PULSE
    // variant has no pairwise comparator pins and keeps its fixed tie order.
    input wire [BANKS*BANKS-1:0] bank_less,
`endif
    input wire [4*BANKS-1:0] below, inside_window, preferred,
    output wire [4*BANKS-1:0] route,
    output wire [3:0] bootstrap,
    output wire changing, accepted, malformed, ldo_en, clk_en, reset_n, grant, armed,
    output wire [7:0] pending,
    output wire [3:0] task_id,
    output wire [5:0] vref_code
);
    wire alive = backup_ok && !brownout;
    wire [4*BANKS-1:0] feasible, under, switches;
    wire [8*BANKS-1:0] rank;
    // Passive startup path: select one available source until backup is ready.
    assign bootstrap = backup_ok ? 4'b0 : (present & (~present + 4'd1));
    genvar p;
    generate for (p=0;p<4*BANKS;p=p+1) begin : windows
        assign feasible[p] = present[p/BANKS] && inside_window[p];
        assign under[p] = present[p/BANKS] && below[p] && !inside_window[p];
        assign rank[2*p+:2] = {preferred[p],1'b0};
    end endgenerate
`ifdef BANK_WINDOW
    localparam ORDERED = 1;
`else
    localparam ORDERED = 0;
    wire [BANKS*BANKS-1:0] bank_less = '0;
`endif
    assign route = alive ? switches & (feasible | under) : '0;
    generate if (FAST) begin : optimized
        wire route_clk;
        if (PULSE) begin : local_gate
            pulse_gate g(clk, changing, route_clk);
        end else assign route_clk=clk;
        intake_fast #(.BANKS(BANKS),.ORDERED(ORDERED)) routes(.clk(route_clk), .rst_n(rst_n && alive), .enable(alive),
            .feasible(feasible), .under(under), .preferred(preferred), .bank_less(bank_less),
            .route(switches), .changing(changing));
    end else begin : reference
        intake #(.BANKS(BANKS)) routes(.clk(clk), .rst_n(rst_n && alive), .enable(alive),
            .pending(1'b0), .weights({3*BANKS{1'b0}}), .feasible(feasible), .under(under),
            .electrical(rank), .route(switches), .changing(changing), .prechg_fb());
    end endgenerate
    dispatch #(.SETTLE(SETTLE),.STARTUP(STARTUP),.FAST(FAST),.PULSE(PULSE),
               .PER_TASK(PER_TASK)) controller(
        .brownout(!alive), .enable(enable && alive), .*);
endmodule
