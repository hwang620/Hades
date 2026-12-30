`timescale 1ns/1ps
module profile_tb;
    reg clk = 0, active;
    reg [3:0] task_id;
    wire writing;
    wire [13:0] addr;
    wire [15:0] read_data = addr == 14'hc8 ? {12'b0,task_id} : 0;
    wire task_done = writing && addr == 14'hc9;
    wire [15:0] result, power_uw;
    mcu cpu(.irq(14'd0), .*);
    always #62.5 clk = ~clk;

    integer cycles, peak, id;
    reg [63:0] sum;
    initial begin
        active = 0;
        for (id=1; id<=14; id=id+1) begin
            repeat (4) @(posedge clk);
            #1;
            task_id = id;
            sum = 0;
            peak = 0;
            cycles = 0;
            active = 1;
            do begin
                @(posedge clk);
                if (^power_uw === 1'bx || cycles >= 200000)
                    $fatal(1, "task %0d PC %h invalid load or cycle bound",id,cpu.pc);
                cycles = cycles + 1;
                sum = sum + power_uw;
                $display("POWER %0d", power_uw);
`ifdef AMS_PROFILE
                $display("LOAD %0d %0d",power_uw,!cpu.dmem_cen && cpu.ram_we_n!=3);
`endif
                if (power_uw > peak) peak = power_uw;
                if (writing && addr == 14'hca)
                    $display("OUT %04x",result);
            end while (!task_done);
            $display("DONE %0d %0d %0d %0d %04x",id,cycles,sum,peak,result);
            #1;
            active = 0;
        end
        $finish;
    end
endmodule
