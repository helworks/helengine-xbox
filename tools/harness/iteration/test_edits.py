"""Regression checks for the Xbox in-process preview allowlist."""
import unittest

from edits import changes, locate, references, REFERENCE, target_for


class Mapping(unittest.TestCase):
    def test_file_bounds(self):
        part = {'.text': dict(address=4096,offset=128,size=8)}
        self.assertEqual(locate(part,4102,2,'.text'),134)
        for addr,length in [(4095,1),(4096,0),(4103,2),(4104,1)]:
            with self.assertRaises(ValueError):
                locate(part,addr,length,'.text')

    def test_deltas(self):
        parts = [(1,11,1),(3,30,2)]
        self.assertEqual(changes(b'abcde',b'abcde',parts),[])
        self.assertEqual(changes(b'abcde',b'aXcYZ',parts),[(11,b'b',b'X'),(30,b'de',b'YZ')])
        for bad in (b'abcd',b'abcdef',b'Xbcde',b'abXde'):
            self.assertIsNone(changes(b'abcde',bad,parts))

    def test_overlapping(self):
        with self.assertRaises(ValueError):
            changes(b'123',b'123',[(0,10,2),(1,11,1)])

    @unittest.skipUnless(REFERENCE.exists(),'build both Demo Disc variants first')
    def test_pair(self):
        a,b = references().values()
        self.assertEqual((a['gain'],b['gain']),(3,5))
        edits = changes(a['disc'],b['disc'],a['fields'])
        self.assertEqual([len(v) for _,_,v in edits],[1,4])
        raw = (REFERENCE/'00/default.xbe').read_bytes()
        start = a['disc'].index(raw)
        for field,new,valid in [(1,255,True),(1,12,False),(2,24,True),(2,0,False),(0,201,False)]:
            image = bytearray(a['disc'])
            image[a['fields'][field][0]] = new
            candidate = bytes(image)
            target = target_for(candidate,candidate[start:start+len(raw)])
            self.assertEqual(target is not None,valid)


if __name__=='__main__':
    unittest.main()
