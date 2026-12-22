`timescale 1ns/1ps
module substrate_tb;
    string vcd_path;
    reg clk=0,rst_n=1,brownout=0,backup_ok=0,enable=1,ready=1,task_done=0;
    reg serial_valid=0,serial_start=0,serial_bit=0;
    reg [3:0] present=4'b1010;
    reg [15:0] below=0,inside_window=16'h8421,preferred=0;
    wire [15:0] route;
    wire [3:0] bootstrap,task_id;
    wire [5:0] vref_code;
    wire [7:0] pending;
    wire changing,accepted,malformed,ldo_en,clk_en,reset_n,grant,armed;
`ifdef ROUTE_ACTIVITY
    wire VDD,VSS;
    initial begin
`ifdef FAST_PORT
        if (!$value$plusargs("dump=%s",vcd_path)) vcd_path="build/fast/activity.vcd";
            $dumpfile(vcd_path);
`else
        $dumpfile("build/route/activity.vcd");
`endif
        $dumpvars(0,dut);
    end
`endif
    substrate dut(.*);
    always #62.5 clk=~clk;
    integer i;
    reg [31:0] frame={3'd5,1'b1,4'd7,4'd2,8'd1,1'b0,6'd38,5'd0};
    initial begin #120000; $fatal(1,"timeout");end
    initial begin
        #1;rst_n=0;#500;rst_n=1;
        if(bootstrap!==2 || route!==0 || grant!==0) $fatal(1,"startup");
        backup_ok=1;
        for(i=31;i>=0;i=i-1) begin
            @(negedge clk);serial_valid=1;serial_start=i==31;serial_bit=frame[i];
        end
        @(negedge clk);serial_valid=0;
        if(!accepted || route!==16'h8020) $fatal(1,"route or descriptor");
        repeat(125) @(negedge clk);
        present=4'b0101;
        repeat(260) begin
            @(negedge clk);
            if(ldo_en!==0) $fatal(1,"settling bypassed");
        end
        wait(grant);#1;
        if(route!==16'h0401 || task_id!==7 || vref_code!==38) $fatal(1,"wrong launch");
        ready=0;present=0;repeat(25) @(negedge clk);
        if(grant!==1 || route!==0) $fatal(1,"atomicity");
        task_done=1;@(negedge clk);
        if(pending!==0 || grant!==0) $fatal(1,"retirement");
        $display("PASS substrate cold start, remap, settling, atomic dispatch and completion");
        $finish;
    end
endmodule
