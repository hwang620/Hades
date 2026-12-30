`timescale 1ns/1ps
// Read unmodified instruction boundaries. Interrupt a running thread and
// retain its RAM while the CPU and all architectural registers reset.
module ink_tb;
    reg clk=0, active, reboot=0;
    wire writing;
    wire [13:0] addr;
    wire [15:0] result, power_uw;
    mcu cpu(.irq(14'd0),.read_data(addr==14'hc9 ? {15'b0,reboot} : 16'b0),.*);
    always #62.5 clk=~clk;
    integer seen=0;
    reg [15:0] task_pc;
    initial begin
        active=0;
        if (!$value$plusargs("task_pc=%h",task_pc)) $fatal(1,"missing PC");
        $readmemh("build/ink/nv.hex",cpu.ram);
        repeat (5) @(posedge clk);
        #1; active=1;
        repeat(20000) begin
            @(posedge clk);
            if (^power_uw===1'bx) $fatal(1,"unknown core state");
            $display("RUN %d %h %h %0d %0d %0d",reboot,cpu.core.pc,cpu.core.decode_noirq,
                     power_uw,!cpu.dmem_cen,!cpu.dmem_cen && cpu.ram_we_n!=3);
            if(cpu.core.decode_noirq && cpu.core.pc==task_pc) begin
                seen=seen+1;
                if(seen==5) begin
                    #1; active=0; reboot=1;
                    repeat (5) @(posedge clk);
                    #1; active=1;
                end
                if(seen==8) begin
                    $display("PASS InK");
                    $finish;
                end
            end
        end
        $fatal(1,"scheduler timeout at PC %h",cpu.core.pc);
    end
endmodule
