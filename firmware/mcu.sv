// Synchronous openMSP430 memory and the Hades task mailbox.
module mcu (
    input wire clk, active,
    input wire [13:0] irq,
    input wire [15:0] read_data,
    output wire [13:0] addr,
    output wire writing,
    output wire [15:0] result,
    output wire [15:0] power_uw
);
    localparam PW = 14, DW = 12;
    localparam IMAGE = "build/firmware/firmware.hex";
    reg [15:0] rom [0:(1<<PW)-1];
    string rom_path;
    initial begin
        if (!$value$plusargs("rom=%s", rom_path)) rom_path = IMAGE;
        $readmemh(rom_path, rom);
    end
    reg [15:0] inst;
    wire mclk, pmem_cen, dmem_cen, per_en, puc_rst;
    wire [PW-1:0] pc;
    wire [DW-1:0] ram_addr;
    reg [15:0] ram [0:(1<<DW)-1];
    reg [15:0] ram_out = 0;
    wire [15:0] ram_in;
    wire [1:0] ram_we_n;
    wire [1:0] we;
    assign writing = per_en && (&we);
    always @(posedge mclk) begin
        if (!pmem_cen) inst <= rom[pc];
        if (!dmem_cen) begin
            ram_out <= ram[ram_addr];
            if (!ram_we_n[0]) ram[ram_addr][7:0] <= ram_in[7:0];
            if (!ram_we_n[1]) ram[ram_addr][15:8] <= ram_in[15:8];
        end
    end

    // Latch the clock enable in the low phase to avoid an extra launch edge.
    reg run = 0;
    always @(negedge clk) run <= active;
    openMSP430 core (
        .dco_clk(clk & run), .reset_n(active), .cpu_en(1'b1),
        .mclk(mclk), .puc_rst(puc_rst), .lfxt_clk(1'b0),
        .pmem_addr(pc), .pmem_cen(pmem_cen), .pmem_dout(inst),
        .dmem_cen(dmem_cen), .dmem_addr(ram_addr), .dmem_wen(ram_we_n),
        .dmem_din(ram_in), .dmem_dout(ram_out),
        .per_en(per_en), .per_addr(addr), .per_we(we),
        .per_din(result), .per_dout(read_data),
        .irq(irq), .nmi(1'b0), .wkup(1'b0),
        .dbg_en(1'b0), .dbg_uart_rxd(1'b1), .dbg_i2c_scl(1'b1),
        .dbg_i2c_sda_in(1'b1), .dbg_i2c_addr(7'b0), .dbg_i2c_broadcast(7'b0),
        .dma_en(1'b0), .dma_addr(15'b0), .dma_din(16'b0), .dma_we(2'b0),
        .dma_wkup(1'b0), .dma_priority(1'b0), .scan_enable(1'b0), .scan_mode(1'b0)
    );

    // Baseline uW codes. The gate-level replay uses these as state IDs only.
    assign power_uw = !active ? 0 : puc_rst ? 2000 : per_en ? 7800 :
                      !dmem_cen ? 6800 :
                      core.e_state == 4'hb ? 7200 : core.decode_noirq ? 5500 :
                      !pmem_cen ? 4300 : 2500;
`ifdef POWER_PROBE
    `include "firmware/power_probe.svh"
`endif
endmodule
