module serial (armed,
    brownout,
    clk,
    ctrl_ready,
    grant,
    program_busy,
    ready,
    retire,
    rst_n,
    task_done,
    fram_row,
    profile_id,
    slot,
    task_id,
    vref_code,
    VSS,
    VDD);
 output armed;
 input brownout;
 input clk;
 input ctrl_ready;
 output grant;
 input program_busy;
 input ready;
 output retire;
 input rst_n;
 input task_done;
 input [23:0] fram_row;
 output [3:0] profile_id;
 output [2:0] slot;
 output [3:0] task_id;
 output [5:0] vref_code;
 inout VSS;
 inout VDD;

 wire _00_;
 wire _01_;
 wire _02_;
 wire _03_;
 wire _04_;
 wire _05_;
 wire _06_;
 wire _07_;
 wire _08_;
 wire _09_;
 wire _10_;
 wire _11_;
 wire _12_;
 wire _13_;
 wire _14_;
 wire _15_;
 wire _16_;
 wire _17_;
 wire _18_;
 wire _19_;
 wire _20_;
 wire _21_;
 wire _22_;
 wire _23_;
 wire _24_;
 wire _73_;
 wire owned;
 wire settled;
 wire supply_ok;

 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _25_ (.I(slot[0]),
    .ZN(_02_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _26_ (.I(fram_row[2]),
    .ZN(_06_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _27_ (.I(brownout),
    .ZN(_07_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _28_ (.I(owned),
    .ZN(_08_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _29_ (.I(program_busy),
    .ZN(_09_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _30_ (.I(fram_row[14]),
    .ZN(_10_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _31_ (.I(ready),
    .ZN(_11_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _32_ (.I(rst_n),
    .ZN(_12_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _33_ (.I(ctrl_ready),
    .ZN(_13_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _34_ (.A1(brownout),
    .A2(_12_),
    .ZN(supply_ok));
 gf180mcu_fd_sc_mcu7t5v0__nor3_1 _35_ (.A1(brownout),
    .A2(_08_),
    .A3(_12_),
    .ZN(grant));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _36_ (.A1(_07_),
    .A2(rst_n),
    .A3(settled),
    .ZN(_14_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _37_ (.A1(_06_),
    .A2(fram_row[3]),
    .ZN(_15_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _38_ (.A1(owned),
    .A2(program_busy),
    .ZN(_16_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _39_ (.A1(_06_),
    .A2(fram_row[3]),
    .A3(_16_),
    .ZN(_17_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _40_ (.A1(_14_),
    .A2(_17_),
    .ZN(armed));
 gf180mcu_fd_sc_mcu7t5v0__and3_1 _41_ (.A1(_10_),
    .A2(task_done),
    .A3(grant),
    .Z(retire));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _42_ (.I(retire),
    .ZN(_18_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _43_ (.A1(_11_),
    .A2(fram_row[15]),
    .ZN(_19_));
 gf180mcu_fd_sc_mcu7t5v0__nor4_1 _44_ (.A1(_13_),
    .A2(_14_),
    .A3(_17_),
    .A4(_19_),
    .ZN(_20_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _45_ (.A1(_15_),
    .A2(_20_),
    .B(_16_),
    .ZN(_21_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _46_ (.A1(_18_),
    .A2(_21_),
    .B(brownout),
    .ZN(_05_));
 gf180mcu_fd_sc_mcu7t5v0__and3_1 _47_ (.A1(_09_),
    .A2(_18_),
    .A3(_21_),
    .Z(_01_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _48_ (.A1(ready),
    .A2(ctrl_ready),
    .A3(armed),
    .ZN(_22_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _49_ (.A1(_08_),
    .A2(_22_),
    .B(task_done),
    .ZN(_00_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _50_ (.A1(slot[0]),
    .A2(slot[1]),
    .ZN(_23_));
 gf180mcu_fd_sc_mcu7t5v0__xor2_1 _51_ (.A1(slot[0]),
    .A2(slot[1]),
    .Z(_03_));
 gf180mcu_fd_sc_mcu7t5v0__xnor2_1 _52_ (.A1(slot[2]),
    .A2(_23_),
    .ZN(_04_));
 gf180mcu_fd_sc_mcu7t5v0__icgtp_1 _53_ (.CLK(clk),
    .E(_05_),
    .TE(_73_),
    .Q(_24_));
 gf180mcu_fd_sc_mcu7t5v0__dffrnq_1 _54_ (.D(_02_),
    .RN(rst_n),
    .CLK(_24_),
    .Q(slot[0]));
 gf180mcu_fd_sc_mcu7t5v0__dffrnq_1 _55_ (.D(_03_),
    .RN(rst_n),
    .CLK(_24_),
    .Q(slot[1]));
 gf180mcu_fd_sc_mcu7t5v0__dffrnq_1 _56_ (.D(_04_),
    .RN(rst_n),
    .CLK(_24_),
    .Q(slot[2]));
 gf180mcu_fd_sc_mcu7t5v0__dffrnq_1 _57_ (.D(_00_),
    .RN(supply_ok),
    .CLK(clk),
    .Q(owned));
 gf180mcu_fd_sc_mcu7t5v0__dffrnq_1 _58_ (.D(_01_),
    .RN(supply_ok),
    .CLK(clk),
    .Q(settled));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _59_ (.I(fram_row[10]),
    .Z(profile_id[0]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _60_ (.I(fram_row[11]),
    .Z(profile_id[1]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _61_ (.I(fram_row[12]),
    .Z(profile_id[2]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _62_ (.I(fram_row[13]),
    .Z(profile_id[3]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _63_ (.I(fram_row[20]),
    .Z(task_id[0]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _64_ (.I(fram_row[21]),
    .Z(task_id[1]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _65_ (.I(fram_row[22]),
    .Z(task_id[2]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _66_ (.I(fram_row[23]),
    .Z(task_id[3]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _67_ (.I(fram_row[4]),
    .Z(vref_code[0]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _68_ (.I(fram_row[5]),
    .Z(vref_code[1]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _69_ (.I(fram_row[6]),
    .Z(vref_code[2]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _70_ (.I(fram_row[7]),
    .Z(vref_code[3]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _71_ (.I(fram_row[8]),
    .Z(vref_code[4]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _72_ (.I(fram_row[9]),
    .Z(vref_code[5]));
 gf180mcu_fd_sc_mcu7t5v0__tiel _74_ (.ZN(_73_));
endmodule
