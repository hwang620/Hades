`timescale 1ns/1ps
// Compare the mapped or routed netlist with the bank replay RTL at 8 MHz.
module substrate_tb #(parameter integer BANKS=4);
    localparam integer P=4*BANKS;
    reg clk=0,rst_n=1,brownout=0,backup_ok=1,enable=1,rx=0,task_done=0;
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
    wire qualified,ready;
    integer mask_cycles;
    tap_valid stable(.clk(clk),.rst_n(rst_n),.brownout(brownout),.backup_ok(backup_ok),
                     .vref_code(vref_code),.rx(rx),.ready(qualified));
    assign ready=mask_cycles==0 ? rx : qualified;
    reg cal_req=0; wire cal_busy,cal_valid,cal_error; wire [8:0] dac;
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
            rx=1; tick; rx=0; start=cycles;
            while(!grant) begin
                if(!ldo_en) $fatal(1,"power ramp interrupted");
                tick;
            end
            // The 48 ramp clocks precede the transition from POWER to RUN.
            if(cycles-start!=49) $fatal(1,"wrong startup latency %d",cycles-start);
            jobs=jobs+1;
        end
    endtask

    integer fd, code, bit_in, count=0, seen_high=0, first_power=-1, expect_high;
    reg bits [0:35];
    string bfile;
    integer center,trial,dest;
    initial begin
        if (!$value$plusargs("bfile=%s",bfile) || !$value$plusargs("center=%d",center)) $fatal;
        $readmemb(bfile,bits);
        if (!$value$plusargs("wave=%s",path) || !$value$plusargs("code=%d",code) ||
            !$value$plusargs("mask=%d",mask_cycles) || !$value$plusargs("high=%d",expect_high))
            $fatal(1,"args");
        fd=$fopen(path,"r");
        if(!fd) $fatal(1,"missing waveform");
        #1;rst_n=0;tick;rst_n=1;tick;
        enable=0; cal_req=1; tick; cal_req=0;
        for(trial=0;trial<36;trial=trial+1)begin
            rx=bits[trial];
            repeat(768) begin
                tick;
                if(ldo_en || grant || cal_error)$fatal(1,"activity during calibration");
            end
        end
        rx=0;
        if(!cal_valid || cal_busy || dac !== (center>455?511:center+56))$fatal(1,"center");
        repeat (480) begin tick; if (ldo_en||grant||!cal_valid) $fatal; end start=cycles; send(1,code,0); enable=1;
        while(vref_code!=code) tick;
        dest=center+56-code; $display("LATENCY %0d",cycles-start);
        if(dac!==(dest>511 ? 511 : dest) || !cal_valid)$fatal(1,"wrong active DAC");
        while($fscanf(fd,"%d",bit_in)==1) begin
            // Compare a direct connection and the external TAP-valid RTL.
            rx=bit_in;
            tick;
            count=count+1;
            if(ldo_en && first_power<0) first_power=count;
            if(grant) seen_high=1;
        end
        if(count!=960) $fatal(1,"sample count");
        $display("%0d,%0d,%0d,%0d,%0d",code,mask_cycles,first_power,seen_high,expect_high);
        if(mask_cycles>0 && (seen_high!=expect_high || (first_power>=0 && first_power<=mask_cycles))) $fatal(1,"external qualifier");
        $finish;
    end
    initial begin #6000000; $fatal(1,"timeout"); end
endmodule
