`timescale 1ns/1ps
// 8 MHz. Energy in uJ, power in uW. Each storage bank is isolated by
// an ideal converter and supplies a fraction of the applied load.
module closed_tb;
    reg clk=0,rst_n=1,brownout=0,backup_ok,enable=0,ready=0;
    reg serial_start=0,serial_valid=0,serial_bit=0;
    reg [3:0] present=15;
    reg [15:0] below=0,inside_window=0,preferred=0;
    wire [15:0] route;
    wire [3:0] bootstrap,task_id;
    wire [5:0] vref_code;
    wire [7:0] pending;
    wire changing,accepted,malformed,ldo_en,clk_en,reset_n,grant,armed;
    wire [13:0] addr;
    wire [15:0] read_data = addr==14'hc8 ? {12'b0,task_id} : 0;
    wire [15:0] result,power_uw;
    wire writing;
    wire task_done=writing && addr==14'hc9;
`ifdef FAST_PORT
`ifdef PULSE_PORT
`ifdef STAGED
    reg [15:0] bank_less=0;
`ifdef BANK_POST
    wire VDD,VSS;
    routed dut(.*);
`else
    substrate #(.FAST(1),.PULSE(1),.STARTUP(48),.PER_TASK(1)) dut(.*);
`endif
`else
    substrate #(.FAST(1),.PULSE(1)) dut(.*);
`endif
`else
    substrate #(.FAST(1)) dut(.*);
`endif
`else
    substrate dut(.*);
`endif
    mcu cpu(.active(reset_n && clk_en),.irq(14'd0),.*);
    always #62.5 clk=~clk;
    reg switched;
    real energy[0:3], v[0:3], drop[0:723], usable[0:3], cutoff[0:3];
    real backup=0, total, signal_drop, load, harvested, spent=0, added=0, initial_sum=0;
    integer i,j,k,fd,n,idx,id,cycles,completed=0,waits=0,remaps=0;
    integer tap, count, sigval;
    integer expected[1:12],code[1:12];
    reg [15:0] signature[1:12];
    reg prev_power=0,prev_run=0;
    reg [11:0] seen=0;
    reg [31:0] frame;
    integer batch=0, quota=0, group_tap=0, sessions=0, gaps=0;
    localparam real C=11.75, VMIN=1.66, MAX_E=0.5*C*3.3*3.3;
    // Probe the first actual task fetch in the pinned firmware image.
    // The low 14 PC bits index 16-bit words relative to 0x8000.
    integer fetch_addr, issued, qualified, captured;
    reg probing=0;
    always @(posedge clk) begin
        if (armed && ready) qualified=$time;
        probing<=grant;
        if (grant && !probing) begin
            issued=$time;
            captured=0;
        end
        if ($test$plusargs("probe") && grant && !captured && !cpu.puc_rst &&
            !cpu.pmem_cen && {1'b1,cpu.pc,1'b0}==fetch_addr[15:0]) begin
            captured=1;
            $display("FETCH task=%0d ready_to_kernel_ns=%0d grant_to_kernel_ns=%0d",
                     task_id,$time-qualified,$time-issued+125);
        end
    end
    // Sample the CPU power and mailbox on the same edge as the controller.
    always @(posedge clk) if (rst_n) begin
        load=0;
        if (^{ldo_en,grant,pending}===1'bx || (ldo_en && ^{task_id,vref_code}===1'bx))
            $fatal(1,"unknown power, queue or launch state");
        if (ldo_en && !prev_power) begin
`ifdef STAGED
            load=`HEADER_UJ;
`else
            load=.25;
