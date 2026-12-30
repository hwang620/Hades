// Lockstep gate-level core, with the same ROM/RAM and MMIO responses.
wire [13:0] gate_pc, gate_io;
wire [11:0] gate_addr;
wire [1:0] gate_we, gate_per_we;
wire [15:0] gate_data, gate_result;
wire gate_pmem, gate_dmem, gate_per;
mapped_core shadow (
    .dco_clk(clk & run), .reset_n(active), .cpu_en(1'b1), .lfxt_clk(1'b0),
    .pmem_addr(gate_pc), .pmem_cen(gate_pmem), .pmem_dout(inst),
    .dmem_cen(gate_dmem), .dmem_addr(gate_addr), .dmem_wen(gate_we),
    .dmem_din(gate_data), .dmem_dout(ram_out),
    .per_en(gate_per), .per_addr(gate_io), .per_we(gate_per_we),
    .per_din(gate_result), .per_dout(read_data),
    .irq(irq), .nmi(1'b0), .wkup(1'b0),
    .dbg_en(1'b0), .dbg_uart_rxd(1'b1), .dbg_i2c_scl(1'b1),
    .dbg_i2c_sda_in(1'b1), .dbg_i2c_addr(7'b0), .dbg_i2c_broadcast(7'b0),
    .dma_en(1'b0), .dma_addr(15'b0), .dma_din(16'b0), .dma_we(2'b0),
    .dma_wkup(1'b0), .dma_priority(1'b0), .scan_enable(1'b0), .scan_mode(1'b0)
);
integer edges=0;
string dump_path;
initial begin
    if (!$value$plusargs("dump=%s",dump_path)) $fatal(1,"missing dump file");
    if ($test$plusargs("sleep")) begin
        wait(core.cpuoff && core.gie && core.e_state==4'hd);
        repeat (8) @(negedge clk);
    end
    $dumpfile(dump_path);
    $dumpvars(0,shadow);
end
always @(posedge clk) if (active) begin
    if (!puc_rst && ({pmem_cen,dmem_cen,per_en} !== {gate_pmem,gate_dmem,gate_per} ||
        (!pmem_cen && pc!==gate_pc) ||
        (!dmem_cen && ({ram_addr,ram_we_n}!=={gate_addr,gate_we} ||
          (!ram_we_n[0] && ram_in[7:0]!==gate_data[7:0]) ||
          (!ram_we_n[1] && ram_in[15:8]!==gate_data[15:8]))) ||
        (per_en && ({addr,we}!=={gate_io,gate_per_we} || (writing && result!==gate_result)))))
        $fatal(1,"gate bus mismatch at %d",edges);
    $display("STATE %0d %0d %0d %0d %0d",edges,power_uw,!pmem_cen,!dmem_cen,!dmem_cen && ram_we_n!=3);
    edges=edges+1;
end
