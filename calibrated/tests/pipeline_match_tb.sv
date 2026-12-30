`timescale 1ns/1ps
module pipe_tb;
    parameter integer B=4,P=4*B;
    reg clk=0,rst_n=0,enable=1,match_window,coupled,focus;
    reg [B-1:0] above_floor;
    reg [3:0] rail_capable;
    reg [P-1:0] feasible,under,preferred;
    reg [B*B-1:0] bank_less;
    wire [P-1:0] old_route,new_route;
    wire old_ch,new_ch;
    intake_fast #(.BANKS(B),.ORDERED(1)) refm(.route(old_route),.changing(old_ch),.*);
    intake_pipe #(.BANKS(B),.ORDERED(1)) dut(.route(new_route),.changing(new_ch),.*);
    integer seed=18190, n,i,j,a,b,stable=0,changes=0,aborts=0,checks=0;
    integer v[0:B-1];
    task tick;
    begin
        #62.5;clk=1;#62.5;clk=0;
        for(i=0;i<P;i=i+1) for(j=i+1;j<P;j=j+1)
            if(new_route[i] && new_route[j] && ((i/B==j/B)||(i%B==j%B))) $fatal(1,"collision");
    end endtask
    task input_vector;
    begin
        feasible=$random(seed);under=$random(seed)&~feasible;preferred=$random(seed);
        {above_floor,rail_capable,match_window,coupled,focus}=$random(seed);
        for(j=0;j<B;j=j+1) v[j]=$unsigned($random(seed))%3301;
        for(j=0;j<B*B;j=j+1) bank_less[j]=v[j%B]+200<v[j/B];
        #1;
    end endtask
    reg [P-1:0] goal,prior;
    initial begin
        input_vector;tick;rst_n=1;
        for(n=0;n<2048;n=n+1) begin
            input_vector;prior=new_route;goal=refm.target;
            for(a=1;a<=P+6;a=a+1) begin
                tick;
                if(a<=P+4 && new_route!==prior) $fatal(1,"early update");
                if(a==P+5 && new_route!==(prior & goal)) $fatal(1,"break");
                if(a==P+2 && old_route!==goal) $fatal(1,"reference latency");
                if(a==5 && dut.result!==goal) $fatal(1,"priority");
            end
            if(new_route!==goal || new_ch || old_route!==goal || old_ch) $fatal(1,"stable %d",n);
            changes=changes+(prior!=goal);stable=stable+1;
        end
        for(n=0;n<512;n=n+1) begin
            input_vector;repeat(1+(n%(P+5))) tick;
            prior=new_route;input_vector;
            if(n%8==0) begin rst_n=0;#1;if(new_route!==0) $fatal(1,"async clear");tick;rst_n=1;prior=0;end
            force refm.route=prior;#1;goal=refm.target;release refm.route;
            for(b=1;b<=P+6;b=b+1) begin
                tick;
                if(b<=P+4 && new_route!==prior) $fatal(1,"stale switch");
                if(b==P+5 && new_route!==(prior & goal)) $fatal(1,"stale break");
            end
            if(new_route!==goal || new_ch) $fatal(1,"restart");
            aborts=aborts+1;
        end
        $display("PASS banks=%d stable=%d changed=%d interrupted=%d",B,stable,changes,aborts);
        $finish;
    end
endmodule
