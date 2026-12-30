`timescale 1ns/1ps
module intake_tb;
    reg clk=0, rst_n=0, enable=1, pending=0;
    reg [11:0] weights=0;
    reg [15:0] feasible=0, under=0;
    reg [31:0] electrical=0;
    wire [15:0] route;
    wire changing, prechg_fb;
    intake dut (.*);

    // Independent two-pass reference. Finish a greedy in-window matching,
    // then search only free endpoints for under-voltage connections.
    function automatic [15:0] reference(input [15:0] previous);
        reg [3:0] sources, banks;
        reg [15:0] mask;
        integer pass, round, p, score, maximum, choice;
        begin
            reference=0; sources=0; banks=0;
            for (pass=0; pass<2; pass=pass+1) begin
                mask = pass==0 ? feasible : under;
                for (round=0; round<4; round=round+1) begin
                    maximum=-1; choice=-1;
                    for (p=0; p<16; p=p+1) begin
                        if (mask[p] && !sources[p/4] && !banks[p%4]) begin
                            score = pending ? 8*weights[3*(p%4)+:3] : 0;
                            if (pass==0)
                                score = score + 2*electrical[2*p+:2] + previous[p];
                            // Ascending scan resolves exact ties by pair index.
                            if (score>maximum) begin
                                maximum=score; choice=p;
                            end
                        end
                    end
                    if (choice>=0) begin
                        reference[choice]=1;
                        sources[choice/4]=1; banks[choice%4]=1;
                    end
                end
            end
        end
    endfunction

    task tick;
        begin #62.5; clk=1; #62.5; clk=0; end
    endtask
    integer changed=0;
    task exercise;
        reg [15:0] prev, want;
        integer n;
        begin
            #1;
            prev=route;
            want=reference(prev);
            if (feasible && (want & ~feasible)) changed=changed+1;
            if (prechg_fb!==(feasible==0))
                $fatal(1,"fallback status");
            for (n=1; n<=18; n=n+1) begin
                if (changing!==(prev!=want))
                    $fatal(1,"premature admission or extra transfer");
                tick;
                if (n<17 && (route!==prev))
                    $fatal(1,"partial control word");
                if (n==17 && (route!==(prev & want)))
                    $fatal(1,"break-before-make");
            end
            if (route!==want || changing)
                $fatal(1,"feasible %h under %h actual %h expected %h",
                       feasible,under,route,want);
        end
    endtask

    integer i, seed=5993, fd, fields, first, samples=0, transfers=0, resets=0;
    string file;
    reg [15:0] before_route, after_route;
    initial begin
        tick; rst_n=1;
        if ($value$plusargs("file=%s",file)) begin
            fd=$fopen(file,"r");
            if (!fd) $fatal(1,"missing route vectors");
            while (!$feof(fd)) begin
                fields=$fscanf(fd,"%d %b %h %h %h %h %h %h\n",first,pending,weights,
                              feasible,under,electrical,before_route,after_route);
                if (fields!=8) $fatal(1,"malformed route vector");
                if (first) begin
                    rst_n=0; tick; rst_n=1; resets=resets+1;
                end
                if (route!==before_route) $fatal(1,"route history at %0d",samples);
                exercise;
                if (route!==after_route) $fatal(1,"rank mismatch at %0d",samples);
                transfers=transfers+(before_route!=after_route);
                samples=samples+1;
            end
            $fclose(fd);
            $display("PASS %0d windows %0d rank vectors %0d remaps",resets,samples,transfers);
            $finish;
        end
        pending=1; weights=12'h116;
        // S0-B3 must win even against a higher-weight S0-B0 precharge.
        // B3 stays unavailable to S1. Only S1-B0 remains eligible.
        feasible=16'h0008; under=16'h0091; exercise;
        if (route!==16'h0018) $fatal(1,"cross-class mask");
        feasible=0; exercise;
        if (!prechg_fb) $fatal(1,"empty-window behavior");
        // Electrical and stay preferences cannot reorder precharge ties.
        pending=0; feasible=1; under=16'h0040; exercise;
        under=16'h0060; electrical=32'h3000; exercise;
        if (route!==16'h0021) $fatal(1,"precharge tie");
        pending=1; exercise;
        if (route!==16'h0041) $fatal(1,"precharge weight");
        for (i=0; i<1000; i=i+1) begin
            pending=$random(seed);
            weights=$random(seed);
            electrical=$random(seed);
            under=$random(seed);
            feasible=$random(seed);
            // Cover dense, sparse, overlapping and disjoint bitmaps.
            case (i%4)
                0: feasible=0;
                1: feasible=feasible & $random(seed) & $random(seed);
                2: under=under & ~feasible;
                3: feasible=feasible & $random(seed);
            endcase
            exercise;
        end
        if (changed<100) $fatal(1,"too few mixed routes");
        // Disconnect every source during the mandatory dead cycle.
        feasible=16'h8421; under=0;
        if (route===feasible) feasible=16'h1248;
        repeat (17) tick;
        feasible=0; tick;
        if (route!==0) $fatal(1,"closed absent source");
        $display("PASS FILL | 1000 random masks, %0d mixed routes, priority and dead time",changed);
        $finish;
    end
endmodule
