"""R2 projection: read one column of a flat price-level table (ts_recv only, or price only) and all columns, hot, single
thread. Rivals read only the asked columns natively; this format's 'levels' layout decodes its codec columns together,
so a one-column read costs a full decode there (extra columns stored beside the layout are skipped)."""
import sys, os, io, time, json, numpy as np
import pyarrow as pa, pyarrow.parquet as pq, pyarrow.ipc as ipc
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import harness as h, timing
import lobpack

def flat_levels(name):
    m, t = h.tables(name); f = h.flat(t)['flat']
    msg = np.repeat(np.arange(len(t['messages']['recv_ns'])), (t['messages']['n_bids'] + t['messages']['n_asks']).astype(np.int64))
    return dict(ts_recv=f['recv_ns'], ts_exch=f['exch_ns'], msg=msg, side=np.where(f['side'] == 1, 1, -1).astype(np.int8), price=f['price'], size=f['size'])

def run(name, n=15):
    d = flat_levels(name); rows = len(d['price']); tb = pa.table(d)
    ob = lobpack.write(d)
    s = io.BytesIO(); pq.write_table(tb, s, compression='zstd', compression_level=3); pqb = s.getvalue()
    s = io.BytesIO()
    with ipc.new_file(s, tb.schema, options=ipc.IpcWriteOptions(compression='lz4')) as w: w.write_table(tb)
    arb = s.getvalue()
    readers = {
        'ours': lambda cols: lobpack.read(ob, cols),
        'parquet-zstd3': lambda cols: {c: v.to_numpy() for c, v in zip(cols or tb.column_names, pq.read_table(io.BytesIO(pqb), columns=cols).columns)},
        'arrow-lz4': lambda cols: (lambda t: {c: t.column(c).to_numpy() for c in t.column_names})(ipc.open_file(io.BytesIO(arb)).read_all().select(cols or tb.column_names)),
    }
    sizes = {'ours': len(ob), 'parquet-zstd3': len(pqb), 'arrow-lz4': len(arb)}
    out = {}
    for fmt, rd in readers.items():
        for cols in (['ts_recv'], ['price'], None):
            got = rd(cols)
            for c in (cols or list(d)): assert np.array_equal(np.asarray(got[c]), d[c]), (fmt, c)
            for _ in range(2): rd(cols)
            ts = []
            for _ in range(n): t0 = time.perf_counter_ns(); rd(cols); ts.append(time.perf_counter_ns() - t0)
            per = np.array(ts) / rows; lo, hi = timing.bootstrap_median_ci(per)
            out[f"{fmt}/{'+'.join(cols) if cols else 'all'}"] = dict(bits_per_row=round(8 * sizes[fmt] / rows, 2), median_ns_per_row=round(float(np.median(per)), 2), ci95=[round(lo, 2), round(hi, 2)])
    return rows, out

if __name__ == '__main__':
    res = dict(manifest=timing.manifest(), results={})
    for nm in sys.argv[1:]:
        rows, o = run(nm); res['results'][nm] = dict(rows=rows, reads=o); print(nm, rows)
        for k, v in o.items(): print(f'  {k:28s}', v, flush=True)
    os.makedirs(os.path.join(h.HERE, 'results'), exist_ok=True)
    json.dump(res, open(os.path.join(h.HERE, 'results', f"R2_{time.strftime('%Y%m%dT%H%M%S')}.json"), 'w'), indent=1)
