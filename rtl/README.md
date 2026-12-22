# Four-bank controller

[substrate.sv](substrate.sv) connects the input switch sequencer to the task
table. Run `make bank-test` from the repository root. The [four-bank
layout](../physical/pulse/) uses the settings in [banks.mk](../physical/banks.mk).

## Task descriptor

Send the most significant bit first. Assert `serial_start` with the first
valid bit. Each rising edge with `serial_valid` shifts one bit.
The last bit triggers `accepted` or `malformed`.

| Bits | Field |
| --- | --- |
| 31–29 | Slot |
| 28 | Valid, clear to remove a task |
| 27–24 | Nonzero task ID |
| 23–20 | Priority |
| 19–12 | Urgency |
| 11 | Repeat |
| 10–5 | Reference code |
| 4–1 | Reserved for per-task admission, write zero |
| 0 | Reserved, write zero |

Higher priority wins, followed by urgency. Equal ranks rotate on completion.
Each invocation requires a fresh grant. Pending tasks survive MCU brownouts.
