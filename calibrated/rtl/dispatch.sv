// Always-on task table. MSB first, start accompanies bit 31.
// {slot[2:0], valid, id[3:0], priority[3:0], urgency[7:0], repeat, tap[5:0], reserved[4:0]}
module dispatch #(parameter integer SETTLE=511, STARTUP=4, FAST=0, PULSE=0,
                  parameter bit PER_TASK=0) (
    input wire timer_clk,
    output wire settling,
    input wire clk, rst_n, brownout, enable, changing, ready, task_done,
    input wire serial_valid, serial_start, serial_bit,
    output reg accepted, malformed,
    output reg [7:0] pending,
    output reg [3:0] task_id,
    output reg [5:0] vref_code,
    output wire ldo_en, clk_en, reset_n, grant, armed
);
    wire ctrl_clk;
    reg [30:0] shift;
    reg [4:0] received;
    wire [31:0] frame = {shift,serial_bit};
    wire [2:0] dest = frame[31:29];
    wire end_frame = serial_valid && !serial_start && received==31 && !brownout;
    // One burst descriptor per page in the optimized variant. Encode the
    // number of additional invocations, only for recurring slot zero.
    wire burst = !PER_TASK && FAST && dest==0 && frame[28] && frame[11] && frame[4:1]!=15;
    wire legal = !frame[0] && (frame[4:1]==0 || burst) && (!frame[28] || frame[27:24]!=0);
    wire commit = end_frame && legal;

    always @(posedge ctrl_clk or negedge rst_n) begin
        if (!rst_n) begin
            shift <= 0;
            received <= 0;
            accepted <= 0;
            malformed <= 0;
        end else begin
            accepted <= commit;
            malformed <= end_frame && !legal;
            if (brownout) received <= 0;
            else if (serial_valid) begin
                shift <= frame[30:0];
                if (serial_start) received <= 1;
                else if (received!=0) received <= received + 1'b1;
            end
        end
    end

    reg [22:0] rows [0:7]; // frame[27:5]
    reg [2:0] head, selected;
    wire [2:0] winner;
    wire found;
    generate if (FAST) begin : fixed_order
        // Stable max over fixed indices. At equal rank prefer indices
        // >= head, then the left subtree (lower index).
        wire [16:0] key [1:15];
        genvar j;
        for (j=0;j<8;j=j+1) begin : leaf
            localparam [2:0] ID=j;
            assign key[8+j]={pending[j],rows[j][18:7],ID>=head,ID};
        end
        for (j=1;j<8;j=j+1) begin : level
            // Mask invalid children before using a rank from unreset storage.
            wire left = !key[2*j+1][16] ||
                        (key[2*j][16] && key[2*j][15:3]>=key[2*j+1][15:3]);
            assign key[j]=left ? key[2*j] : key[2*j+1];
        end
        assign found=|pending;
        assign winner=key[1][2:0];
    end else begin : original_order
        reg [2:0] idx, pick;
        reg valid;
        reg [11:0] best;
        integer i;
        always @* begin
            valid = 0;
            best = 0;
            pick = head;
            for (i=0;i<8;i=i+1) begin
                idx = head + i[2:0];
                if (pending[idx] && (!valid || rows[idx][18:7]>best)) begin
                    valid = 1;
                    pick = idx;
                    best = rows[idx][18:7];
                end
            end
        end
        assign found=valid;
        assign winner=pick;
    end endgenerate

    localparam IDLE=0, WAIT_REF=1, POWER=2, RUN=3;
    localparam WIDTH=$clog2((SETTLE>STARTUP ? SETTLE : STARTUP)+1);
    reg [1:0] state;
    reg [WIDTH-1:0] delay_left;
    reg recurring, replaced;
    reg [3:0] quota, remaining;
    reg [2:0] gap;
    reg dirty;
    wire ramp;
    wire running = state==RUN && (PULSE ? !ramp : gap==0);
    wire done_window = running && task_done;
    wire next_job = !PER_TASK && FAST && remaining!=0 && !replaced && !commit && !dirty;
    wire repeat_alone = FAST && recurring && !dirty && !commit &&
                        !changing && enable && pending==(8'b1<<selected);
    wire healthy = rst_n && !brownout;
    assign armed = healthy && state==WAIT_REF && !changing && !commit &&
                   delay_left==0 && enable;
    // Only used with PULSE=PER_TASK=1. Repeated changes restart the timer.
    assign settling = healthy && state==WAIT_REF && enable && |delay_left;
    wire restart_timer = (state==IDLE && found && enable && !commit) ||
                        (state==WAIT_REF && changing && enable && !commit);
    wire timer_tick;
    pulse_gate timer_gate(timer_clk, restart_timer || settling, timer_tick);
    always @(posedge timer_tick or negedge healthy)
        if (!healthy) delay_left <= 0;
        else if (restart_timer) delay_left <= SETTLE;
        else if (settling) delay_left <= delay_left-1'b1;

    assign ldo_en = healthy && (state==POWER || state==RUN);
    assign grant = healthy && running;
    assign clk_en = grant;
    assign reset_n = grant;

    generate if (PULSE && PER_TASK) begin : sequenced
        // Only the power-up timer runs during the header ramp.
        reg [$clog2(STARTUP+1)-1:0] ticks;
        always @(posedge clk or negedge healthy) begin
            if (!healthy) ticks <= 0;
            else if (armed && ready) ticks <= STARTUP[$clog2(STARTUP+1)-1:0];
            else if (ramp) ticks <= ticks-1'b1;
        end
        assign ramp = |ticks;
        wire update = serial_valid || accepted || malformed || brownout;
        pulse_gate g(clk, !ramp || update, ctrl_clk);
    end else if (PULSE) begin : isolate
        // The routed implementation shares this register between ramp and reset.
        localparam N = STARTUP>4 ? STARTUP : 4;
        reg [N-1:0] ticks;
        always @(posedge clk or negedge healthy) begin
            if (!healthy) ticks <= 0;
            else if (armed && ready) ticks <= {N{1'b1}} >> (N-STARTUP);
            else if (done_window && next_job && enable) ticks <= 4'hf;
            else ticks <= ticks >> 1;
        end
        assign ramp = ticks[0];
        wire update = serial_valid || accepted || malformed || brownout;
        pulse_gate g(clk, !ramp || update, ctrl_clk);
    end else begin : ungated
        assign ctrl_clk = clk;
        assign ramp = delay_left!=0;
    end endgenerate

    // The table stays powered across MCU brownouts. An update during a run
    // belongs to the next invocation, including a commit on the done edge.
    always @(posedge ctrl_clk or negedge rst_n) begin
        if (!rst_n) begin pending <= 0; quota <= 0; end
        else begin
            if (grant && task_done && !recurring && !replaced)
                pending[selected] <= 0;
            if (commit) begin
                pending[dest] <= frame[28];
                if (dest==0) quota <= frame[4:1];
                rows[dest] <= frame[27:5];
            end
        end
    end

    always @(posedge ctrl_clk or negedge healthy) begin
        if (!healthy) begin
            gap <= 0; remaining <= 0; dirty <= 0;
            state <= IDLE;
            head <= 0;
            selected <= 0;
            task_id <= 0;
            vref_code <= 0;

            recurring <= 0;
            replaced <= 0;
        end else begin
            if (commit) dirty <= 1;
            if (commit && dest==selected) replaced <= 1;
            case (state)
                IDLE: if (enable && found && !commit) begin
                    selected <= winner;
                    dirty <= 0;
                    remaining <= FAST && winner==0 && pending==1 ? quota : 0;
                    task_id <= rows[winner][22:19];
                    vref_code <= rows[winner][5:0];
                    recurring <= rows[winner][6];
                    replaced <= 0;

                    state <= WAIT_REF;
                end
                WAIT_REF: begin
                    if (!enable || commit) state <= IDLE;
                    else if (!changing && !delay_left && ready) begin
                        state <= POWER;

                    end
                end
                POWER: if (!ramp) state <= RUN;

                RUN: if (gap!=0) begin
                    gap <= gap-1'b1;
                end else if (done_window) begin
                    head <= selected+1'b1;
                    if (next_job && enable) begin
                        remaining <= remaining-1'b1;
                        gap <= PULSE ? 0 : 4;
                    end else if (repeat_alone) begin
                        // Recheck energy with the same, already stable TAP.
                        // A route change or descriptor write forces resettling.
                        state <= WAIT_REF;

                        remaining <= selected==0 ? quota : 0;
                    end else state <= IDLE;
                end
            endcase
        end
    end
endmodule

// Low-transparent integrated gate. Asynchronous reset is never gated.
module pulse_gate(input wire clk, wake, output wire q);
`ifdef SYNTHESIS
    gf180mcu_fd_sc_mcu7t5v0__icgtp_1 gate(.CLK(clk), .TE(1'b0), .E(wake), .Q(q));
`else
    reg pass;
    always @* if (!clk) pass <= wake;
    assign q = pass && clk;
`endif
endmodule
