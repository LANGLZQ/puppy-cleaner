import os, tempfile, time, unittest
from pathlib import Path
from diskcore.core import advanced_find, VERSION
class T(unittest.TestCase):
 def test_find(self):
  with tempfile.TemporaryDirectory() as d:
   d=Path(d); now=time.time()
   (d/"big.mp4").write_bytes(b"x"*2000); (d/"small.mp4").write_bytes(b"x"*10); (d/"note.txt").write_bytes(b"x"*3000)
   os.utime(d/"big.mp4",(now-400*86400,now-400*86400))
   hits=advanced_find(d,min_bytes=1000,extensions=["mp4"],older_days=365,now=now)
   self.assertEqual([h.path.name for h in hits],["big.mp4"])
   self.assertEqual(len(advanced_find(d,name_contains="NOTE")),1)
   self.assertEqual(advanced_find(d,min_bytes=99999),[])
   self.assertEqual(VERSION,"1.5.0")
if __name__=="__main__": unittest.main()
