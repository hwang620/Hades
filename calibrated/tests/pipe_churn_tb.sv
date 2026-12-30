`timescale 1ns/1ps
// Compare the mapped or routed netlist with the bank replay RTL at 8 MHz.
module substrate_tb #(parameter integer BANKS=4);
    localparam integer P=4*BANKS;
    reg clk=0,rst_n=1,brownout=0,backup_ok=1,enable=1,ready=0,task_done=0;
    reg serial_valid=0,serial_start=0,serial_bit=0;
    reg [3:0] present=15;
    reg [P-1:0] below=0,inside_window='1,preferred=0;
    reg [BANKS*BANKS-1:0] bank_less=0;
    wire [P-1:0] route,rr;
    wire [3:0] bootstrap,task_id,rb,ri;
    wire [5:0] vref_code,rc;
    wire [7:0] pending,rp,rs;
    wire changing,accepted,malformed,ldo_en,clk_en,reset_n,grant,armed;
    wire VDD,VSS;
    wire cal_req=0; wire cal_busy,cal_valid,cal_error; wire [8:0] dac;
    routed dut(.*);
    substrate #(.FAST(1),.PULSE(1),.PER_TASK(1),.BANKS(BANKS),.STARTUP(48)) ref_top(
        .cal_busy(),.cal_valid(),.cal_error(),.dac(),
        .route(rr),.bootstrap(rb),.task_id(ri),.pending(rp),.vref_code(rc),
        .changing(rs[0]),.accepted(rs[1]),.malformed(rs[2]),.ldo_en(rs[3]),
        .clk_en(rs[4]),.reset_n(rs[5]),.grant(rs[6]),.armed(rs[7]),.*);
    wire [P+29:0] seen={route,bootstrap,task_id,vref_code,pending,armed,grant,reset_n,clk_en,ldo_en,malformed,accepted,changing};
    wire [P+29:0] expected={rr,rb,ri,rc,rp,rs};
    integer first, cycles=0, jobs=0, cuts=0, k, j, start, seed=27913;
    integer volts[0:BANKS-1];
    string path,phase;
    reg match_window=1,coupled=1,focus=1;
    reg [3:0] above_floor=3,rail_capable=7;
    always #62.5 clk=~clk;
    task tick;
        begin
            @(negedge clk);
            if (^seen===1'bx || seen!==expected)
                $fatal(1,"cycle %0d gates=%h RTL=%h",cycles,seen,expected);
            cycles=cycles+1;
        end
    endtask
    task send(input [3:0] id,input [5:0] tap,input bad);
        reg [31:0] frame;
        integer b;
        begin
            frame={3'd0,1'b1,id,4'd2,8'd1,1'b1,tap,3'd0,bad,1'b0};
            for(b=31;b>=0;b=b-1) begin
                serial_valid=1;serial_start=b==31;serial_bit=frame[b];tick;
            end
            serial_valid=0;serial_start=0;
            if(accepted===bad || malformed!==bad) $fatal(1,"descriptor validation");
        end
    endtask
    task launch;
        begin
            while(!armed) tick;
            ready=1; tick; ready=0; start=cycles;
            while(!grant) begin
                if(!ldo_en) $fatal(1,"power ramp interrupted");
                tick;
            end
            // The 48 ramp clocks precede the transition from POWER to RUN.
            if(cycles-start!=49) $fatal(1,"wrong startup latency %d",cycles-start);
            jobs=jobs+1;
        end
    endtask

    initial begin
        present=1; coupled=0; focus=0; inside_window=1; preferred=1;
        #4; rst_n=0; repeat(2) tick; rst_n=1;
        repeat(22) tick;
        if(route!==1 || changing) $fatal(1,"initial match");
        inside_window=2;
        #1; if(route!==0) $fatal(1,"unavailable source not isolated");
        for(k=0;k<96;k=k+1) begin
            preferred=k%2 ? 0 : 2;
            tick;
            if(route!==0 || !changing) $fatal(1,"churn");
        end
        preferred=2;
        repeat(21) begin tick; if(route!==0) $fatal(1,"early grant"); end
        tick; if(route!==2 || changing) $fatal(1,"recovery");
        brownout=1; #2; if(route!==0) $fatal(1,"brownout isolation");
        tick;
        $display("PASS churn=96 restart=22 mask=immediate brownout=isolated");
        $finish;
    end
endmodule