`endif
            sessions=sessions+1;
        end
        if (batch!=0 && completed>0 && ldo_en && !grant) begin
            gaps=gaps+1; load=load+0.0039/4;
        end
        if (grant) begin
            if (!prev_run) cycles=0;
            cycles=cycles+1;
            if (^power_uw===1'bx || task_id<1 || task_id>12)
                $fatal(1,"invalid id=%d cycle=%d power=%d rst=%b",task_id,cycles,power_uw,cpu.puc_rst);
            load=load+power_uw/8000000.0;
            if (cycles>expected[task_id]) $fatal(1,"timeout on %d",task_id);
            if (task_done) begin
                if (cycles!=expected[task_id] || result!==signature[task_id] || (batch==0 && seen[task_id-1]) || (batch!=0 && batch!=task_id))
                    $fatal(1,"bad task %d cycles=%d result=%h",task_id,cycles,result);
                seen[task_id-1]=1;
                completed=completed+1;
            end
        end
        if (armed && !ready) waits=waits+1;
        if (changing && backup_ok) remaps=remaps+1;
        prev_power=ldo_en;
        prev_run=grant;
        if (load>0) begin
            if (total<load) $fatal(1,"admitted task ran out of energy");
            for(i=0;i<4;i=i+1) energy[i]=energy[i]-load*usable[i]/total;
            spent=spent+load;
        end
    end

    // Synthetic independent source windows and power. Harvest is cut off
    // during each execution, so a launch cannot rely on future input.
    always @(negedge clk) if (rst_n) begin
        if (|bootstrap) backup=backup+0.00025;
        backup_ok=backup>=0.01;
        present=ldo_en ? 0 : 15;
        total=0;signal_drop=0;
        for (j=0;j<4;j=j+1) begin
            for(k=0;k<4;k=k+1) if(route[4*k+j] && present[k]) begin
                harvested=(1800.0+200*k)/8000000.0;
                if(energy[j]+harvested>MAX_E) harvested=MAX_E-energy[j];
                energy[j]=energy[j]+harvested;
                added=added+harvested;
            end
            v[j]=$sqrt(2*energy[j]/C);
            usable[j]=energy[j]-0.5*C*cutoff[j]*cutoff[j];
            if(usable[j]<0) usable[j]=0;
            total=total+usable[j];
            idx=$rtoi((v[j]-1.5)*100);
            if(idx<0 || idx>180) $fatal(1,"sensor outside calibration domain");
            signal_drop=signal_drop+drop[4*idx+j];
            if (idx<180)
`ifdef STAGED
                signal_drop=signal_drop+((v[j]*100)**2-(150+idx)**2)/(301+2*idx)
                             *(drop[4*idx+4+j]-drop[4*idx+j]);
`else
                signal_drop=signal_drop+((v[j]-1.5)*100-idx)*(drop[4*idx+4+j]-drop[4*idx+j]);
`endif
            for(k=0;k<4;k=k+1) begin
                below[4*k+j]=v[j]<1.65+0.02*k;
                inside_window[4*k+j]=!below[4*k+j] && v[j]<3.29;
                preferred[4*k+j]=v[j]>1.75+0.05*k && v[j]<2.1+0.05*k;
            end
        end
`ifdef STAGED
        for(j=0;j<4;j=j+1) for(k=0;k<4;k=k+1)
            bank_less[4*j+k]=v[k]+0.20<v[j];
`endif
        // External refresh blanks the comparator for the first 36 us of 2 ms.
        ready=backup_ok && (!switched || ($time%2000000)>=36000)
              && signal_drop>=0.00125*vref_code;
    end

    // Exercise loss of the MCU supply with the always-on table retained.
    reg interrupted=0;
    initial if ($test$plusargs("interrupt")) begin
        wait(grant);
        repeat(100) @(negedge clk);
        #1; brownout=1;
        #2;
        if(grant!==0 || ldo_en!==0 || reset_n!==0 || pending==0)
            $fatal(1,"brownout did not preserve pending work");
        repeat(8) @(negedge clk);
        #1; brownout=0;interrupted=1;
    end
    initial begin #100000000; $fatal(1,"closed loop timeout"); end
    initial begin
        if ($test$plusargs("probe") && !$value$plusargs("address=%h",fetch_addr))
            $fatal(1,"need the kernel address");
        switched=$test$plusargs("switched");
