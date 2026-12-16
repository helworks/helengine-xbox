"""Read only the framebuffer returned by the current generation's xemu bridge."""
import base64
import ctypes as c
import json
import struct
import zlib

from xboxsession import require, sha


class PngImage(c.Structure):
    """Public png_image API, version 1, from libpng16."""
    _fields_ = [('opaque',c.c_void_p),('version',c.c_uint32),('width',c.c_uint32),
                ('height',c.c_uint32),('format',c.c_uint32),('flags',c.c_uint32),
                ('colormap_entries',c.c_uint32),('warning_or_error',c.c_uint32),
                ('message',c.c_char*64)]


class Frame(bytes):
    """Decoded RGB retaining the exact PNG for lossless evidence."""


def decode(png):
    lib = c.CDLL('libpng16.so.16')
    lib.png_image_begin_read_from_memory.argtypes = [c.POINTER(PngImage),c.c_void_p,c.c_size_t]
    lib.png_image_finish_read.argtypes = [c.POINTER(PngImage),c.c_void_p,c.c_void_p,c.c_int32,c.c_void_p]
    lib.png_image_free.argtypes = [c.POINTER(PngImage)]
    lib.png_image_free.restype = None
    src = PngImage(version=1)
    try:
        require(lib.png_image_begin_read_from_memory(c.byref(src),png,len(png))==1,'PNG header')
        require((src.width,src.height,src.format)==(640,480,2),'expected native RGB')
        data = c.create_string_buffer(640*480*3)
        require(lib.png_image_finish_read(c.byref(src),None,data,0,None)==1 and not src.warning_or_error,
                'PNG payload')
        return Frame(data.raw)
    finally:
        lib.png_image_free(c.byref(src))


def capture(result,frame):
    media,receipt = result['content']
    require(media['type']=='image' and media['mimeType']=='image/png' and receipt['type']=='text','MCP image')
    info = json.loads(receipt['text'])
    png = base64.b64decode(media['data'],validate=True)
    proof = dict(byte_len=len(png),format='png',frame=frame,width=640,height=480,sha256=sha(png))
    require(info['kind']=='image' and info['mime_type']=='image/png' and info['saved_path'] is None
            and info['provenance']==proof,'wrong framebuffer provenance')
    pixels = decode(png)
    pixels.png = png
    return pixels,dict(proof,rgb=sha(pixels))


class Presentation:
    def __init__(self, guest):
        self.guest = guest

    def rgb(self,code=False):
        return 640,480,self.guest.call('screenshot',{},frame=self.guest.frame)

    def close(self):
        pass


def image(w,h,rgb,destination=None):
    require(len(rgb)==3*w*h and w*h>0,'wrong RGB size')
    data = dict(width=w,height=h,rgb=sha(rgb))
    if destination is not None:
        if isinstance(rgb,Frame):
            png = rgb.png
        else:
            def chunk(name,raw):
                return struct.pack('>I',len(raw))+name+raw+struct.pack('>I',zlib.crc32(name+raw))
            lines = b''.join(b'\0'+rgb[y*w*3:(y+1)*w*3] for y in range(h))
            header = struct.pack('>IIBBBBB',w,h,8,2,0,0,0)
            png = (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)+chunk(b'IDAT',zlib.compress(lines,2))+chunk(b'IEND',b''))
        with destination.open('xb') as stream:
            stream.write(png)
        data['png'] = sha(png)
    return data
