`timescale 1ns/1ps
module page_cursor_tb;
    reg clk=0, rst_n=1, ready=1, task_done=0, brownout=0;
    reg [23:0] rom [0:13];
    reg [3:0] cursor=0;
    wire [23:0] descriptor=rom[cursor];
    wire [23:0] fram_row=dut.fram_row;
    wire [3:0] next_cursor, task_id, profile_id;
    wire [5:0] vref_code;
    wire [2:0] slot;
    wire write, grant, armed, powered;
    wire valid=dut.valid;
    wire retire=dut.retire;
    hades dut(.ctrl_ready(1'b1), .*);

    // The durable word survives controller resets. A write is a single
    // atomic edge in this host model, with no torn-write state.
    integer commits=0;
    always @(posedge clk) if (write) begin
        cursor <= next_cursor;
        commits <= commits + 1;
    end

    task pulse(input commit);
        begin
            #62.5;
            if (write!==commit || retire!==commit) $fatal(1,"unexpected commit at %d",cursor);
            clk=1; #62.5; clk=0;
        end
    endtask

    task restart(input [3:0] expected);
        begin
            rst_n=0; #125;
            if ({slot,armed,grant,retire,write,powered}!==0 || cursor!==expected)
                $fatal(1,"bad recovery at %d",expected);
            task_done=0; rst_n=1; #1;
        end
    endtask

    task masked_slot;
        reg [2:0] old_slot;
        reg [3:0] old_cursor;
        begin
            old_slot=slot; old_cursor=cursor;
            #32000;
            if ({valid,fram_row,grant,armed}!==0 || next_cursor!==cursor)
                $fatal(1,"unmasked slot %d at %d",slot,cursor);
            pulse(0);
            if (slot!==old_slot+1'b1 || cursor!==old_cursor || grant || armed)
                $fatal(1,"bad inactive advance");
        end
    endtask

    // Stop just before the durable edge so reset can cut a pending write.
    task issue(input [3:0] expected);
        reg [23:0] word;
        begin
            if (cursor!==expected) $fatal(1,"out of order at %d",expected);
            ready=1;
            while (slot!=expected[2:0]) masked_slot;
            word=rom[expected] & 24'hff3fff;
            #(powered ? 8000 : 32000);
            if ({valid,armed,grant}!==3'b100 || fram_row!==word ||
                {task_id,profile_id,vref_code}!=={word[23:20],word[13:4]})
                $fatal(1,"wrong descriptor at %d",expected);
            pulse(0);
            if ({armed,grant}!==2'b10) $fatal(1,"missing arm");
            // Keep a previous completion high through the next arm.
            task_done=0; ready=0; pulse(0);
            if ({armed,grant,powered}!==3'b100 || slot!==expected[2:0]) $fatal(1,"FIFO skipped head");
            ready=1; pulse(0);
            if ({armed,grant,powered}!==3'b011 || cursor!==expected) $fatal(1,"bad grant");
            task_done=1; #1;
            if ({retire,write}!==2'b11 || next_cursor!==(expected+1)%14)
                $fatal(1,"bad pending write at %d",expected);
        end
    endtask

    task commit(input [3:0] old);
        reg keep;
        begin
            keep=descriptor[0] && old!=7 && old!=13;
            pulse(1);
            if (powered!==keep) $fatal(1,"bad rail hold at %d",old);
            if (cursor!==(old+1)%14 || slot!==old[2:0]+1'b1 ||
                {grant,armed,retire,write}!==0 || next_cursor!==cursor)
                $fatal(1,"bad commit at %d",old);
        end
    endtask

    // Replay the observed holds, successful grants and masked slots.
    // Synthetic completion triggers the same commit used in the reset tests.
    task run_events(input string file);
        integer fd, count, start, position, word, sample, op, held, windows, n, jobs, warm;
        reg was_on;
        begin
            fd=$fopen(file,"r");
            if (!fd) $fatal(1,"missing events");
            held=0; windows=0; n=0; jobs=0; warm=0;
            while (!$feof(fd)) begin
                count=$fscanf(fd,"%d %d %h %d %d\n",start,position,word,sample,op);
                if (count!=5) $fatal(1,"malformed queue event");
                if (start) begin
                    cursor=0; restart(0); windows=windows+1; held=0;
                end
                ready=sample[0]; task_done=0; #1;
                if (windows==0 || slot!==position[2:0] || fram_row!==word[23:0])
                    $fatal(1,"event %d disagrees with queue state",n);
                if (op==2) begin
                    if (held) $fatal(1,"masked a held row");
                    masked_slot;
                end else begin
                    if (!valid || (op!=1 && op!=3) || (sample!=(op==1)))
                        $fatal(1,"bad admission event");
                    was_on=powered;
                    if (!held) begin #(was_on ? 8000 : 32000); pulse(0); end
                    if (powered!==was_on) $fatal(1,"power changed during arm");
                    if (!armed) $fatal(1,"disarmed at %d",n);
                    pulse(0);
                    if (grant!==sample[0] || powered!==grant) $fatal(1,"wrong decision at %d",n);
                    held=!sample;
                    if (sample) begin
                        warm=warm+was_on;
                        task_done=1; #1; commit(cursor); jobs=jobs+1;
                    end
                end
                n=n+1;
            end
            $fclose(fd);
            if (windows!=3 || n==0 || commits!=42+jobs) $fatal(1,"missing window or commit");
            $display("PASS stream windows=%0d decisions=%0d commits=%0d warm=%0d",windows,n,jobs,warm);
        end
    endtask

    integer i;
    string path;
    initial begin
        if ($value$plusargs("rom=%s",path)) begin
            $readmemh(path,rom);
            for (i=0;i<14;i=i+1)
                if (^rom[i]===1'bx) $fatal(1,"missing or unknown descriptor %d",i);
        end else begin
            // Stress the adapter with repeat and skip set in the fixture.
            for (i=0;i<14;i=i+1) rom[i]={(i[3:0]+1'b1),4'h9,2'b11,4'd6,i[5:0],4'h8};
        end
        #1;
        restart(0);
        for (i=0;i<14;i=i+1) begin
            issue(i); restart(i);        // Loss before the atomic write.
            issue(i); commit(i);
            if (powered) begin
                brownout=1; #1;
                if (powered || grant || write) $fatal(1,"brownout kept a warm handoff");
                brownout=0;
            end
            restart((i+1)%14);           // Loss after the atomic write.
        end
        // Two uninterrupted laps except for an aborted grant at the wrap.
        repeat (2) begin
            for (i=0;i<14;i=i+1) begin
                issue(i);
                if (i==13) begin
                    brownout=1; #125; pulse(0);
                    if (grant || armed || cursor!==13) $fatal(1,"brownout lost head");
                    brownout=0; issue(i);
                end
                commit(i);
            end
        end
        issue(0); restart(0);
        for (i=14;i<16;i=i+1) begin
            cursor=i; restart(i);
            repeat (8) masked_slot;
        end
        if (commits!=42) $fatal(1,"duplicate or missing durable write");
        $display("PASS cursor before=14 after=14 invalid=2 commits=%0d",commits);
        if ($value$plusargs("events=%s",path)) run_events(path);
        $finish;
    end
    initial #50000000 $fatal(1,"controller stalled");
endmodule
