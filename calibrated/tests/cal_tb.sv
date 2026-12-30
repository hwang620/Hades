`timescale 1ns/1ps
// Compare the mapped or routed netlist with the bank replay RTL at 8 MHz.
module substrate_tb #(parameter integer BANKS=4);
    localparam integer P=4*BANKS;
    reg clk=0,rst_n=1,brownout=0,backup_ok=1,enable=0,ready=0,task_done=0;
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
    reg cal_req=0; wire cal_busy,cal_valid,cal_error; wire [8:0] dac;
    routed dut(.*);
    integer volts[0:BANKS-1];
    string path,phase;
    reg match_window=1,coupled=1,focus=1;
    reg [3:0] above_floor=3,rail_capable=7;
    always #62.5 clk=~clk;
    wire [8:0] refdac;
    wire rbusy,rvalid,rerror;
    trim reftrim (.clk(clk),.rst_n(rst_n && backup_ok && !brownout),.rx(ready),
      .start(cal_req),.task_code(vref_code),.busy(rbusy),.valid(rvalid),.error(rerror),.dac(refdac));
    reg sample[0:35];
    integer i,j,fh,checkcode;
    string src,dump;
    task step;
      begin
        @(negedge clk);
        if ({cal_busy,cal_valid,cal_error,dac}!=={rbusy,rvalid,rerror,refdac} ||
           ^{cal_busy,cal_valid,cal_error,dac}===1'bx || grant || ldo_en)
           $fatal(1,"calibration mismatch or unsafe turn-on");
      end
    endtask
    task start;
      begin
        cal_req=1;step();cal_req=0;
        if(!cal_busy || cal_valid || cal_error)$fatal(1,"request not accepted");
      end
    endtask
    initial begin
        #1;rst_n=0;repeat(4) @(negedge clk);rst_n=1;step();
        if($value$plusargs("bits=%s",src)) begin
            $readmemb(src,sample);
            if(!$value$plusargs("center=%d",checkcode))$fatal;
            if($value$plusargs("dump=%s",dump))begin $dumpfile(dump);$dumpvars(0,dut);end
            start();
            for(i=0;i<36;i=i+1)begin
                $display("TRIAL %0d %0d %0d",i,dac,sample[i]);
                ready=sample[i];
                for(j=0;j<768;j=j+1) step();
            end
            if(cal_busy || !cal_valid || cal_error || dac!==(checkcode>455 ? 511 : checkcode+56))$fatal(1,"invalid center %d %d",checkcode,dac);
            $display("PASS calibrated %0d cycles center=%0d output=%0d",27648,checkcode,dac);
        end else begin
            start();ready=0;repeat(768)step();
            if(!cal_error || cal_valid || cal_busy)$fatal(1,"stuck low");
            start();ready=1;repeat(19*768)step();
            if(!cal_error || cal_valid || cal_busy)$fatal(1,"stuck high");
            start();repeat(400)step();brownout=1;step();
            if(cal_valid || cal_busy || cal_error)$fatal(1,"brownout");
            brownout=0;start();repeat(900)step();backup_ok=0;step();
            if(cal_valid || cal_busy || cal_error)$fatal(1,"backup");
            $display("PASS stuck-low, stuck-high, brownout and lost backup");
        end
        $finish;
    end
endmodule
