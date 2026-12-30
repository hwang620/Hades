`timescale 1ns/1ps
// Compare every visible output with the ungated controller on the same pins.
module pulse_equiv_tb;
    reg clk=0,rst_n=1,brownout=0,backup_ok=1,enable=1,ready=1,task_done=0;
    reg serial_valid=0,serial_start=0,serial_bit=0;
    reg [3:0] present=15;
    reg [15:0] below=0,inside_window=16'hffff,preferred=16'h8421;
    wire [15:0] route[0:1];
    wire [3:0] bootstrap[0:1],task_id[0:1];
    wire [5:0] vref_code[0:1];
    wire [7:0] pending[0:1],status[0:1];
    wire [45:0] visible[0:1];
    // A third path is the routed gate netlist with the same stimuli.
`ifdef CHECK_ROUTED
    wire [15:0] gr;
    wire [3:0] gb,gi;
    wire [5:0] gc;
    wire [7:0] gp,gs;
    wire VDD,VSS;
    routed dut_g(.route(gr),.bootstrap(gb),.task_id(gi),.pending(gp),.vref_code(gc),
        .changing(gs[0]),.accepted(gs[1]),.malformed(gs[2]),.ldo_en(gs[3]),
        .clk_en(gs[4]),.reset_n(gs[5]),.grant(gs[6]),.armed(gs[7]),.*);
`endif
    genvar i;
    generate for (i=0;i<2;i=i+1) begin: path
        substrate #(.FAST(1),.PULSE(i)) dut(
            .route(route[i]),.bootstrap(bootstrap[i]),.task_id(task_id[i]),
            .pending(pending[i]),.vref_code(vref_code[i]),
            .changing(status[i][0]),.accepted(status[i][1]),.malformed(status[i][2]),
            .ldo_en(status[i][3]),.clk_en(status[i][4]),.reset_n(status[i][5]),
            .grant(status[i][6]),.armed(status[i][7]),.*);
        assign visible[i]={route[i],bootstrap[i],pending[i],task_id[i],vref_code[i],status[i]};
    end endgenerate
    integer seed=31273,cycles=0,edges=0,writes=0,cuts=0,k,j;
    reg [31:0] word;
    always #5 clk=~clk;
    task tick;
        begin
            @(negedge clk);
            if (visible[0]!==visible[1] || ^visible[1]===1'bx)
                $fatal(1,"cycle %0d ref=%h gated=%h",cycles,visible[0],visible[1]);
`ifdef CHECK_ROUTED
            if (visible[0]!=={gr,gb,gp,gi,gc,gs})
                $fatal(1,"cycle %0d ref=%h gates=%h",cycles,visible[0],{gr,gb,gp,gi,gc,gs});
`endif
            cycles=cycles+1;
            edges=edges+status[0][6];
            writes=writes+status[0][1];
        end
    endtask
    initial begin
        #1;rst_n=0;backup_ok=0;tick;rst_n=1;tick;backup_ok=1;
        for (k=0;k<128;k=k+1) begin
            enable=0;
            word={k[2:0],1'b1,4'h9,4'd3,k[7:0],1'b1,6'd26,5'd0};
            for(j=31;j>=0;j=j-1) begin
                serial_valid=1;serial_start=(j==31);serial_bit=word[j];tick;
            end
            enable=1;serial_valid=0;serial_start=0;task_done=0;
            while (!status[0][7]) tick;
            tick;
            if (!status[0][3] || status[0][6]) $fatal(1,"missed ramp");
            // Start a concurrent descriptor, change an input or cut MCU power
            // during each protected cycle, including the final count.
            repeat(k%5) tick;
            case (k%4)
                0: begin
                    brownout=1;#1;
                    if (status[1][6:3]!==0 || pending[1]==0) $fatal(1,"lost work");
                    tick;brownout=0;cuts=cuts+1;
                end
                1: begin
                    word[27:24]=4'd5;
                    for(j=31;j>=0;j=j-1) begin
                        serial_valid=1;serial_start=(j==31);serial_bit=word[j];tick;
                    end
                    serial_valid=0;serial_start=0;
                end
                2: begin present=$random(seed);preferred=$random(seed);tick;end
                3: begin enable=0;tick;enable=1;end
            endcase
            while(!status[0][6]) tick;
            task_done=1;tick;task_done=0;present=15;
            if (k%8==7) begin rst_n=0;tick;rst_n=1;end
        end
        if (writes!=160 || cuts!=32 || edges<128) $fatal(1,"missing coverage");
        // Hold a replacement one bit short. Complete it on the retire edge
        // or in each restart cycle. A committed replacement must not inherit
        // the old job's burst quota. A cut must discard the partial frame.
        for (k=0;k<10;k=k+1) begin
            rst_n=0;tick;rst_n=1;enable=1;ready=1;
            word={3'd0,1'b1,4'd2,4'd1,8'd0,1'b1,6'd22,4'd3,1'b0};
            for (j=31;j>=0;j=j-1) begin
                serial_valid=1;serial_start=(j==31);serial_bit=word[j];tick;
            end
            serial_valid=0;
            while (!status[0][6]) tick;
            word={3'd0,1'b1,4'd7,4'd1,8'd1,1'b0,6'd19,5'd0};
            for (j=31;j>0;j=j-1) begin
                serial_valid=1;serial_start=(j==31);serial_bit=word[j];tick;
            end
            serial_valid=0;serial_bit=0;
            for (j=0;j<=k%5;j=j+1) begin
                task_done=(j==0);
                serial_valid=(j==k%5);
                brownout=serial_valid && k>=5;
                tick;
                if (j<k%5 && (status[1][6] || !status[1][3]))
                    $fatal(1,"gap violated");
            end
            if (status[1][1] !== (k<5)) $fatal(1,"commit during restart");
            serial_valid=0;brownout=0;task_done=0;
            while (!status[0][6]) tick;
            if (k>0 && k<5) begin
                if (task_id[1]!==2) $fatal(1,"in-flight job changed");
                task_done=1;tick;task_done=0;
                if (status[1][3]) $fatal(1,"stale burst");
                while (!status[0][6]) tick;
            end
            if (task_id[1] !== (k<5 ? 4'd7 : 4'd2)) $fatal(1,"wrong next job");
        end
        $display("PASS PULSE equivalence cycles=%0d accepted=%0d cuts=%0d",cycles,writes,cuts);
        $finish;
    end
    initial begin #2000000; $fatal(1,"timeout");end
endmodule
