`timescale 1ns/1ps
module match_tb;
    reg clk=0, rst_n=0, enable=1, match_window=1;
    reg coupled=0, focus=0;
    reg [3:0] above_floor=0, rail_capable=0;
    reg [15:0] feasible=0, preferred=0, under=0, bank_less=0;
    wire [15:0] route;
    wire changing;
    intake_pipe #(.ORDERED(1)) dut(.*);
    always #5 clk=~clk;

    task automatic settled(input [15:0] expected);
        repeat(40) @(negedge clk);
        if (changing!==0 || route!==expected)
            $fatal(1,"route %h, expected %h",route,expected);
    endtask

    initial begin
        repeat(2) @(negedge clk);
        rst_n=1;
        bank_less[4]=1; // bank 0 below bank 1
        preferred=16'h33;
        feasible=16'h33;
        settled(16'h12);
        bank_less=16'h2;
        settled(16'h12); // both incumbents remain preferred
        preferred=16'h21;
        repeat(20) begin
            @(negedge clk);
            if (route!==16'h12) $fatal(1,"partial shift");
        end
        @(negedge clk);
        if (route!==0) $fatal(1,"missing break");
        settled(16'h21);
        preferred=0;
        feasible=0;
        under=16'h33;
        bank_less=16'h10;
        settled(16'h12);
        under=0;
        settled(0);
        feasible=16'h33;
        settled(16'h21); // above the peak, choose the lower bank
        feasible=16'h11;
        settled(16'h01); // two sources, one candidate
        coupled=1;
        rail_capable=2;
        settled(16'h10); // weak incumbent gives way to rail-capable source
        feasible=16'h33;
        above_floor=2;
        settled(16'h21);
        preferred=16'h10;
        settled(16'h21); // stay on the useful bank
        above_floor=3;
        settled(16'h12); // higher priority feasible pair
        feasible=0;
        settled(0);
        rail_capable=0;
        preferred=0;
        bank_less=0;
        under=15;
        settled(8);
        under=16'hff;
        rail_capable=2;
        settled(16'h18);
        under=0;
        feasible=0;
        settled(0);
        focus=1;
        above_floor=3;
        rail_capable=7;
        feasible=16'h0824; // RF and motion only see cold candidates
        settled(16'h0020);
        feasible=16'h0825; // RF can return to warm bank 0
        settled(16'h0021);
        feasible=16'h0804; // loss of the sustaining input
        settled(16'h0804);
        above_floor=1;
        feasible=16'h0814; // startup must still precharge
        settled(16'h0814);
        above_floor=12;
        feasible=16'h0148; // warm set changes to banks 2 and 3
        settled(16'h0048);
        $display("PASS: ordering, retention, atomic shifts and source conflicts");
        $finish;
    end
endmodule
