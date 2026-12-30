`include "rtl/trim.sv"
// Four sources and BANKS independent storage banks. Window comparators are external analog
// inputs. below / inside / preferred use bit BANKS*source+bank.
module substrate #(parameter integer SETTLE=511, STARTUP=4, FAST=0, PULSE=0,
                   BANKS=4, parameter bit PER_TASK=0) (
    input wire cal_req,
    output wire cal_busy,cal_valid,cal_error,
    output wire [8:0] dac,
    input wire clk, rst_n, brownout, backup_ok, enable, ready, task_done,
    input wire serial_valid, serial_start, serial_bit,
    input wire [3:0] present,
`ifdef AMS_MATCH
    input wire match_window, coupled, focus,
    input wire [BANKS-1:0] above_floor,
    input wire [3:0] rail_capable,
`endif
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
    wire start_trim=cal_req && !enable && !ldo_en;
`ifdef ROOT_PARK
    // Keep the asynchronous reset path and comparator wake logic live.
    // Only a settled wait or a running task can skip an edge. Descriptor
    // traffic, retirement and a new route always restart the controller.
    wire settling;
    wire core_clk;
    wire quiet = (armed && !ready) || (grant && !task_done);
    wire wake = !quiet || changing || serial_valid || accepted || malformed;
    wire local_clk;
    pulse_gate root_gate(clk, wake || cal_busy || start_trim, local_clk);
    pulse_gate settle_gate(local_clk, !cal_busy && (!settling || changing || serial_valid || accepted || malformed), core_clk);
`else
    wire settling; wire local_clk = clk, core_clk = clk;
`endif
    trim cal(.clk(local_clk),.rst_n(rst_n && alive),.start(start_trim),.rx(ready),.task_code(vref_code),
             .dac(dac),.busy(cal_busy),.valid(cal_valid),.error(cal_error));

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
            pulse_gate g(core_clk, changing, route_clk);
        end else assign route_clk=core_clk;
`ifdef PIPE_MATCH
        intake_pipe
`else
        intake_fast
`endif
        #(.BANKS(BANKS),.ORDERED(ORDERED)) routes(.clk(route_clk), .rst_n(rst_n && alive), .enable(alive),
            .feasible(feasible), .under(under), .preferred(preferred), .bank_less(bank_less),
`ifdef AMS_MATCH
            .match_window(match_window), .coupled(coupled), .focus(focus),
            .above_floor(above_floor), .rail_capable(rail_capable),
`endif
            .route(switches), .changing(changing));
    end else begin : reference
        intake #(.BANKS(BANKS)) routes(.clk(clk), .rst_n(rst_n && alive), .enable(alive),
            .pending(1'b0), .weights({3*BANKS{1'b0}}), .feasible(feasible), .under(under),
            .electrical(rank), .route(switches), .changing(changing), .prechg_fb());
    end endgenerate
    dispatch #(.SETTLE(SETTLE),.STARTUP(STARTUP),.FAST(FAST),.PULSE(PULSE),
               .PER_TASK(PER_TASK)) controller(
        .timer_clk(local_clk), .settling(settling), .clk(core_clk), .brownout(!alive), .enable(enable && alive && !cal_busy && !cal_error && !cal_req), .*);
endmodule
