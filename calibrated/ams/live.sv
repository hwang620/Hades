// One shared edge for the descriptor controller and the application ROM.
module live(
    input wire cal_req,output wire cal_busy,cal_valid,cal_error,output wire [8:0] dac,
    input wire clk, rst_n, enable, brownout, ready, serial_valid, serial_start, serial_bit,
    input wire [3:0] present,
`ifdef AMS_MATCH
    input wire match_window, coupled, focus,
    input wire [3:0] above_floor,
    input wire [3:0] rail_capable,
`endif
    input wire [15:0] below, inside_window, preferred, bank_less,
    output wire [15:0] route, result, power_uw,
    output wire [5:0] vref_code,
    output wire [3:0] task_id,
    output wire [7:0] pending,
    output wire changing, accepted, malformed, ldo_en, clk_en, reset_n, grant, armed, task_done, wr
);
    wire [3:0] bootstrap;
    wire backup_ok=1, writing;
    wire [13:0] addr;
    wire [15:0] read_data=addr==14'hc8 ? {12'b0,task_id} : 0;
    assign task_done=writing && addr==14'hc9;

    substrate #(.FAST(1),.PULSE(1),.STARTUP(48),.PER_TASK(1)) dut(.*);
    mcu cpu(.active(reset_n && clk_en),.irq(14'd0),.*);
    assign wr=!cpu.dmem_cen && cpu.ram_we_n!=3;
endmodule
