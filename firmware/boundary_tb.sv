`timescale 1ns/1ps
// Observe actual InK stores. Preserve only the linked .nv region over power loss.
module boundary_tb;
    reg clk=0, active, reboot=0;
    reg [13:0] irq=0;
    wire writing;
    wire [13:0] addr;
    wire [15:0] result,power_uw;
    integer id,idx,state,journal,nv_end,entry,isr,cut,period,limit;
    reg [15:0] signature=0;
    wire [15:0] data=addr==14'hc8 ? id[15:0] : addr==14'hc9 ? signature :
                     addr==14'hcc ? {15'b0,reboot} : addr==14'hcb ? 16'd2650 : 16'd0;
    mcu cpu(.read_data(data),.*);
    always #62.5 clk=~clk;
    integer cycle=0,accepted=0,ticks=0,posts=0,returns=0,merged=0;
    integer fires=0, payload=0, enabled=0, first=0, count=0, j, slot, prev=0;
    integer commits=0,arm=0;
    reg [15:0] st;
    initial begin
        active=0;
        if (!$value$plusargs("id=%d",id) || !$value$plusargs("idx=%d",idx) ||
            !$value$plusargs("state=%d",state) || !$value$plusargs("entry=%d",entry) ||
            !$value$plusargs("isr=%d",isr) || !$value$plusargs("journal=%d",journal) ||
            !$value$plusargs("nv_end=%d",nv_end) || !$value$plusargs("cut=%d",cut) ||
            !$value$plusargs("period=%d",period) || !$value$plusargs("limit=%d",limit))
            $fatal(1,"missing arguments");
        $readmemh("build/boundary/nv.hex",cpu.ram);
        repeat(5) @(posedge clk);
        #1; active=1;
        while(cycle<200000) begin
            @(posedge clk);
            cycle=cycle+1;
            if ($test$plusargs("profile")) $display("LOAD %0d %0d %0d",power_uw,!cpu.dmem_cen && cpu.ram_we_n!=3,cpu.core.gie);
            if(cpu.core.decode_noirq && cpu.core.pc==entry) begin
                if(!first) first=cycle;
                $display("BEGIN %0d %0d",cycle,cpu.core.gie);
                payload=1;
                arm=1;
            end
            if(payload && cpu.core.gie) enabled=enabled+1;
            if(cpu.core.irq_acc==14'h4) begin
                accepted=accepted+1;
                $display("ACK %0d %0d",cycle,payload);
                irq<=0;
            end
            if(cpu.core.decode_noirq && cpu.core.pc==isr) fires=fires+1;
            if(cpu.core.decode_noirq && cpu.core.frontend_0.ir==16'h1300) returns=returns+1;
            if(writing && addr==14'hce) begin
                if(result!==1) $fatal(1,"ISR rail read");
                posts=posts+1;
            end
            if(writing && addr==14'hca) $display("WORD %04x",result);
            if(writing && addr==14'hc9) begin
                signature<=result;
                $display("RESULT %0d %04x %0d",cycle,result,enabled);
                payload=0;
                enabled=0;
            end
            if(arm && period>0) begin
                count=count+1;
                if(count==period) begin
                    ticks=ticks+1;
                    if(irq!=0 && !cpu.core.irq_acc[2]) merged=merged+1;
                    irq<=4;
                    count=0;
                end
            end
            #1;
            st=cpu.ram[(state-512)/2];
            if(first && st!=prev) $display("ST %0d %0d",cycle,st);
            prev=st;
            slot=cpu.ram[(idx-512)/2][7:0];
            if(slot!=0 && slot!=1) $fatal(1,"bad slot");
            j=(journal-512)/2+2*slot;
            if(cpu.ram[j]!=commits) begin
                if(cpu.ram[j]!==commits+1) $fatal(1,"invalid sequence");
                commits=commits+1;
                $display("COMMIT %0d %0d %04x",cycle,commits,cpu.ram[j+1]);
            end
            if(cycle==cut) begin
                $display("CUT %0d %0d %0d",cycle,commits,st);
                active=0; reboot=1; irq=0; count=0; arm=0;
                payload=0; signature=0; enabled=0;
                for(j=(nv_end-512)/2;j<4096;j=j+1) cpu.ram[j]=0;
                repeat(5) @(posedge clk);
                #1;active=1;
            end
            if(commits==limit) begin
                $display("SUMMARY %0d %0d %0d %0d %0d %0d",ticks,accepted,fires,posts,returns,merged);
                $finish;
            end
        end
        $fatal(1,"timeout %h",cpu.core.pc);
    end
endmodule
