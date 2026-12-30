// Equal bank weights and one preferred flag per pair at the substrate interface.
// Five priority classes reproduce the general matcher with one-hot grants.
module intake_pipe #(parameter integer BANKS=4, parameter bit ORDERED=0, localparam integer PAIRS=4*BANKS) (
    input wire clk, rst_n, enable,
`ifdef AMS_MATCH
    input wire match_window, coupled, focus,
    input wire [BANKS-1:0] above_floor,
    input wire [3:0] rail_capable,
`endif
    input wire [PAIRS-1:0] feasible, under, preferred,
    input wire [BANKS*BANKS-1:0] bank_less,
    output reg [PAIRS-1:0] route,
    output wire changing
);
`ifndef AMS_MATCH
    wire match_window=1'b0, coupled=1'b0, focus=1'b0;
    wire [BANKS-1:0] above_floor='0;
    wire [3:0] rail_capable='0;
`endif
    // Source rows in coupled mode: buffered RF, thermal, motion, PV.
    // When a continuous source can sustain a working bank, avoid
    // spreading the pulsed inputs over extra cold storage. No bank is
    // removed from the load, and warm bank identities remain dynamic.
    wire two_warm=|(above_floor & (above_floor-1'b1));
    wire sustain=rail_capable[1] && |(feasible[BANKS+:BANKS] & above_floor);
    wire concentrate=focus && coupled && two_warm && sustain;
    wire [PAIRS-1:0] eligible=concentrate ?
        {{BANKS{1'b1}},above_floor,{BANKS{1'b1}},above_floor} : '1;
    wire [PAIRS-1:0] candidates=(feasible|under)&eligible;
    // One registered arbitration stage per edge. Compare the entire
    // decision snapshot each cycle, including tie inputs. The incumbent is held until break.
    localparam integer KEY=3*PAIRS+BANKS*BANKS+BANKS+7;
    wire [KEY-1:0] current={feasible,under,preferred,bank_less,above_floor,
                           rail_capable,match_window,coupled,focus};
    reg [KEY-1:0] captured;
    reg valid;
    wire restart=!valid || current!=captured;
    reg [2:0] rounds;
    reg [PAIRS-1:0] remaining, result;
    wire [PAIRS-1:0] free_pair [0:1];
    wire [PAIRS-1:0] take [0:0];
    assign free_pair[0]=remaining;
    genvar r,p;
    generate for(r=0;r<1;r=r+1) begin : stage
        wire [PAIRS-1:0] legal=free_pair[r]&feasible;
        wire [PAIRS-1:0] pref=legal&preferred;
        // Voltage classes only. Prefer a useful bank, then peak class,
        // then a same-class incumbent. Leave spare paths for weak ports.
        wire [PAIRS-1:0] reaches, warm;
        for (p=0;p<PAIRS;p=p+1) begin : headroom
            assign reaches[p]=rail_capable[p/BANKS];
            assign warm[p]=above_floor[p%BANKS];
        end
        wire [PAIRS-1:0] productive=legal & reaches;
        wire [PAIRS-1:0] active=productive & warm;
        wire [PAIRS-1:0] viable=|active ? active : |productive ? productive : legal;
        wire [PAIRS-1:0] favored=viable & preferred;
        wire [PAIRS-1:0] rank=coupled ?
            (|favored ? favored : viable) : (|pref ? pref : legal);
        // In the ordered array, retention is local to each source. A
        // lower-priority incumbent cannot hide a higher-priority request.
        // Cold branches still compete on voltage and the deadband below.
        wire [PAIRS-1:0] kept=rank&route;
        wire [PAIRS-1:0] choices;
        for (p=0;p<4;p=p+1) begin : retain_row
            localparam integer BASE=p*BANKS;
            wire hold=ORDERED ? |kept[BASE+:BANKS] : |kept;
            assign choices[BASE+:BANKS]=hold ? kept[BASE+:BANKS] :
                |rank ? rank[BASE+:BANKS] : free_pair[r][BASE+:BANKS];
        end
        // Below the source's peak tap, approach the peak from below.
        // Above it, approach from above. Only comparator bits enter this
        // network. The voltage deadband keeps ties stable during startup.
        wire [PAIRS-1:0] ordered;
        for (p=0;p<PAIRS;p=p+1) begin : compare
            localparam integer BASE=(p/BANKS)*BANKS, COL=(p%BANKS)*BANKS;
            wire lower=|(choices[BASE+:BANKS] & bank_less[COL+:BANKS]);
            wire [BANKS-1:0] higher;
            for (genvar k=0;k<BANKS;k=k+1) begin : transpose
                assign higher[k]=bank_less[k*BANKS+p%BANKS];
            end
            wire upper=|(choices[BASE+:BANKS] & higher);
            wire rise_to_peak=match_window && (preferred[p] || under[p]);
            assign ordered[p]=choices[p] && (!ORDERED || !(rise_to_peak ? upper : lower));
        end
        // Retain an incumbent inside the comparator deadband. Use stable
        // source order even when a different row has a retained path.
        wire [PAIRS-1:0] stable;
        for (p=0;p<PAIRS;p=p+1) begin : retain
            localparam integer BASE=(p/BANKS)*BANKS;
            wire incumbent=|(ordered[BASE+:BANKS] & route[BASE+:BANKS]);
            assign stable[p]=ordered[p] && (!ORDERED || !incumbent || route[p]);
        end
        // Equal-voltage ties only: the bank index follows increasing
        // series resistance. Reserve the low-R end for supply-capable
        // ports and keep the original source priority across rows.
        wire [PAIRS-1:0] tie_break;
        for (p=0;p<PAIRS;p=p+1) begin : path_order
            localparam integer END_ROW=(p/BANKS+1)*BANKS;
            wire later;
            if ((p%BANKS)==BANKS-1) assign later=1'b0;
            else assign later=|stable[END_ROW-1:p+1];
            assign tie_break[p]=stable[p] && (!coupled || reaches[p] || !later);
        end
        assign take[r]=tie_break & (~tie_break+1'b1);
        for(p=0;p<PAIRS;p=p+1) begin : mask
            localparam integer BASE=(p/BANKS)*BANKS, COL=p%BANKS;
            wire busy=|take[r][BASE+:BANKS];
            wire used=take[r][COL] | take[r][BANKS+COL] |
                      take[r][2*BANKS+COL] | take[r][3*BANKS+COL];
            assign free_pair[r+1][p]=free_pair[r][p] && !busy && !used;
        end
    end endgenerate
    wire [PAIRS-1:0] target=result | take[0];
    reg [PAIRS-1:0] shift;
    reg [$clog2(PAIRS+1)-1:0] left;
    reg dead;
    wire [PAIRS-1:0] rotated={shift[PAIRS-2:0],shift[PAIRS-1]};
    assign changing=!enable || restart || rounds!=0 || left!=0 || dead;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            valid<=0; rounds<=0; left<=0; dead<=0; route<=0;
        end else if (!enable || restart) begin
            valid<=enable; rounds<=4; left<=0; dead<=0;
            if (!enable) route<=0;
        end else if (rounds!=0) begin
            rounds<=rounds-1'b1;
            if (rounds==1 && target!=route) left<=PAIRS;
        end else if (left!=0) begin
            left<=left-1'b1;
            if (left==1) begin route<=route & rotated & candidates; dead<=1; end
        end else if (dead) begin
            route<=shift & candidates;
            dead<=0;
        end
    end
    // No uninitialized data is consumed before a valid snapshot.
    always @(posedge clk) begin
        if (restart) begin
            captured<=current;
            remaining<=candidates;
            result<=0;
        end else if (rounds!=0) begin
            result<=target;
            remaining<=free_pair[1];
            if (rounds==1) shift<=target;
        end else if (left!=0) shift<=rotated;
    end
endmodule
