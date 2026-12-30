// Hold the four inputs at the calibration level, with TRACK active.
// Compare each trial from above and below. A dead comparator cannot lock.
module trim #(parameter integer PHASE_CYCLES=768) (input wire clk, rst_n, start, rx, input wire [5:0] task_code,
 output wire [8:0] dac, output reg busy, valid, error);
 reg [8:0] candidate,bitmask,down,base;
 reg [9:0] timer;
 reg [1:0] phase;
 reg sync0,sync1;
 wire cal_clk;
 pulse_gate cg(clk,start || busy,cal_clk);
 wire [8:0] keep=sync1 ? candidate & ~bitmask : candidate;
 wire [8:0] trial=keep | (bitmask>>1);
 wire [9:0] middle={1'b0,down}+{1'b0,keep}+10'd1;
 wire [8:0] center=middle[9:1];
 wire [9:0] adjusted={1'b0,base}+10'd56;
 wire [9:0] target=adjusted-{4'b0,task_code};
 wire [8:0] run_code=adjusted<task_code ? 0 : target[9] ? 511 : target[8:0];
 assign dac=busy ? (phase[0] ? candidate : {9{!phase[1]}}) : run_code;

 always @(posedge cal_clk or negedge rst_n)
 if (!rst_n) begin
   candidate<=0;bitmask<=0;down<=0;base<=424;timer<=0;phase<=0;
   sync0<=0;sync1<=0;busy<=0;valid<=0;error<=0;
 end else begin
   sync0<=rx;sync1<=sync0;
   if (!busy && start) begin
     candidate<=256;bitmask<=256;timer<=PHASE_CYCLES-1;phase<=0;
     busy<=1;valid<=0;error<=0;
   end else if (busy) begin
     if (timer!=0) timer<=timer-1'b1;
     else begin
       timer<=PHASE_CYCLES-1;
       if (!phase[0]) begin
         if (sync1==phase[1]) begin busy<=0;error<=1;end
         else phase<=phase+1'b1;
       end else if (bitmask!=1) begin
         phase<=phase-1'b1;candidate<=trial;bitmask<=bitmask>>1;
       end else if (phase==1) begin
         down<=keep;phase<=2;bitmask<=256;candidate<=256;
       end else begin
         busy<=0;
         if (keep<down || down==0 || keep==511 || center<8) error<=1;
         else begin base<=center;valid<=1;end
       end
     end
   end
 end
endmodule
