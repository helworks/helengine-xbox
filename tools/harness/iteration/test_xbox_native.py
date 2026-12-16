"""Host-side contracts for generated source isolation and Xbox symbols."""
from io import BytesIO
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

import xbox_native as xbox
import xbe


class NativeTests(unittest.TestCase):
    """Exercise validation failures before running the expensive toolchain."""

    def test_code_identity(self):
        """Keep PE and XBE code address, bytes and size in agreement."""
        data = bytearray(0x1010)
        data[:4] = b'XBEH'
        struct.pack_into('<II',data,0x104,65536,0x1000)
        struct.pack_into('<4I',data,0x114,1234,0x10180,1,0x10300)
        struct.pack_into('<I',data,0x184,1234)
        struct.pack_into('<6I',data,0x300,4,0x11000,16,0x1000,16,0x10380)
        data[0x380:0x386] = b'.text\0'
        pe = bytearray(0x210)
        pe[:2] = b'MZ'
        struct.pack_into('<I',pe,60,64)
        struct.pack_into('<4sHH',pe,64,b'PE\0\0',332,1)
        struct.pack_into('<H',pe,84,224)
        struct.pack_into('<I',pe,116,65536)
        struct.pack_into('<8s4I',pe,312,b'.text',16,0x1000,16,0x200)
        layout = xbe.sections(data)
        xbe.verify_pe(pe,layout)
        with patch.object(Path,'open') as stream:
            buffer = BytesIO(data)
            stream.return_value.__enter__.return_value = buffer
            xbe.normalize(Path('image'))
            changed = buffer.getvalue()
            self.assertEqual(xbe.sections(changed),layout)
            for i in (0x114,0x184):
                self.assertEqual(struct.unpack_from('<I',changed,i)[0],xbe.EPOCH)
        pe[-1] ^= 1
        with self.assertRaises(ValueError):
            xbe.verify_pe(pe,layout)
        with self.assertRaises(ValueError):
            xbe.sections(data[:-1])

    def test_unity_order(self):
        """Reject ambiguous or incomplete include inventories."""
        units = ['Core.cpp',xbox.DESERIALIZER,'HarnessSceneComponent.cpp','Entity.cpp','HarnessState.cpp']
        valid = ''.join(f'#include "{name}"\r\n' for name in units)
        with patch.object(Path,'read_text',return_value=valid) as reader, patch.object(Path,'is_file',return_value=True):
            result = xbox.inventory(Path('generated'))
            self.assertEqual(result['engine.cpp'],['Core.cpp','Entity.cpp'])
            self.assertEqual(result['gameplay.cpp'],[units[1],units[2],units[4]])
            for bad in [valid+valid, valid+'#define X 1',valid.replace(units[1],'Other.cpp')]:
                reader.return_value = bad
                with self.assertRaises(ValueError):
                    xbox.inventory(Path('generated'))

    def test_stale_kit(self):
        """Reject differences outside the four gameplay sources or conversion reports."""
        a = {'Core.hpp':'fixed', 'HarnessSceneComponent.hpp':'A'}
        b = {**a,'HarnessSceneComponent.hpp':'B'}
        with patch.object(xbox,'tree',side_effect=[a,b,1,1]):
            xbox.require_pair()
        for entries in [[a,b,1,2],[a,{**b,'Core.hpp':'changed'},1,1]]:
            with patch.object(xbox,'tree',side_effect=entries):
                with self.assertRaises(ValueError):
                    xbox.require_pair()


if __name__ == '__main__':
    unittest.main()
