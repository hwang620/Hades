`timescale 1ns/1ps
module substrate_tb;
    string vcd_path;
    reg clk=0,rst_n=1,brownout=0,backup_ok=0,enable=1,ready=0,task_done=0;
    reg serial_valid=0,serial_start=0,serial_bit=0;
    reg [3:0] present=15;
    reg [15:0] below=0,inside_window=16'hffff,preferred=16'h8421;
    wire [15:0] route;
    wire [3:0] bootstrap,task_id;
    wire [5:0] vref_code;
    wire [7:0] pending;
    wire changing,accepted,malformed,ldo_en,clk_en,reset_n,grant,armed;
`ifdef MAPPED
    wire VDD,VSS;
    substrate dut(.*);
`else
`ifdef PULSE_PORT
    substrate #(.FAST(1),.PULSE(1)) dut(.*);
`else
    substrate #(.FAST(1)) dut(.*);
`endif
`endif
    always #62.5 clk=~clk;
    integer i,j,n,edges=0,base,latency;
    always @(posedge clk) edges=edges+1;
    task send(input [3:0] id,input [3:0] extra);
        reg [31:0] frame;
        begin
            frame={3'd0,1'b1,id,4'd2,8'd1,1'b1,6'd38,extra,1'b0};
            for(i=31;i>=0;i=i-1) begin
                @(negedge clk);serial_valid=1;serial_start=i==31;serial_bit=frame[i];
            end
            @(negedge clk);serial_valid=0;serial_start=0;
            if(!accepted) $fatal(1,"not accepted");
        end
    endtask
    initial begin #800000; $fatal(1,"timeout"); end
    initial begin
        #1;rst_n=0;#500;rst_n=1;backup_ok=1;
        n=$test$plusargs("group") ? 4 : 1;
        send(7,n-1);
        while(armed!==1) @(negedge clk);
        if(route!==16'h8421 || task_id!==7 || vref_code!==38) $fatal(1,"bad arm");
        base=edges;
        if($test$plusargs("vcd")) begin
            if (!$value$plusargs("dump=%s",vcd_path)) vcd_path="build/fast/activity.vcd";
            $dumpfile(vcd_path);$dumpvars(0,dut);
        end
        for(j=0;j<32;j=j+1) begin
            if(!armed || grant) $fatal(1,"did not rearm");
            ready=1;latency=edges;
            while(grant!==1) @(negedge clk);ready=0;
            if(edges-latency!=6) $fatal(1,"grant delay");
            if($test$plusargs("grant_only")) begin
                $display("PASS qualified to grant, cycles=%0d",edges-base);
                $finish;
            end
            for(i=0;i<n;i=i+1) begin
                if(!grant || !reset_n || !clk_en || !ldo_en) $fatal(1,"missing grant");
                task_done=1;@(negedge clk);task_done=0;
                if(grant || !pending[0]) $fatal(1,"failed to retire");
                if(i+1<n) begin
                    repeat(4) begin
                        if(!ldo_en || grant) $fatal(1,"invalid gap");
                        @(negedge clk);
                    end
                end
            end
            if(ldo_en) $fatal(1,"rail not released");
        end
        $display("PASS sessions=32 quota=%0d cycles=%0d qualified_to_grant_cycles=6",n,edges-base);
        if($test$plusargs("vcd")) $finish;
        send(3,3);while(armed!==1) @(negedge clk);ready=1;while(grant!==1) @(negedge clk);
        task_done=1;@(negedge clk);task_done=0;brownout=1;#1;
        if(grant || ldo_en || pending!==1) $fatal(1,"brownout lost state");
        @(negedge clk);brownout=0;while(grant!==1) @(negedge clk);
        send(5,0);
        if(task_id!==3 || !grant) $fatal(1,"overwrite");
        task_done=1;@(negedge clk);task_done=0;
        if(grant || ldo_en) $fatal(1,"stale quota");
        while(grant!==1) @(negedge clk);if(task_id!==5) $fatal(1,"missed update");
        $display("PASS retry and replacement");
        $finish;
    end
endmodule
