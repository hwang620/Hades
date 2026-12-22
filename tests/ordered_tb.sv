`timescale 1ns/1ps
// Compare the ordered network with a sequential source-by-source model.
module ordered_tb #(parameter integer BANKS=4);
    localparam integer PAIRS=4*BANKS;
    reg clk=0, rst_n=0, enable=1;
    reg [PAIRS-1:0] feasible=0, under=0, preferred=0;
    reg [BANKS*BANKS-1:0] bank_less=0;
    wire [PAIRS-1:0] route;
    wire changing;
    intake_fast #(.BANKS(BANKS),.ORDERED(1)) dut(.*);
    always #5 clk=~clk;

    integer volts[0:BANKS-1];
    integer seed=401, i,j,k,r,src,col,level,best,idx,rank;
    reg [PAIRS-1:0] expected;
    reg [BANKS-1:0] used;
    reg [3:0] assigned;
    initial begin
        repeat(2) @(negedge clk);
        rst_n=1;
        for(k=0;k<256;k=k+1) begin
            feasible=k%5==0 ? 0 : $random(seed);
            under=$random(seed)&~feasible;
            preferred=$random(seed);
            for(i=0;i<BANKS;i=i+1) volts[i]=$unsigned($random(seed))%3301;
            for(i=0;i<BANKS;i=i+1)
                for(j=0;j<BANKS;j=j+1)
                    bank_less[i*BANKS+j]=volts[j]+200<volts[i];
            expected=0; assigned=0; used=0;
            // Rank by window, then by source. For a legal pair keep a
            // matching incumbent. Otherwise prefer the minimum deadband.
            for(level=2;level>=0;level=level-1)
                for(src=0;src<4;src=src+1) if(!assigned[src]) begin
                    best=4000; col=-1;
                    for(r=0;r<2;r=r+1)
                        for(i=0;i<BANKS;i=i+1) begin
                            idx=src*BANKS+i;
                            rank=feasible[idx] ? (preferred[idx] ? 2 : 1) : (under[idx] ? 0 : -1);
                            if(!used[i] && rank==level) begin
                                if(r==0 && volts[i]<best) best=volts[i];
                                if(r==1 && (volts[i]<=best+200 || (level>0 && route[idx])))
                                    if(col<0 || route[idx]) col=i;
                            end
                        end
                    if(col>=0) begin
                        assigned[src]=1;
                        used[col]=1;
                        expected[src*BANKS+col]=1;
                    end
                end
            #1;
            if(dut.target!==expected)
                $fatal(1,"ordered target %h expected %h on vector %0d",dut.target,expected,k);
            repeat(PAIRS+2) @(negedge clk);
            if(route!==expected || changing)
                $fatal(1,"unstable route on vector %0d",k);
        end
        $display("PASS %0d banks, 256 ordered allocation vectors", BANKS);
        $finish;
    end
endmodule
