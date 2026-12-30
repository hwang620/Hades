`timescale 1ns/1ps
// Drive the real ROM through the recurring controller. The MCU gets
// the 8 MHz clock. The controller only receives requested pulses.
module resident_tb;
    reg clk=0, rst_n=1, ready=0, enable=0;
    reg [23:0] row;
    reg [3:0] quota;
    wire [3:0] task_id, profile_id;
    wire [5:0] vref_code;
    wire powered, active, armed, writing;
    wire [13:0] addr;
    wire [15:0] read_data = addr==14'hc8 ? {12'b0,task_id} : 0;
    wire task_done = writing && addr==14'hc9;
    wire [15:0] result, power_uw;
    always #62.5 clk = ~clk;
    always @(negedge clk) enable <= ready && (!active || task_done);
    resident ctrl(.clk(clk && enable), .run(active), .brownout(1'b0), .ctrl_ready(1'b1), .*);
    mcu cpu(.irq(14'd0), .*);

    integer fd, jobs, cycles, expected, groups=0, gap, count=0;
    reg [15:0] signature;
    reg [63:0] sum, target;
    initial begin
        fd = $fopen("build/firmware/groups.txt","r");
        if (!fd) $fatal(1,"group input missing");
        while ($fscanf(fd,"%h %d %d %h %d",row,quota,expected,signature,target)==5) begin
            ready=0; rst_n=0; #500; rst_n=1;
            #32000; @(posedge clk); #1; ready=1;
            repeat (2) @(posedge clk);
            #1;
            for (jobs=0; jobs<quota; jobs=jobs+1) begin
                if (!active || !powered || task_id!==row[23:20]) $fatal(1,"job missing");
                cycles=0; sum=0;
                do begin
                    @(posedge clk);
                    sum=sum+power_uw;
                    cycles=cycles+1;
                    if (cycles>expected) $fatal(1,"job stalled %d",task_id);
                end while (!task_done);
                if (cycles!=expected || result!==signature || sum!==target)
                    $fatal(1,"mismatched job %d cycles %d sum %d",task_id,cycles,sum);
                count=count+1;
                #1;
                if (jobs+1<quota) begin
                    for (gap=0; gap<4; gap=gap+1) begin
                        if (!powered || active) $fatal(1,"bad reset gap");
                        @(posedge clk); #1;
                    end
                end
            end
            if (powered || active) $fatal(1,"unreleased rail");
            groups=groups+1;
        end
        if (groups!=12) $fatal(1,"incomplete group set");
        $display("PASS openMSP430 resident groups=%0d jobs=%0d",groups,count);
        $finish;
    end
endmodule