`ifdef PULSE_PORT
        fd=$fopen("build/firmware/pulse_cutoff.txt","r");
        for(n=0;n<4;n=n+1)
            if ($fscanf(fd,"%f",cutoff[n])!=1 || cutoff[n]<1.56 || cutoff[n]>VMIN)
                $fatal(1,"invalid branch cutoff");
        $fclose(fd);
        fd=$fopen("build/pulse/sc_branches.txt","r");
`elsif FAST_PORT
        for(n=0;n<4;n=n+1) cutoff[n]=VMIN;
        fd=$fopen("build/fast/sc_branches.txt","r");
`else
        for(n=0;n<4;n=n+1) cutoff[n]=VMIN;
        if (switched) fd=$fopen("build/route/sc_branches.txt","r");
        else fd=$fopen("build/analog/branches.txt","r");
`endif
        for(n=0;n<724;n=n+1)
            if ($fscanf(fd,"%f",drop[n])!=1) $fatal(1,"missing sensor data");
        $fclose(fd);
`ifdef STAGED
        fd=$fopen("build/firmware/staged.txt","r");
`elsif PULSE_PORT
        fd=$fopen("build/firmware/pulse.txt","r");
`elsif FAST_PORT
        fd=$fopen("build/firmware/fast.txt","r");
`else
        if (switched) fd=$fopen("build/firmware/switched.txt","r");
        else fd=$fopen("build/firmware/closed.txt","r");
`endif
        for(n=1;n<=12;n=n+1) begin
            if ($fscanf(fd,"%d %d %d %h",id,tap,count,sigval)!=4 || id!=n)
                $fatal(1,"bad profile");
            code[n]=tap;expected[n]=count;signature[n]=sigval;
        end
        $fclose(fd);
        for(n=0;n<4;n=n+1) begin
            energy[n]=0.5*C*(1.55+0.02*n)*(1.55+0.02*n);
            initial_sum=initial_sum+energy[n];
        end
        #1;backup_ok=0;rst_n=0;#500;rst_n=1;
        wait(backup_ok);
        if ($value$plusargs("batch=%d",batch)) begin
            if (!$value$plusargs("quota=%d",quota) || !$value$plusargs("tap=%d",group_tap))
                $fatal(1,"incomplete batch");
            frame={3'd0,1'b1,batch[3:0],4'd2,8'd8,1'b1,group_tap[5:0],5'd0}
                  | ((quota-1)<<1);
            for(id=31;id>=0;id=id-1) begin
                @(negedge clk);serial_valid=1;serial_start=id==31;serial_bit=frame[id];
            end
            @(negedge clk);serial_valid=0;enable=1;
            wait(completed==quota); #1;
            if(ldo_en || grant || sessions!=1 || gaps!=4*(quota-1))
                $fatal(1,"incorrect burst boundary");
            total=initial_sum+added-spent;
            for(n=0;n<4;n=n+1) total=total-energy[n];
            if(total>1e-6 || total< -1e-6) $fatal(1,"energy residual %f",total);
            $display("PASS task=%0d jobs=%0d gap_cycles=%0d energy_uJ=%f",batch,quota,gaps,spent);
            $finish;
        end
        for(n=1;n<=12;n=n+1) begin
            frame={n[2:0],1'b1,n[3:0],4'd1,n[7:0],1'b0,code[n][5:0],5'd0};
            for(id=31;id>=0;id=id-1) begin
                @(negedge clk);serial_valid=1;serial_start=id==31;serial_bit=frame[id];
            end
            @(negedge clk);serial_valid=0;serial_start=0;
            if(!accepted) $fatal(1,"descriptor rejected");
            if(n==6 || n==12) begin
                enable=1;
                wait(pending==0);enable=0;
            end
        end
        #1;
        if ($test$plusargs("interrupt") && !interrupted) $fatal(1,"missing interruption");
        if(seen!==12'hfff || !waits || !remaps || completed!=12) $fatal(1,"missing coverage");
        total=initial_sum+added-spent;
        for(n=0;n<4;n=n+1) total=total-energy[n];
        if(total>1e-6 || total< -1e-6) $fatal(1,"energy residual %f",total);
        $display("PASS live openMSP430: jobs=%0d waiting_cycles=%0d remap_cycles=%0d load=%f uJ",completed,waits,remaps,spent);
        $finish;
    end
endmodule
