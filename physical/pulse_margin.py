"""Check the reduced comparator supply with the original asymmetric validation stimuli."""
from concurrent.futures import ThreadPoolExecutor
import csv
from physical import fast_validate as check
from physical.fast_sweep import out

if __name__=="__main__":
    check.base = check.base.replace("Vcore VDD18 0 1.8","Vcore VDD18 0 1.45")
    with (out/"trim_1.45.csv").open() as f:
        items=list(csv.DictReader(f))
    assert [(int(r["temp_C"]),int(r["code"])) for r in items]==[(t,c) for t in check.temps for c in check.codes]
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows=sum(pool.map(check.check,items),[])
    with (out/"margin_1.45.csv").open("w") as f:
        w=csv.DictWriter(f,fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)
    for temp in check.temps:
        subset=[r for r in rows if r["temp_C"]==temp]
        print(temp,len(subset),"early",sum(r["early"] for r in subset),"late",sum(r["late"] for r in subset))

    assert not any(r["early"] for r in rows), "Premature release on reduced supply"
