// Independent zero-delay simulation models for the cells in controller.v.
// Pin names follow the routed netlist. No timing, X propagation tables or
// power behavior. 'make gates-liberty' repeats this test with the PDK.
`define CELL(name) gf180mcu_fd_sc_mcu7t5v0__``name

module `CELL(and3_1)(input A1,A2,A3, output Z);
    assign Z = A1 & A2 & A3;
endmodule
module `CELL(aoi21_1)(input A1,A2,B, output ZN);
    assign ZN = ~((A1 & A2) | B);
endmodule
module `CELL(oai21_1)(input A1,A2,B, output ZN);
    assign ZN = ~((A1 | A2) & B);
endmodule
module `CELL(buf_1)(input I, output Z);
    assign Z = I;
endmodule
module `CELL(clkinv_1)(input I, output ZN);
    assign ZN = ~I;
endmodule
module `CELL(dffrnq_1)(input CLK,D,RN, output reg Q);
    always @(posedge CLK or negedge RN)
        if (!RN) Q <= 0;
        else Q <= D;
endmodule
module `CELL(icgtp_1)(input CLK,E,TE, output Q);
    reg en;
    always @* if (!CLK) en <= E | TE;
    assign Q = en & CLK;
endmodule
module `CELL(nand2_1)(input A1,A2, output ZN);
    assign ZN = ~(A1 & A2);
endmodule
module `CELL(nand3_1)(input A1,A2,A3, output ZN);
    assign ZN = ~(A1 & A2 & A3);
endmodule
module `CELL(nor2_1)(input A1,A2, output ZN);
    assign ZN = ~(A1 | A2);
endmodule
module `CELL(nor3_1)(input A1,A2,A3, output ZN);
    assign ZN = ~(A1 | A2 | A3);
endmodule
module `CELL(nor4_1)(input A1,A2,A3,A4, output ZN);
    assign ZN = ~(A1 | A2 | A3 | A4);
endmodule
module `CELL(tiel)(output ZN);
    assign ZN = 1'b0;
endmodule
module `CELL(xnor2_1)(input A1,A2, output ZN);
    assign ZN = ~(A1 ^ A2);
endmodule
module `CELL(xor2_1)(input A1,A2, output Z);
    assign Z = A1 ^ A2;
endmodule
`undef CELL
