`timescale 1ns/1ps
module activity;
    reg clk=0, rst_n=1, brownout=0, ctrl_ready=1, ready=0, task_done=0;
    reg [23:0] row=24'h195308;
    reg [3:0] quota;
    wire [3:0] task_id, profile_id;
    wire [5:0] vref_code;
    wire powered, run, armed;
    resident dut(.*);
    task pulse;
        begin #62.5; clk=1; #62.5; clk=0; end
    endtask

    integer i,j,k,n;
    initial begin
        if (!$value$plusargs("count=%d",n) || n<1 || n>15) $fatal(1,"quota");
        quota=n; rst_n=0; #250; rst_n=1; #32000; pulse;
        if (!armed) $fatal(1,"arm");
        $dumpfile("build/physical/activity.vcd");
        $dumpvars(0,dut);
        // Only count active pulses. Charge retention independently.
        for (i=0; i<32; i=i+1) begin
            ready=1; pulse; ready=0;
            for (j=0; j<n; j=j+1) begin
                if (!run || !powered) $fatal(1,"missing run");
                task_done=1; pulse; task_done=0;
                if (j+1<n) for(k=0; k<4; k=k+1) begin
                    if (run || !powered) $fatal(1,"bad gap");
                    pulse;
                end
            end
            if (!armed || powered) $fatal(1,"session did not complete");
        end
        $display("PASS mapped resident quota=%0d sessions=32",n);
        $finish;
    end
endmodule
