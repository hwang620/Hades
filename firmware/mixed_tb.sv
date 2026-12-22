`timescale 1ns/1ps
// Exercise the mixed rail hold with a real ROM and a persistent cursor.
// The replay checks charge time. Here the next sample is always ready.
module mixed_tb;
    reg clk=0, rst_n=1, request=0, enable=0;
    reg [3:0] cursor=0;
    reg [23:0] descriptor;
    wire [3:0] task_id, profile_id, next_cursor;
    wire [5:0] vref_code;
    wire [2:0] slot;
    wire write, armed, grant, powered, writing;
    wire [13:0] addr;
    wire [15:0] read_data = addr==14'hc8 ? {12'b0,task_id} : 0;
    wire [15:0] result, power_uw;
    wire task_done = writing && addr==14'hc9;
    always #62.5 clk = ~clk;
    always @(negedge clk) enable <= request || (grant && task_done);
    always @(posedge clk) if (enable && write) cursor <= next_cursor;
    hades ctrl(.clk(clk && enable), .ready(1'b1), .ctrl_ready(1'b1), .brownout(1'b0), .*);
    mcu cpu(.active(grant), .irq(14'd0), .*);

    integer fd, cycles, expected, n, warm=0;
    reg [15:0] signature;
    reg [63:0] sum, target;
    reg held=0;
    initial begin
        fd=$fopen("build/firmware/mixed.txt","r");
        if (!fd) $fatal(1,"missing mixed descriptors");
        rst_n=0; #501; rst_n=1;
        for (n=0; n<14; n=n+1) begin
            if ($fscanf(fd,"%h %d %h %d",descriptor,expected,signature,target)!=4)
                $fatal(1,"short mixed queue");
            #(held ? 8000 : 32000);
            if (powered!==held || grant || cursor!==n || slot!==n[2:0])
                $fatal(1,"settling failure at %d",n);
            request=1; @(negedge clk); @(posedge clk); #1;
            if (!armed || powered!==held) $fatal(1,"rail dropped while arming");
            @(posedge clk); #1; request=0;
            if (!grant || !powered || task_id!==descriptor[23:20]) $fatal(1,"missing launch");
            warm=warm+held;
            cycles=0; sum=0;
            do begin
                @(posedge clk);
                cycles=cycles+1;
                sum=sum+power_uw;
                if (cycles>expected) $fatal(1,"mixed job stalled");
            end while (!task_done);
            if (!write || !enable || cycles!=expected || result!==signature || sum!==target)
                $fatal(1,"bad mixed result or commit at %d",n);
            held=descriptor[0]; #1;
            if (cursor!==(n+1)%14 || powered!==held || grant) $fatal(1,"bad handoff");
        end
        if (powered || !warm) $fatal(1,"missing final shutdown or warm transition");
        $display("PASS openMSP430 mixed jobs=14 warm=%0d",warm);
        $finish;
    end
endmodule
