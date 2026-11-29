import hashlib, os, tempfile, threading, unittest
import core


class ParseTests(unittest.TestCase):
    def test_units(self):
        self.assertEqual(core.parse_size("100", "KB"), (102400, ""))
        self.assertEqual(core.parse_size("5", "MB"), (5242880, ""))
        self.assertEqual(core.parse_size("25", "MB"), (26214400, ""))
        self.assertEqual(core.parse_size("777", "Bytes"), (777, ""))

    def test_fractions(self):
        self.assertEqual(core.parse_size("1,5", "MB")[0], 1572864)
        self.assertEqual(core.parse_size("1.5", "MB")[0], 1572864)
        self.assertEqual(core.parse_size("0.5", "KB")[0], 512)

    def test_invalid(self):
        for text, unit in [("", "MB"), ("abc", "MB"), ("0", "MB"), ("-5", "MB"), ("1.5", "Bytes"),
                           ("1e3", "KB"), ("1.2.3", "KB"), ("999999", "MB")]:
            b, err = core.parse_size(text, unit)
            self.assertIsNone(b, (text, unit))
            self.assertTrue(err)


class PadTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.src = os.path.join(self.dir.name, "test.exe")
        self.data = bytearray(os.urandom(300_001))
        self.data[:2] = b"MZ"
        with open(self.src, "wb") as f:
            f.write(self.data)
        self.h = hashlib.sha256(self.data).hexdigest()

    def tearDown(self):
        self.dir.cleanup()

    def test_exact_sizes(self):
        for add in (1, 1024, 1_572_864, 5 * 1048576 + 7):
            dst = os.path.join(self.dir.name, f"o{add}.exe")
            r = core.pad_file(self.src, dst, add)
            out = open(dst, "rb").read()
            self.assertEqual(len(out), len(self.data) + add)
            self.assertEqual(r.final_size, len(out))
            self.assertEqual(hashlib.sha256(out[:len(self.data)]).hexdigest(), self.h)
            self.assertEqual(out[len(self.data):].count(0), add)

    def test_original_untouched_and_no_temp(self):
        core.pad_file(self.src, os.path.join(self.dir.name, "o.exe"), 4096)
        self.assertEqual(hashlib.sha256(open(self.src, "rb").read()).hexdigest(), self.h)
        self.assertFalse([f for f in os.listdir(self.dir.name) if f.endswith(".part")])

    def test_refuse_overwrite_original(self):
        with self.assertRaises(core.PaddingError):
            core.pad_file(self.src, self.src, 10)
        self.assertEqual(hashlib.sha256(open(self.src, "rb").read()).hexdigest(), self.h)

    def test_cancel_cleans_up(self):
        ev = threading.Event(); ev.set()
        dst = os.path.join(self.dir.name, "c.exe")
        with self.assertRaises(core.Cancelled):
            core.pad_file(self.src, dst, 5 * 1048576, cancel=ev)
        self.assertFalse(os.path.exists(dst))
        self.assertFalse(os.path.exists(dst + ".sizeforge.part"))

    def test_progress_monotonic_and_ends_at_1(self):
        seen = []
        core.pad_file(self.src, os.path.join(self.dir.name, "p.exe"), 3 * 1048576, progress=seen.append)
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(seen[-1], 1.0)

    def test_output_name_unique(self):
        a = core.build_output_path(self.src, 5 * core.MB)
        self.assertTrue(a.endswith("test_+5MB.exe"))
        open(a, "wb").close()
        self.assertTrue(core.build_output_path(self.src, 5 * core.MB).endswith("test_+5MB (2).exe"))

    def test_pe_detection(self):
        self.assertTrue(core.inspect_pe(self.src).is_mz)
        txt = os.path.join(self.dir.name, "a.exe"); open(txt, "wb").write(b"hello" * 50)
        self.assertFalse(core.inspect_pe(txt).is_mz)

    def test_pe_signed_flag(self):
        import struct
        pe = bytearray(1024)
        pe[:2] = b"MZ"; struct.pack_into("<i", pe, 0x3C, 0x80)
        pe[0x80:0x84] = b"PE\0\0"
        struct.pack_into("<H", pe, 0x80 + 24, 0x20B)
        sec = 0x80 + 24 + 112 + 32
        struct.pack_into("<II", pe, sec, 500, 100)
        p = os.path.join(self.dir.name, "s.exe"); open(p, "wb").write(pe)
        info = core.inspect_pe(p)
        self.assertTrue(info.is_pe and info.is_signed)
        struct.pack_into("<II", pe, sec, 0, 0)
        open(p, "wb").write(pe)
        self.assertFalse(core.inspect_pe(p).is_signed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
