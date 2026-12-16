"""Preserve each source PNG as one presentation sample, in launch order."""
from fractions import Fraction
from hashlib import file_digest, sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image

from events import require

CLIPS = [('clip.mp4', 'hevc', 'hvc1'), ('clip-h264.mp4', 'h264', 'avc1')]
LIMIT = 2_000_000
NATIVE = (640,480)
PUBLIC_SIZE = NATIVE
FFMPEG = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-n']
OUTPUT = ['-map', '0:v:0', '-map_metadata', '-1', '-map_chapters', '-1', '-an', '-sn', '-dn',
          '-vf', 'setsar=1', '-fps_mode', 'passthrough', '-threads:v', '4',
          '-video_track_timescale', '60000', '-movflags', '+faststart']


def digest(path):
    """Hash a preserved binary without loading a full disc or video into memory."""
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def rgb_stream(frames, size, output):
    """Check every ordered PNG and return a digest of all decoded RGB bytes."""
    total = sha256()
    previous = None
    for path, expected, rgb_hash in frames:
        png = path.read_bytes()
        require(sha256(png).hexdigest() == expected, 'changed PNG')
        if expected != previous or path.name == '0001.png':
            with Image.open(BytesIO(png), formats=['PNG']) as image:
                require(image.size == size and image.mode == 'RGB' and image.n_frames == 1, 'wrong PNG format')
                if path.name == '0001.png':
                    require(any(lo < hi for lo,hi in image.getextrema()), 'uniform initial menu image')
                rgb = image.tobytes()
            previous = expected
            raw_digest = sha256(rgb).hexdigest()
        require(rgb_hash == raw_digest, 'wrong RGB screenshot hash')
        total.update(rgb)
        if output:
            output.write(rgb)
    return total.hexdigest()


def inspect(path, codec, tag, size, fps, count):
    """Demand one silent video track with one correctly timed sample per guest frame."""
    info = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries',
        'stream=codec_name,codec_tag_string,width,height,pix_fmt,sample_aspect_ratio,'
        'avg_frame_rate,time_base,duration_ts,nb_frames:frame=pts', '-of', 'json', path]))
    stream, = info['streams']
    require(stream['codec_name'] == codec and stream['codec_tag_string'] == tag and
            stream['pix_fmt'] == ('gbrp' if path.name == 'master.mp4' else 'yuv420p') and
            (stream['width'], stream['height']) == size and stream['sample_aspect_ratio'] == '1:1',
            'unexpected video format')
    tick = Fraction(stream['time_base'])
    require(Fraction(stream['avg_frame_rate']) == fps and int(stream['nb_frames']) == count and
            tick * int(stream['duration_ts']) == Fraction(count, fps) and len(info['frames']) == count and
            all(frame['pts'] * tick * fps == i for i, frame in enumerate(info['frames'])), 'sample timing')
    return dict(path=path.name, sha256=digest(path), durationS=round(count/fps, 9), fps=fps)


def encode_clip(master, path, codec, tag, crf):
    """Transcode the complete master without an audio track or frame-rate conversion."""
    extra = (['-c:v', 'libx265', '-x265-params', 'pools=none:frame-threads=2:log-level=error']
             if codec == 'hevc' else ['-c:v', 'libx264'])
    subprocess.run([*FFMPEG, '-i', master, *OUTPUT, *extra, '-preset', 'veryfast', '-crf', str(crf),
                    '-pix_fmt', 'yuv420p', '-tag:v', tag, path], check=True)


def video(folder, frames, fps, review):
    """Build the master and presentation, or check the existing files against their sources."""
    lease = Path(os.environ['HELWORKS_SWEET_TEMP'])
    require(lease.parent == Path('C:/sweet-temp') and lease.resolve(strict=True) == lease, 'private lease required')
    master = folder/'master.mp4'
    with Image.open(frames[0][0], formats=['PNG']) as image:
        size = w, h = image.size
    require(size == NATIVE, 'unexpected Xbox drawable dimensions')
    if review:
        expected = rgb_stream(frames, size, None)
    else:
        args = [*FFMPEG, '-f', 'rawvideo', '-pixel_format', 'rgb24', '-video_size', f'{w}x{h}',
                '-framerate', str(fps), '-i', 'pipe:0', *OUTPUT, '-c:v', 'libx264rgb',
                '-crf', '0', '-preset', 'veryfast', '-pix_fmt', 'rgb24', master]
        with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
            with proc.stdin:
                expected = rgb_stream(frames, size, proc.stdin)
            require(proc.wait() == 0, 'master encoding failed')
    original = inspect(master, 'h264', 'avc1', size, fps, len(frames))
    decoded = subprocess.check_output([*FFMPEG, '-i', master, '-pix_fmt', 'rgb24', '-fps_mode', 'passthrough',
                                       '-f', 'hash', '-hash', 'sha256', 'pipe:1'], text=True)
    require(decoded.strip() == 'SHA256='+expected, 'master RGB does not match captured frames')
    clips = []
    with TemporaryDirectory(dir=lease) as work:
        for name, codec, tag in CLIPS:
            path = folder/name
            for crf in (21, 25, 30, 35, 40, 45, 50):
                trial = Path(work)/f'{crf}-{name}'
                encode_clip(master, trial, codec, tag, crf)
                if trial.stat().st_size <= LIMIT:
                    break
            else:
                raise ValueError('clip too large')
            if not review:
                with path.open('xb') as stream:
                    stream.write(trial.read_bytes())
            require(digest(trial) == digest(path), 'public encode differs from master transcode')
            clips.append(inspect(path, codec, tag, PUBLIC_SIZE, fps, len(frames)))
    return original, clips, f'{w}x{h}'
