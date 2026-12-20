"""Recheck a saved XC test receipt and the raw relief IPWs, without starting NX."""
from pathlib import Path
import argparse
import sys

def verify(job):
    import WorkbenchWhole as whole
    import WorkbenchP4Audit as audit
    import WorkbenchThreadRaw as raw
    review = job / 'review'
    receipt = whole.load(review / 'receipt.json')
    record = whole.load(job / 'stages.json')
    ok, note = whole.verdict(job, whole.load(job / 'plan.json'), record, receipt)
    print(job.name, note, flush=True)
    if not ok:
        raise ValueError('整件复核未通过')
    study = review / 'thread_study'
    output = job / 'P4_TEST.prt'
    if (study / 'relief.opt-in').is_file():
        form = study / 'form'
        receipt = whole.load(form / 'final_check/receipt.json')
        output = form / 'XC_WHOLE_RELIEF.prt'
        proof = whole.load(form / 'raw_validation.json')
        for kind in ('ipw', 'ipw_uniform'):
            path = form / kind / 'final_ipw.json'
            result = raw.raw_topology(path)
            if (any(result[key] != proof[kind][key] for key in result)
                    or result['incidence_errors'] or not result['opposite']
                    or result['zero_area_triangles']
                    or whole.digest(path) != proof[kind]['raw_sha256']):
                raise ValueError('原始 IPW 拓扑与回执不符')
            print(kind, result, flush=True)
    if (not audit.verified(receipt) or len(receipt['checks']) != len(record['operations'])
            or whole.digest(output) != receipt['sha256']):
        raise ValueError('最终工程或逐道复核记录不符')
    print('%d 道工序，%d 道补加工，%d 个整件测点。仅供仿真核对。' % (
        len(receipt['checks']), sum(1 for op in record.get('repair', []) if op.get('retained')),
        sum(map(len, whole.load(job / 'samples.json').values()))))
    print(output, flush=True)

def main():
    if not __debug__:
        raise SystemExit('不支持 -O 优化模式')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('jobs', nargs='+', type=Path, help='P4 任务目录')
    args = parser.parse_args()
    failures = 0
    for path in args.jobs:
        try:
            verify(path.resolve(strict=True))
        except Exception as error:
            print(path, '未通过', type(error).__name__, str(error), file=sys.stderr)
            failures += 1
    return int(failures > 0)

if __name__ == '__main__':
    sys.exit(main())
