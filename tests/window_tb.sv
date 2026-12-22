`timescale 1ns/1ps
// Independent directed checks for the source/bank arbitration in bank sweeps.
module window_tb;
    reg clk=0, rst_n=0, enable=1;
    reg [15:0] feasible=0, under=0, preferred=0, bank_less=0;
    wire [15:0] route;
    wire changing;
    intake_fast #(.ORDERED(1)) dut(.*);
    always #5 clk=~clk;
    reg [15:0] old_route=0;
    task settle(input [15:0] expected);
        integer t;
        begin
            for(t=0;t<20;t=t+1) begin
                @(negedge clk);
                if(t<16 && (route & expected & ~old_route))
                    $fatal(1,"partial shift reached fabric");
            end
            if(changing || route!==expected)
                $fatal(1,"expected %h, got %h",expected,route);
            old_route=route;
        end
    endtask
    initial begin
        repeat(2) @(negedge clk);
        rst_n=1;
        // A cold request for bank 0 must yield to an in-window source.
        under=16'h0003; feasible=16'h0010; preferred=under;
        settle(16'h0012);
        under=0; feasible=0; preferred=0; settle(0);
        // The lower-voltage bank wins even if its index is higher.
        feasible=16'h0033; bank_less[1]=1; settle(16'h0012);
        // A voltage-order reversal alone cannot break an in-window pair.
        bank_less=16'h0010; settle(16'h0012);
        preferred=16'h0001; settle(16'h0021);
        // A higher class can take the only compatible bank. The
        // displaced source must move to its next legal bank.
        bank_less=0; preferred=0; feasible=0; settle(0);
        feasible=16'h0010; settle(16'h0010);
        feasible=16'h0031; settle(16'h0021);
        // An electrically preferred pair still outranks source order.
        preferred=16'h0010; settle(16'h0010);
        // Neither source may occupy two banks during an update.
        feasible=16'h000c; preferred=0; bank_less=0;
        repeat(7) @(negedge clk);
        feasible=16'h0008;
        repeat(40) begin
            @(negedge clk);
            if(route[2]) $fatal(1,"stale candidate committed");
        end
        if(route!==16'h0008 || changing) $fatal(1,"failed to remap");
        $display("PASS feasible precedence, voltage order, retention and stale shift");
        $finish;
    end
endmodule
