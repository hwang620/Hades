// Equal bank weights and one preferred flag per pair at the substrate interface.
// Five priority classes reproduce the general matcher with one-hot grants.
module intake_fast #(parameter integer BANKS=4, parameter bit ORDERED=0, localparam integer PAIRS=4*BANKS) (
    input wire clk, rst_n, enable,
    input wire [PAIRS-1:0] feasible, under, preferred,
    input wire [BANKS*BANKS-1:0] bank_less,
    output reg [PAIRS-1:0] route,
    output wire changing
);
    wire [PAIRS-1:0] candidates=feasible|under;
    wire [PAIRS-1:0] free_pair [0:4];
    wire [PAIRS-1:0] take [0:3];
    assign free_pair[0]=candidates;
    genvar r,p;
    generate for(r=0;r<4;r=r+1) begin : stage
        wire [PAIRS-1:0] legal=free_pair[r]&feasible;
        wire [PAIRS-1:0] pref=legal&preferred;
        wire [PAIRS-1:0] rank=|pref ? pref : legal;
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
        // Parallel comparisons leave the stable minimum in each row.
        wire [PAIRS-1:0] ordered;
        for (p=0;p<PAIRS;p=p+1) begin : compare
            localparam integer BASE=(p/BANKS)*BANKS, COL=(p%BANKS)*BANKS;
            wire lower=|(choices[BASE+:BANKS] & bank_less[COL+:BANKS]);
            assign ordered[p]=choices[p] && (!ORDERED || !lower);
        end
        // During precharge, keep an existing path until another bank
        // in its row is lower by the comparator deadband. Use stable
        // source order even when a different row has a retained path.
        wire [PAIRS-1:0] stable;
        for (p=0;p<PAIRS;p=p+1) begin : retain
            localparam integer BASE=(p/BANKS)*BANKS;
            wire incumbent=|(ordered[BASE+:BANKS] & route[BASE+:BANKS]);
            assign stable[p]=ordered[p] && (!ORDERED || !incumbent || route[p]);
        end
        assign take[r]=stable & (~stable+1'b1);
        for(p=0;p<PAIRS;p=p+1) begin : mask
            localparam integer BASE=(p/BANKS)*BANKS, COL=p%BANKS;
            wire busy=|take[r][BASE+:BANKS];
            wire used=take[r][COL] | take[r][BANKS+COL] |
                      take[r][2*BANKS+COL] | take[r][3*BANKS+COL];
            assign free_pair[r+1][p]=free_pair[r][p] && !busy && !used;
        end
    end endgenerate
    wire [PAIRS-1:0] target=take[0]|take[1]|take[2]|take[3];
    // A circulating word needs a single register. At the final bit the
    // registered parallel word is complete. No partial state reaches route.
    reg [PAIRS-1:0] shift;
    reg [$clog2(PAIRS+1)-1:0] left;
    reg dead;
    wire [PAIRS-1:0] rotated={shift[PAIRS-2:0],shift[PAIRS-1]};
    assign changing=!enable || left!=0 || dead || route!=target;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            shift<=0; left<=0; dead<=0; route<=0;
        end else if(left!=0) begin
            shift<=rotated;
            left<=left-1'b1;
            if(left==1) begin route<=route & rotated & candidates; dead<=1; end
        end else if(dead) begin
            route<=shift & candidates;
            dead<=0;
        end else if(enable && target!=route) begin
            shift<=target;
            left<=PAIRS[$clog2(PAIRS+1)-1:0];
        end
    end
endmodule
