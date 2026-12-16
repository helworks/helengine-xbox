"""Check the isolated renderer adaptation against the handwritten player source."""
import unittest

from render_text import patch
from stage import REPO


class RendererTest(unittest.TestCase):
    source = REPO/'src/platform/xbox/XboxRenderManager2D.cpp'

    def test_reproducible(self):
        data = self.source.read_bytes()
        output = patch(data)
        self.assertEqual(patch(data.replace(b'\r\n', b'\n')), output)
        self.assertEqual(self.source.read_bytes(), data)
        self.assertIn(b'commands->GetGlyphQuadBounds(p)', output)
        self.assertIn(b'harnessRounded->Get(style', output)
        self.assertNotIn(b'RecordUnsupported("text")', output)
        with self.assertRaises(ValueError):
            patch(output)

    def test_reject_drift(self):
        data = self.source.read_bytes()
        for key in (b'SpriteQueueVisitor visitor;', b'shaderSource_ = nullptr;', b'RecordUnsupported("text")'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                patch(data.replace(key, b''))


if __name__ == '__main__':
    unittest.main()
