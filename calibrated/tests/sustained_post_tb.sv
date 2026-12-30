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
        #1;rst_n=0;backup_ok=0;tick;rst_n=1;tick;backup_ok=1;tick;
        if($value$plusargs("phase=%s",phase)) begin
            if(!$value$plusargs("vcd=%s",path)) $fatal(1,"need output path");
            enable=0;send(1,57,0);enable=1;
            if(phase=="scan") begin
                tick;
                $dumpfile(path); $dumpvars(0,dut);
                repeat(256) tick;
                $display("PASS scan"); $finish;
            end
            while(!armed) tick;
            if(phase=="run") launch;
            repeat(20) tick;
            $dumpfile(path); $dumpvars(0,dut);
            if(phase=="match") begin
                for(k=0;k<32;k=k+1) begin
                    present=15^((k+1)&1);
                    #1;
                    if(!changing) $fatal(1,"missing route change");
                    while(changing) tick;
                    // Reference recovery is characterized separately.
                end
            end else if(phase=="park" || phase=="run") repeat(256) tick;
            else $fatal(1,"phase");
            $display("PASS %s end cycle %0d",phase,cycles);
            $finish;
        end
        // Isolate recurring dispatch with a stable route and parked MCU clocks.
        // The next positive edge is the admission edge. Stop after retirement.
        if($value$plusargs("recurring=%s",path)) begin
            enable=0;
            send(1,12,0);
            enable=1;
            launch;
            task_done=1;tick;task_done=0;
            if(!armed) $fatal(1,"recurring rearm");
            first=cycles;
            $dumpfile(path); $dumpvars(0,dut);
            for(k=0;k<64;k=k+1) begin
                if(!armed) $fatal(1,"unexpected stall");
                launch;
                task_done=1;tick;task_done=0;
                if(!armed || grant || !pending) $fatal(1,"bad retirement");
            end
            if(jobs!=65 || cycles-first!=64*51) $fatal(1,"missing grant");
            $display("PASS 64 recurring decisions, 51 active clocks each");
            $finish;
        end
        if($value$plusargs("dump=%s",path)) begin
            $dumpfile(path); $dumpvars(0,dut);
        end
        send(1,5,1);
        for(k=0;k<16;k=k+1) begin
            enable=0;
            focus=k%2; above_floor=$random(seed); rail_capable=$random(seed);
            present=$random(seed)|1;
            inside_window=$random(seed); below=$random(seed)&~inside_window;
            preferred=$random(seed);
            for(j=0;j<BANKS;j=j+1) volts[j]=$unsigned($random(seed))%3301;
            for(j=0;j<BANKS*BANKS;j=j+1)
                bank_less[j]=volts[j%BANKS]+200<volts[j/BANKS];
            send(1+k%12,k%2 ? 33 : 5,0);
            enable=1;
            while(!armed) tick;
            if(task_id!=1+k%12 || vref_code!=(k%2 ? 33 : 5)) $fatal(1,"bad selection");
            if(k%4==0) begin
                ready=1;tick;ready=0;repeat(k+1) tick;
                brownout=1;tick;
                if(grant || ldo_en || !pending) $fatal(1,"cut");
                brownout=0;cuts=cuts+1;
            end
            launch;
            repeat(8) tick;
            task_done=1;tick;task_done=0;
            if(grant || !pending) $fatal(1,"recurring retirement");
            repeat(3) tick;
            launch;
            if(k%4==1) begin
                backup_ok=0;tick;backup_ok=1;
                if(grant || ldo_en || !pending) $fatal(1,"backup loss");
                cuts=cuts+1;launch;
            end
            task_done=1;tick;task_done=0;
        end
        if(jobs!=36 || cuts!=8) $fatal(1,"missing coverage");
        $display("PASS bank gates banks=%0d cycles=%0d grants=%0d cuts=%0d",BANKS,cycles,jobs,cuts);
        $finish;
    end
    initial begin #3000000; $fatal(1,"timeout");end
endmodule
