// Host-side adapter for a read-only 8 + 6 descriptor ring. The host reads
// descriptor at address cursor, holds the address through retirement, and
// atomically persists next_cursor on the same rising edge that samples write.
// The host supplies the last durable cursor before releasing reset. Loss
// before that edge permits replay of the job and its external effects.
module page_cursor (
    input  wire [3:0]  cursor,
    input  wire [2:0]  slot,
    input  wire [23:0] descriptor,
    input  wire        retire,
    output wire        valid,
    output wire [23:0] fram_row,
    output wire        write,
    output wire [3:0]  next_cursor
);
    // Cursor bit 3 selects the page. Match only its head, including after
    // a cold restart at slot 0 or the 13 -> 0 wrap through empty slots 6/7.
    assign valid = cursor < 4'd14 && slot == cursor[2:0] &&
                   descriptor[3] && !descriptor[2];
    // Force FIFO, one-shot semantics regardless of the source policy bits.
    assign fram_row = valid ? {descriptor[23:16], 2'b00, descriptor[13:0]} : 24'd0;
    assign write = valid && retire;
    assign next_cursor = !write ? cursor : cursor == 4'd13 ? 4'd0 : cursor + 4'd1;
endmodule
