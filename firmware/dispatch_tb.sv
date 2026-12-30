`timescale 1ns/1ps
// Use the same synchronous ROM, RAM and power outputs as the application.
module dispatch_tb;
    reg clk=0, active, pending=0;
    reg [13:0] irq=0;
    reg [15:0] mv=2650, config_word=0, posted=0;
    wire writing;
    wire [13:0] addr;
    wire [15:0] result, power_uw;
    always #62.5 clk = ~clk;
    wire [15:0] data = addr==14'hc2 ? 16'd40000 :
                       addr==14'hc8 ? 7 :
                       addr==14'hcb ? mv :
                       addr==14'hcc ? 5700 :
                       addr==14'hcd ? config_word :
                       addr==14'hcf ? {15'b0,pending} : 0;
    mcu cpu(.read_data(data), .*);
    wire idle = cpu.core.cpuoff && cpu.core.gie && cpu.core.e_state==4'hd;
    // A PMEM data read may overlap a decode from the instruction buffer.
    wire [15:0] instruction = cpu.core.frontend_0.ir;
    wire [15:0] sp = cpu.core.execution_unit_0.register_file_0.r1;
    wire [15:0] sr = cpu.core.execution_unit_0.register_file_0.r2;
    wire [15:0] r12 = cpu.core.execution_unit_0.register_file_0.r12;
    integer sample=0, acknowledgments=0, posts=0, masks=0;

    always @(posedge clk) if (active && writing) begin
        case (addr)
            14'hcd: begin
                if ($test$plusargs("gpio") && result!==masks) $fatal(1,"mask order");
                config_word <= result;
                masks <= masks+1;
            end
            14'hce: begin posted <= result; posts <= posts+1; end
            14'hcf: begin
                if (result!==1 || !pending) $fatal(1,"unexpected acknowledgment");
                pending <= 0;
                acknowledgments <= acknowledgments+1;
            end
        endcase
    end

    task tick;
        begin
            @(posedge clk);
            if (^power_uw===1'bx) $fatal(1,"unknown power sample");
            // Sample the active edge before nonblocking register updates.
            $display("EDGE %0d %0d %h %h %h %h %h %h %h %h %h %h %h",sample,
                     power_uw,cpu.core.pc,cpu.core.decode_noirq,instruction,cpu.core.e_state,
                     cpu.core.irq_acc,sp,cpu.dmem_cen ? 2'b11 : cpu.ram_we_n,
                     cpu.per_en ? {addr,1'b0} : 0,writing,writing ? result : 0,
                     cpu.pmem_cen ? 0 : {1'b1,cpu.pc,1'b0});
            #1;
        end
    endtask

    task interrupt(input integer id, input status, input [15:0] level, expected);
        integer accepts, returns;
        reg [15:0] old_pc, old_sr, old_r12;
        begin
            if (!idle || sp!==16'h2200) $fatal(1,"invalid retained state");
            old_pc=cpu.core.pc; old_sr=sr; old_r12=r12;
            sample=id; pending=status; mv=level; posted=0;
            accepts=0; returns=0; acknowledgments=0; posts=0;
            irq=14'h4;
            do begin
                tick;
                if (cpu.core.irq_acc==14'h4) begin irq=0; accepts=accepts+1; end
                if (cpu.core.decode_noirq && instruction==16'h1300) returns=returns+1;
            end while (!idle || !accepts);
            if (accepts!=1 || returns!=1 || pending || acknowledgments!=status ||
                posted!==expected || posts!=(expected!=0)) $fatal(1,"IRQ contract %0d",id);
            if (sp!==16'h2200 || sr!==old_sr || r12!==old_r12 || cpu.core.pc!==old_pc)
                $fatal(1,"RETI failed to restore the interrupted state");
            if (cpu.ram[4095]!==old_pc || cpu.ram[4094]!==old_sr)
                $fatal(1,"stacked PC/SR mismatch");
        end
    endtask
    initial begin
        active=0;
        repeat (5) @(posedge clk);
        #1; active=1;
        do tick; while (!idle);
        if ($test$plusargs("sleep")) begin
            repeat(520) begin
                tick;
                if(!idle || !cpu.dmem_cen || writing) $fatal(1,"idle activity");
            end
            $display("PASS sleep");
            $finish;
        end
        if ($test$plusargs("gpio")) begin
            if (masks!=16 || r12!==0 || sp!==16'h2200) $fatal(1,"GPIO sweep");
        end else begin
            interrupt(1,1,2650,$test$plusargs("ready") ? 1 : 7);
            interrupt(2,0,2650,0);
            if ($test$plusargs("checked") || $test$plusargs("timer")) begin
                interrupt(3,1,2350,0);
                interrupt(4,1,$test$plusargs("timer") ? 2600 : 2500,7);
            end
        end
        $display("PASS dispatch");
        $finish;
    end
    initial #2000000 $fatal(1,"timeout pc=%h",cpu.core.pc);
endmodule
