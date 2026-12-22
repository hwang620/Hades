`timescale 1ns/1ps
// Compare both implementations on the actual top-level rank and weight pins.
module fast_equiv_tb #(parameter integer BANKS=4, VECTORS=4096);
    localparam integer PAIRS=4*BANKS;
    reg clk=0,rst_n=0,enable=0;
    reg [PAIRS-1:0] feasible=0,under=0,preferred=0;
    wire [2*PAIRS-1:0] electrical;
    wire [PAIRS-1:0] original,fast;
    wire busy,busy_fast;
    genvar p;
    generate for(p=0;p<PAIRS;p=p+1) begin: ranks
        assign electrical[2*p+:2]={preferred[p],1'b0};
    end endgenerate
    intake #(.BANKS(BANKS)) reference(.pending(1'b0),.weights({3*BANKS{1'b0}}),.route(original),
        .changing(busy),.prechg_fb(),.*);
    intake_fast #(.BANKS(BANKS)) optimized(.bank_less({BANKS*BANKS{1'b0}}),.route(fast),.changing(busy_fast),.*);
    always #5 clk=~clk;
    integer i,k,seed=851,cycles=0;
    initial begin
        repeat(2) @(negedge clk);
        // Exercise the last source and bank, including bit 31 at eight banks.
        rst_n=1; enable=1;
        feasible[PAIRS-1]=1;
        repeat(PAIRS+2) @(negedge clk);
        if(original!==feasible || fast!==feasible || busy || busy_fast)
            $fatal(1,"highest pair did not commit");
        feasible=0;
        for(i=0;i<VECTORS;i=i+1) begin
            rst_n=i%301!=0;
            enable=i%11!=0;
            feasible=i%7==0 ? 0 : $random(seed);
            under=$random(seed)&~feasible;
            preferred=$random(seed);
            // Disturb individual shift cycles as well as stable windows.
            k=i%4==0 ? 40 : 1+($unsigned($random(seed))%19);
            repeat(k) begin
                #1;
                if(reference.target!==optimized.target ||
                   {original,busy}!=={fast,busy_fast} || ^{fast,busy_fast}===1'bx)
                    $fatal(1,"mismatch at cycle %d",cycles);
                @(negedge clk);
                cycles=cycles+1;
            end
        end
        $display("PASS %0d banks, %0d intake vectors, %0d cycles",BANKS,VECTORS,cycles);
        $finish;
    end
endmodule
