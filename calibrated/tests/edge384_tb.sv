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

    // Adversarial READY: assert through the last forbidden edge.
    // Test every TAP code and restart on backup loss mid-settle.
    integer code,mode,edge_no;
    task check_quiet;
        begin
            for(edge_no=1;edge_no<=511;edge_no=edge_no+1) begin
                ready=(edge_no>=243);
                tick;
                if(ldo_en || grant || (edge_no<511 && armed))
                    $fatal(1,"early power code=%d edge=%d",code,edge_no);
            end
            if(!armed) $fatal(1,"late arm");
            ready=0; repeat(3) begin tick; if(ldo_en || grant || !armed) $fatal(1,"stale sample");end
            ready=1; tick;
            if(!ldo_en || grant) $fatal(1,"no immediate start");
            ready=0; repeat(48) begin tick; if(grant || !ldo_en) $fatal(1,"startup");end
            tick;
            if(!grant || !reset_n || !clk_en) $fatal(1,"no grant");
        end
    endtask
    initial begin
        #1;
        for(mode=0;mode<3;mode=mode+1) begin
            for(code=0;code<64;code=code+1) begin
                ready=0; enable=0; rst_n=0;tick;rst_n=1;tick;
                send(1,code[5:0],0);enable=1;tick;
                if(task_id!=1 || vref_code!=code || changing) $fatal(1,"tap/route invalid");
                if(mode) begin
                    repeat(510) tick;
                    ready=1;backup_ok=0;tick;
                    if(ldo_en || grant || armed) $fatal(1,"backup cut");
                    enable=(mode==2);backup_ok=1;ready=0;tick;
                    // The final changing edge reloads delay_left itself.
                    while(changing) begin
                        if(armed || ldo_en || grant) $fatal(1,"powered while rematching");
                        tick;
                    end
                    if(mode==1) begin enable=1;tick;end
                    if(task_id!=1 || vref_code!=code) $fatal(1,"lost task");
                end
                check_quiet;
            end
            $display("PASS mode=%0d codes=64 cycles=%0d",mode,cycles);
        end
        $finish;
    end
    initial begin #30000000; $fatal(1,"timeout"); end
endmodule
