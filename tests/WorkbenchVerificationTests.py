import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from WorkbenchVerification import verdict
class NativeCheckTests(unittest.TestCase):
 def test_no_rows_not_pass(self):self.assertEqual(verdict([]),'NOT_RUN')
 def test_zero_count_unchecked_not_pass(self):self.assertEqual(verdict([dict(completed=False,native_status='0',gouges=0,holder_collisions=0)]),'INCOMPLETE')
 def test_native_error_zero_not_pass(self):self.assertEqual(verdict([dict(completed=True,native_status='5',gouges=0,holder_collisions=0)]),'INCOMPLETE')
 def test_gouge_detected(self):self.assertEqual(verdict([dict(completed=True,native_status='3',gouges=1,holder_collisions=0)]),'ISSUES')
 def test_invalid_path_not_pass(self):self.assertEqual(verdict([dict(status='SKIPPED_INVALID_PATH',completed=False,native_status='NOT_RUN')]),'INCOMPLETE')
 def test_checked_only(self):self.assertEqual(verdict([dict(completed=True,native_status='1',gouges=0,holder_collisions=0,diagnostics={'status':'OBSERVED_NO_DIAGNOSTIC'})]),'CHECKED_NO_GOUGES')
 def test_zero_count_with_native_warning_requires_review(self):
  for status in ['WARNINGS','UNOBSERVED']:
   self.assertEqual(verdict([dict(completed=True,native_status='1',gouges=0,holder_collisions=0,diagnostics={'status':status})]),'REVIEW_REQUIRED')
 def test_legacy_counters_without_this_runs_log_require_review(self):
  self.assertEqual(verdict([dict(completed=True,native_status='1',gouges=0,holder_collisions=0)]),'REVIEW_REQUIRED')
class DirectionalPlateTests(unittest.TestCase):
 def test_opposite_each_axis(self):
  from WorkbenchP4Recheck import backing_box
  bounds=[-10,10,5,230,160,35]
  for i in range(3):
   for sign in (-1,1):
    axis=[0,0,0]
    axis[i]=sign
    lo,size=backing_box(bounds,axis)
    self.assertEqual(size[i],10.)
    self.assertEqual(lo[i],bounds[i]-16 if sign==1 else bounds[i+3]+6)
    for j in range(3):
     if j!=i:
      self.assertEqual(lo[j],bounds[j]-10)
      self.assertEqual(lo[j]+size[j],bounds[j+3]+10)
 def test_empty_or_self_guard_does_not_pass(self):
  from WorkbenchP4Audit import _verified_entry
  item=dict(source='test',passed=True,matched=True,part_tags=[10],
            gouge=dict(completed=True,native_status='Checked',gouges=0,holder_collisions=0,
                       diagnostics=dict(execution_observed=True,codes=[]),
                       check_scope=dict(holder_requested=True,parametric_tool=True)))
  self.assertFalse(_verified_entry('test',item))
  self.assertFalse(_verified_entry('test',dict(item,guard_tags=[])))
  self.assertFalse(_verified_entry('test',dict(item,guard_tags=[10])))
  self.assertTrue(_verified_entry('test',dict(item,guard_tags=[11])))
 def test_invalid_directions(self):
  from WorkbenchP4Recheck import backing_box
  for axis in ([0,0,0],[.5,.5,0],[1,1,0],[float('nan'),0,1],[]):
   with self.assertRaises(ValueError):backing_box([1,2,3,4,5,6],axis)
  with self.assertRaises(ValueError):backing_box([1,1,1,1,1,1],[0,0,1])
if __name__=='__main__':unittest.main()
