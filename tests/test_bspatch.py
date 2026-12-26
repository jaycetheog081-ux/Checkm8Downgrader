import bz2
import struct
import unittest

from app import bspatch


def make_patch(old: bytes, new: bytes, controls, diff: bytes, extra: bytes) -> bytes:
    ctrl = b"".join(struct.pack("<3q", *entry) for entry in controls)
    ctrl_b = bz2.compress(ctrl)
    diff_b = bz2.compress(diff)
    extra_b = bz2.compress(extra)
    header = b"BSDIFF40" + struct.pack("<3q", len(ctrl_b), len(diff_b), len(new))
    return header + ctrl_b + diff_b + extra_b


class BspatchTests(unittest.TestCase):
    def test_apply_simple_patch(self):
        old = b"hello world"
        new = b"hello brave world!"
        patch = make_patch(
            old,
            new,
            controls=[(6, 6, 0), (5, 1, 0)],
            diff=b"\x00" * 11,
            extra=b"brave !",
        )
        self.assertEqual(bspatch.apply_patch(old, patch), new)

    def test_bad_magic(self):
        with self.assertRaises(bspatch.BspatchError):
            bspatch.apply_patch(b"old", b"NOTAPATCH" + b"\x00" * 32)

    def test_truncated_patch(self):
        old = b"hello world"
        new = b"hello brave world!"
        patch = make_patch(old, new, [(6, 6, 0), (5, 1, 0)], b"\x00" * 11, b"brave !")
        with self.assertRaises(bspatch.BspatchError):
            bspatch.apply_patch(old, patch[:-3])

    def test_control_overrun(self):
        old = b"abc"
        ctrl = bz2.compress(struct.pack("<3q", 4, 0, 0))
        header = b"BSDIFF40" + struct.pack("<3q", len(ctrl), 0, 2)
        patch = header + ctrl
        with self.assertRaises(bspatch.BspatchError):
            bspatch.apply_patch(old, patch)


if __name__ == "__main__":
    unittest.main()
