`timescale 1ns/1ps
module resident_tb;
    reg clk=0, rst_n=1, brownout=0, ctrl_ready=1, ready=1, task_done=0;
    reg [23:0] row=24'h194128;
    reg [3:0] quota;
    wire [3:0] task_id, profile_id;
    wire [5:0] vref_code;
    wire powered, run, armed;
    resident dut(.*);
    task pulse;
        begin #62.5; clk=1; #62.5; clk=0; end
    endtask

    integer q, n, k, completions=0;
    initial begin
        for (q=0; q<=15; q=q+1) begin
            rst_n=0; quota=q; #125; rst_n=1;
            #32000; pulse;
            if (!armed || powered || run) $fatal(1,"invalid arm");
            ctrl_ready=0; pulse; ctrl_ready=1;
            ready=0; pulse; ready=1;
            if (powered || run) $fatal(1,"early wake");
            pulse;
            if (!q && powered) $fatal(1,"zero quota");
            for (n=0; n<q; n=n+1) begin
                if (!powered || !run || task_id!==1 || dut.slot!==0)
                    $fatal(1,"missing job at %0d/%0d",n,q);
                ready=0; task_done=1; pulse; task_done=0;
                completions=completions+1;
                if (n+1<q) begin
                    for (k=0; k<4; k=k+1) begin
                        if (!powered || run) $fatal(1,"bad reset gap");
                        pulse;
                    end
                end
            end
            if (powered || run || dut.retire || !armed) $fatal(1,"bad release");
            ready=1;
        end
        // Abort a group inside its reset gap. Requalification must start
        // with a new arm, even if the supply immediately becomes valid.
        pulse; task_done=1; pulse; task_done=0;
        brownout=1; #3;
        if (powered || run || armed) $fatal(1,"failed asynchronous kill");
        brownout=0; #32000; pulse;
        if (powered || !armed) $fatal(1,"recovery without arm");
        row[14]=0; pulse;
        if (powered) $fatal(1,"one-shot row accepted");
        if (completions!=120) $fatal(1,"lost completion");
        $display("PASS resident quotas=0..15 completions=120 gap=4 brownout=1");
        $finish;
    end
endmodule
