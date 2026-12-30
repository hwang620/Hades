`timescale 1ns/1ps
module dispatch_tb;
    reg clk=0,rst_n=0,brownout=0,enable=0,changing=0,ready=0,task_done=0;
    reg serial_valid=0,serial_start=0,serial_bit=0;
    wire accepted,malformed,ldo_en,clk_en,reset_n,grant,armed;
    wire [7:0] pending;
    wire [3:0] task_id;
    wire [5:0] vref_code;
`ifdef PER_TASK
    dispatch #(.SETTLE(3),.STARTUP(48),.FAST(1),.PULSE(1),.PER_TASK(1)) dut(.*);
`elsif FAST_PORT
    dispatch #(.SETTLE(3),.STARTUP(2),.FAST(1)) dut(.*);
`else
    dispatch #(.SETTLE(3),.STARTUP(2)) dut(.*);
`endif
    always #5 clk=~clk;
    task step;
        begin @(posedge clk); #1; end
    endtask
    task send(input [31:0] word,input integer last);
        integer i;
        begin
            for(i=31;i>=last;i=i-1) begin
                serial_valid=1;serial_start=i==31;serial_bit=word[i];step;
            end
            serial_valid=0;serial_start=0;
            if (last==0 && (accepted!==(!word[4:0]) || malformed!==( |word[4:0])))
                $fatal(1,"bad frame status");
        end
    endtask
    function [31:0] row(input [2:0] index,input [3:0] id,pri,input [7:0] urgency,input again);
        row={index,1'b1,id,pri,urgency,again,2'b00,id,5'd0};
    endfunction
    task expect_run(input [3:0] id);
        begin
            wait(grant); #1;
            if(task_id!==id || vref_code!=={2'b00,id} || !ldo_en || !clk_en || !reset_n)
                $fatal(1,"expected %d got %d",id,task_id);
        end
    endtask
    task finish_job;
        begin
            task_done=1;step;task_done=0;
            if(grant || ldo_en) $fatal(1,"stuck grant");
        end
    endtask
    initial begin #50000; $fatal(1,"timeout");end
    initial begin
        step;rst_n=1;
        send(row(0,1,1,255,0),12);
        if(pending!==0) $fatal(1,"partial frame committed");
        send(row(0,1,1,255,0)|1,0);
        if(pending!==0) $fatal(1,"reserved bits accepted");
`ifdef PER_TASK
        send(row(0,1,1,255,1)|2,0);
        if(pending!==0) $fatal(1,"multi-job admission accepted");
`endif
        send(row(0,1,1,255,0),0);
        send(row(1,2,2,1,1),0);
        send(row(2,3,2,1,1),0);
        send(row(7,4,2,2,0),0);
        enable=1;changing=1;ready=1;
        repeat(10) step;
        if(armed || ldo_en) $fatal(1,"dispatch during remap");
        changing=0;repeat(3) begin step;if(ldo_en) $fatal(1,"early start");end
        ready=0;repeat(5) step;
        if(!armed || ldo_en) $fatal(1,"energy wait");
        ready=1;expect_run(4);ready=0;step;
        send(row(7,5,3,0,0),0);
        expect_run(4);finish_job;ready=1;expect_run(5);
        brownout=1;#1;if(grant || reset_n || ldo_en) $fatal(1,"brownout");
        step;brownout=0;expect_run(5);finish_job;
        expect_run(2);finish_job;expect_run(3);finish_job;expect_run(2);
        send(32'h20000000,0);finish_job;
        expect_run(3);send(32'h40000000,0);finish_job;
        expect_run(1);finish_job;
        if(pending!==0) $fatal(1,"queue not empty");
`ifdef PER_TASK
        // A lone recurring task must close its window and sample ready again.
        ready=0;send(row(0,6,2,7,1),0);
        wait(armed);ready=1;step;ready=0;
        repeat(49) begin
            if(!ldo_en || grant || reset_n || clk_en) $fatal(1,"early release");
            step;
        end
        expect_run(6);finish_job;
        repeat(60) begin
            step;
            if(!armed || ldo_en || grant || pending!=1) $fatal(1,"missing fresh admission");
        end
        ready=1;step;ready=0;repeat(8) step;
        brownout=1;#1;
        if(ldo_en || grant || pending!=1) $fatal(1,"ramp abort");
        step;brownout=0;repeat(55) step;
        if(!armed || ldo_en || grant) $fatal(1,"stale admission");
        ready=1;expect_run(6);finish_job;
`endif
        $display("PASS serial ingress, updates, priority, urgency, RR, hold, retry and retirement");
        $finish;
    end
endmodule
