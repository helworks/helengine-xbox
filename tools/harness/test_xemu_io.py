"""Run the actual C model from the patch against a test clock; no emulator required."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import uuid

HERE = Path(__file__).resolve().parent
PATCH = HERE / 'xemu-io.patch'
PREFIX = 'HELWORKS_IO '
KEYS = ('DVD_READ', 'DVD_SEEK', 'HDD_READ', 'HDD_WRITE')
RID = 'abcdef0123456789abcdef0123456789'


def check(ok, text):
    if not ok:
        raise RuntimeError(text)


def code_from_patch():
    text = PATCH.read_text(encoding='ascii')
    head = text.split('+++ b/block/helworks-io.h\n', 1)[1].splitlines()[1:]
    check(all(line.startswith('+') for line in head), 'unexpected header hunk')
    header = '\n'.join(line[1:] for line in head)
    glue = text[text.index('+G_LOCK_DEFINE_STATIC'):].split('\n \n typedef struct BlockBackendAIOCB')[0]
    functions = '\n'.join(line[1:] for line in glue.splitlines())
    return header + '\n' + MOCK + functions + '\n' + TEST


MOCK = r'''
#include <assert.h>
typedef struct { HelworksIO helworks; } BlockBackend;
typedef const char Error;
#define error_setg(p, fmt, var) (*(p) = (var))
#define G_LOCK_DEFINE_STATIC(x) static int x
#define G_LOCK(x) assert(++x == 1)
#define G_UNLOCK(x) assert(--x == 0)
#define coroutine_fn
#define QEMU_CLOCK_REALTIME 0
static int64_t now;
static int64_t qemu_clock_get_ns(int t) { assert(t == 0); return now; }
static void qemu_co_sleep_ns(int t, int64_t ns) {
    assert(t == 0 && ns > 0);
    now += ns;
}
'''

TEST = r'''
static int64_t op(BlockBackend *b, int64_t at, int64_t n, bool write) {
    int64_t start = now;
    int64_t deadline = helworks_deadline(b, at, n, write, false);
    helworks_wait(deadline);
    return now - start;
}
int main(void) {
    BlockBackend dvd = {0}, hdd = {0}, other = {0};
    Error *err = NULL;
    int64_t first, sequential, random_read, explicit_seek, after_seek, read, write;
    if (!blk_helworks_init(&hdd, false, &err) ||
        !blk_helworks_init(&dvd, true, &err)) {
        fprintf(stderr, "bad:%s\n", err);
        return 2;
    }
    assert(blk_helworks_init(&other, false, &err)); /* report only once */
    first = op(&dvd, 0, 2048, false);
    sequential = op(&dvd, 2048, 2048, false);
    random_read = op(&dvd, 8192, 2048, false);
    explicit_seek = blk_helworks_seek(&dvd, 0);
    assert(!helworks_queue);
    if (explicit_seek) {
        int64_t start = now;
        helworks_wait(explicit_seek);
        explicit_seek -= start;
    }
    after_seek = op(&dvd, 0, 2048, false);
    read = op(&hdd, 0, 65536, false);
    write = op(&hdd, 0, 65536, true);
    assert(op(&dvd, 0, 2048, true) == 0);
    assert(op(&hdd, 0, 0, false) == 0);
    if (read) {
        int64_t t = helworks_deadline(&hdd, 0, 65536, false, false);
        int64_t next = helworks_deadline(&hdd, 65536, 65536, false, false);
        assert(t == now + read && next == t + read);
        now = next + 15;  /* host work already exceeded the budget */
        helworks_wait(next);
        assert(now == next + 15);
    }
    printf("%lld %lld %lld %lld %lld %lld %lld\n", (long long)first,
           (long long)sequential, (long long)random_read, (long long)explicit_seek,
           (long long)after_seek, (long long)read, (long long)write);
}
'''


def run(scratch, source):
    if source:
        subprocess.run(['git', 'apply', '--check', '--whitespace=error', str(PATCH)],
                       cwd=source, check=True)
    scratch = scratch.resolve(strict=True)
    check(scratch.is_dir() and not scratch.is_relative_to(HERE), 'supply an external scratch directory')
    exe = scratch / ('io-' + uuid.uuid4().hex + '.exe')
    env = {k: v for k, v in os.environ.items() if not k.startswith('HELWORKS_')}
    env.update(TMP=str(scratch), TEMP=str(scratch), TMPDIR=str(scratch))
    subprocess.run([os.environ.get('CC', 'gcc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-x', 'c', '-', '-o', str(exe)], input=code_from_patch(), text=True,
                   cwd=scratch, env=env, check=True)

    def invoke(**settings):
        return subprocess.run([str(exe)], cwd=scratch, text=True, capture_output=True,
                              env={**env, **{'HELWORKS_' + k: str(v) for k, v in settings.items()}})

    def verify(**settings):
        p = invoke(**settings)
        check(p.returncode == 0 and p.stderr.startswith(PREFIX), p.stderr)
        report = json.loads(p.stderr[len(PREFIX):])
        paced = settings.get('IO_MODE') == 'model'
        factors = [settings.get(k, 1) for k in KEYS]
        check(report['platform'] == 'xbox' and report['mode'] == ('paced' if paced else 'host')
              and report['io'] == dict(zip((k.lower() for k in KEYS), factors))
              and report.get('run_id') == settings.get('IO_RUN_ID'), report)
        bases = [settings.get(k + ('_US' if i == 1 else '_BPS'), default)
                 for i, (k, default) in enumerate(zip(KEYS, (8388608, 20000, 33554432, 25165824)))]
        def duration(i, size):
            den = factors[i] * (1 if i == 1 else bases[i])
            return (size + den - 1) // den if paced else 0
        d, s = duration(0, 2048 * 10**9), duration(1, bases[1] * 1000)
        check(list(map(int, p.stdout.split())) ==
              [d, d, d+s, s, d, duration(2, 65536 * 10**9), duration(3, 65536 * 10**9)], p.stdout)

    verify()
    verify(IO_MODE='host', DVD_READ=16, HDD_WRITE=3, IO_RUN_ID=RID)
    verify(IO_MODE='model')
    for key in KEYS:
        verify(IO_MODE='model', **{key: 16})
    verify(IO_MODE='model', IO_RUN_ID=RID, DVD_READ=4, DVD_SEEK=3, HDD_READ=7, HDD_WRITE=16,
           DVD_READ_BPS=1073741824, DVD_SEEK_US=5001, HDD_READ_BPS=65536, HDD_WRITE_BPS=12345678)
    for key, values in [('IO_MODE', ('paced', '')), ('IO_RUN_ID', ('A', 'Z'*32)),
                        ('DVD_READ', ('0', '17', '+1', '01', '1 ', '9'*60)),
                        ('HDD_WRITE_BPS', ('65535', '1073741825')), ('DVD_SEEK_US', ('0', '1000001'))]:
        for value in values:
            p = invoke(**{key: value})
            check(p.returncode == 2 and p.stderr.strip() == 'bad:HELWORKS_' + key, (key, value))
    print('PASS: 8 valid configurations, 14 rejected, C timing and startup receipt checked')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--scratch', type=Path, required=True)
    parser.add_argument('--source', type=Path, help='unpatched xemu tree for git apply --check')
    args = parser.parse_args()
    run(args.scratch, args.source)
