"""Check the task word streams, model load and sliding peak power."""
from binascii import crc32
from cmath import exp
from hashlib import sha1
from itertools import accumulate, groupby
from math import isqrt, pi
import struct

TASKS = "Bitcnt CRC32 Math QSort Dijk Pat AES SHA FFT Search JPEG GSM ConvTile SensePipe".split()


def vectors():
    x, words = 0x1234, []
    for _ in range(32):
        x ^= (x << 7) & 0xffff
        x ^= x >> 9
        x ^= (x << 8) & 0xffff
        words.append(x)
    yield [sum(x.bit_count() for x in words)]
    yield list(struct.unpack(">2H", crc32(b"123456789").to_bytes(4, "big")))
    yield [isqrt(x) for x in words]
    yield sorted(words)
    yield [0, 3, 1, 7, 6, 7, 8, 11]  # shortest-path costs from vertex 0
    yield [3, 4, 2, 7, 1, 5, 6, 1]  # routes in query order
    yield list(bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a"))  # FIPS 197
    yield list(struct.unpack(">10H", sha1(b"abc").digest()))
    # Floating-point direct DFT of the same signal, independent of the butterflies.
    signal = [(i*113 % 512) - 256 for i in range(16)]
    spectrum = [sum(x*exp(-2j*pi*k*i/16) for i, x in enumerate(signal)) for k in range(16)]
    yield [round(y) for x in spectrum for y in (x.real, x.imag)]
    text = "solarenergyandthermalenergysharetheenergystore"
    yield [i for i in range(len(text)) if text.startswith("energy", i)]
    # Quantized coefficients of the Q12 two-pass transform in signal.c.
    yield [-3,-1,-14,1,-3,-1,0,0, -1,-4,-5,3,0,-1,0,1,
           -6,-2,-13,0,0,1,0,-1, -4,-11,-2,7,-2,0,-1,0,
           0,2,7,-1,-1,0,0,0, -1,0,-1,0,-1,0,0,1,
           -1,-1,0,-1,0,1,-1,1, 1,0,0,0,1,-1,-1,0]
    yield [1, 40, 0, 2, 4, 6, 0, 2, 5, 6, 0, 2, 5, 7, 1]  # grid, peak, 13 pulses

    pixels = [(i * 17 + 11) % 31 - 15 for i in range(36)]
    conv = []
    for r in range(4):
        for c in range(4):
            i = 6 * r + c
            conv.append(max(0, sum(m * (pixels[i+j] - pixels[i+j+2])
                                   for j, m in ((0, 1), (6, 2), (12, 1)))))
        conv.append(r + 1)
    yield conv
    values = [((i * 37 + 9) % 101 - 50)**2 for i in range(32)]
    f = [sum(values[i:i+8]) // 8 for i in range(0, 32, 8)]
    sense = [v for pair in zip(f, [1, 3, 7, 15]) for v in pair]
    yield sense + [int(f[0] + f[3] > f[1] + f[2])]


def check(log, save):
    expected = list(vectors())
    profiles, summary = [], []
    samples, words, signature = [], [], 0
    for line in log:
        if line.startswith("POWER "):
            samples.append(int(line[6:]))
        elif line.startswith("OUT "):
            word = int(line.split()[1], 16)
            signature = (((signature << 5) & 0xffff) | (signature >> 11)) ^ word
            words.append(word)
        elif line.startswith("DONE "):
            _, task, cycles, total, peak, result = line.split()
            index = len(profiles)
            name = TASKS[index]
            tolerance = 2 if name == "FFT" else 0
            for actual, reference in zip(words, expected[index], strict=True):
                assert abs((actual - reference + 32768) % 65536 - 32768) <= tolerance, name
            assert signature == int(result, 16) and int(task) == index + 1
            n, power, maximum = len(samples), sum(samples), max(samples)
            assert (n, power, maximum) == tuple(map(int, (cycles, total, peak)))
            assert min(samples) > 0
            runs = [(len(list(group)), p) for p, group in groupby(samples)]
            save(f"waves/{name}.csv", "cycles uW", runs)
            prefix = list(accumulate(samples, initial=0))
            peaks = [max(b-a for a, b in zip(prefix, prefix[k:])) / k for k in (8, 32, 128)]
            core = power / 8_000_000
            energy = f"{core + .25:.9f}"
            profiles.append((task, name, cycles, energy, peak, result))
            summary.append((name, n, len(runs), f"{power/n:.9f}", maximum, *peaks,
                            samples.count(maximum), f"{core:.9f}", .25, energy, result))
            samples, words, signature = [], [], 0
    assert len(profiles) == len(TASKS) == len(expected) and not samples and not words
    save("profiles.csv", "id name cycles energy_uJ peak_uW result", profiles, "\r\n")
    save("waves/summary.csv", "task cycles runs mean_uW peak_uW peak8_uW peak32_uW "
         "peak128_uW peak_cycles core_uJ startup_uJ energy_uJ result", summary, "\r\n")
    print(f"PASS {len(TASKS)} task outputs and waveforms, {sum(r[1] for r in summary)} cycles")
