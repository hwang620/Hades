// Pair index p = BANKS*source + bank. Electrical rank occupies bits 2*p +: 2.
// The under-voltage bitmap must exclude inactive sources at the interface.
module intake #(parameter integer BANKS=4, localparam integer PAIRS=4*BANKS) (
    input wire clk, rst_n, enable, pending,
    input wire [3*BANKS-1:0] weights,
    input wire [PAIRS-1:0] feasible, under,
    input wire [2*PAIRS-1:0] electrical,
    output reg [PAIRS-1:0] route,
    output wire changing, prechg_fb
);
    assign prechg_fb = enable && !(|feasible);
    wire [PAIRS-1:0] candidates = feasible | under;

    // Pad to a power of two with invalid leaves. Equal keys favor lower indices.
    localparam integer IW = $clog2(PAIRS), LEAVES = 1 << IW, MSB = IW+7;
    function automatic [MSB:0] better(input [MSB:0] a, b);
        better = a[MSB:IW] >= b[MSB:IW] ? a : b;
    endfunction

    wire [PAIRS-1:0] available [0:4];
    wire [PAIRS-1:0] pick [0:3];
    assign available[0] = candidates;
    genvar r, p;
    generate
        for (r=0; r<4; r=r+1) begin : round
            wire [MSB:0] tree [1:2*LEAVES-1];
            wire [MSB:0] best = tree[1];
            for (p=0; p<PAIRS; p=p+1) begin : pair
                localparam [IW-1:0] INDEX = p;
                wire [2:0] weight = pending ? weights[3*(p%BANKS)+:3] : 0;
                wire [2:0] tie = prechg_fb ? 0 : {electrical[2*p+:2],route[p]};
                // One extra key bit keeps all feasible pairs ahead of any
                // precharge candidates. Both classes share the same masks.
                assign tree[p+LEAVES] = {available[r][p] && feasible[p],
                    available[r][p],weight,feasible[p] ? tie : 3'b0,INDEX};
                assign pick[r][p] = best[MSB-1] && best[IW-1:0]==INDEX;
                assign available[r+1][p] = available[r][p] &&
                    best[IW-1:0]/BANKS!=p/BANKS && best[IW-1:0]%BANKS!=p%BANKS;
            end
            for (p=PAIRS; p<LEAVES; p=p+1) begin : pad
                assign tree[p+LEAVES] = '0;
            end
            for (p=1; p<LEAVES; p=p+1) begin : compare
                assign tree[p] = better(tree[2*p],tree[2*p+1]);
            end
        end
    endgenerate
    wire [PAIRS-1:0] target = pick[0] | pick[1] | pick[2] | pick[3];

    // Never expose a partially shifted control word. Keep common connections,
    // open superseded ones, and wait one full cycle before making new ones.
    reg [PAIRS-1:0] snapshot, shift;
    reg [$clog2(PAIRS+1)-1:0] left;
    reg dead;
    assign changing = !enable || left!=0 || dead || route!=target;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            snapshot <= 0;
            shift <= 0;
            left <= 0;
            dead <= 0;
            route <= 0;
        end else if (left!=0) begin
            snapshot <= {snapshot[PAIRS-2:0],1'b0};
            shift <= {shift[PAIRS-2:0],snapshot[PAIRS-1]};
            left <= left-1'b1;
            if (left==1) begin
                route <= route & {shift[PAIRS-2:0],snapshot[PAIRS-1]} & candidates;
                dead <= 1;
            end
        end else if (dead) begin
            // A source may have disappeared during the transfer.
            route <= shift & candidates;
            dead <= 0;
        end else if (enable && target!=route) begin
            snapshot <= target;
            left <= PAIRS[$clog2(PAIRS+1)-1:0];
        end
    end
endmodule
