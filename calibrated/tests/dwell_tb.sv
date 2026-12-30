`timescale 1ns/1ps
module dwell_tb #(parameter integer N=768);
    reg clk=0,rst_n=1,start=0,rx=0;
    wire [8:0] dac;
    wire busy,valid,error;
    trim #(.PHASE_CYCLES(N)) dut(clk,rst_n,start,rx,6'd56,dac,busy,valid,error);
    always #62.5 clk=~clk;
    integer i,fh,w,b;
    string trace;
    initial begin
        if (N<3 || N>1024 || !$value$plusargs("trace=%s",trace)) $fatal;
        fh=$fopen(trace,"r");
        #1; rst_n=0;repeat(4) @(negedge clk);rst_n=1;
        start=1;@(negedge clk);start=0;
        for(i=0;i<36;i=i+1) begin
            if({busy,valid,error}===3'b001) begin
                $display("REJECT %0d",i);
                $finish;
            end
            if($fscanf(fh,"%d %d",w,b)!=2) $fatal;
            if(!busy || dac!==w[8:0]) $fatal(1,"phase %d expected %d got %d",i,w,dac);
            rx=b[0];repeat(N) @(negedge clk);
        end
        if({busy,valid,error}!==3'b010) $fatal(1,"no lock");
        $display("CENTER %0d",dac);
        $finish;
    end
endmodule
