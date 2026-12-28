"""Only combine P4 hole paths with P5 if both final IPW witnesses survive."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_indexed_link126 import case, audit


def evidence(root, error):
    p, s, i = case()
    s['cleanup'] = s.pop('final')
    s['final_verification'] = 'cleanup'
    mesh = b'test IPW'
    sha = hashlib.sha256(mesh).hexdigest()
    (root/'final_ipw.json').write_bytes(mesh + (b'x' if error == 'mesh' else b''))
    a = dict(mesh_sha256=sha, offset_mm=.18, triangles=10, face_count=4, sample_count=8,
             boundary_or_nonmanifold_edges=0, stock=0, missing=0,
             faces={str(t): dict(stock=[], missing=[], count=2) for t in range(1, 5)})
    b = dict(deepcopy(a), offset_mm=.06)
    s['cleanup'].update(mesh=dict(file_sha256=sha, triangles=10), residual=a)
    for row in s['rows']:
        row['segments'][0].update(center=[0, 0, 0], diameter=4., depth=5., axis=list(row['axis']))
    dim = dict(native_basis='nx_axis_and_end_planes', entry_face_tag=4, exit_face_tag=2,
               end_center_mm=[-5., 0, 0], nx_envelope_mm=5.)
    s['rows'][1]['dimensions'].update(dim)
    p['process_lookup']['items'][2]['dimensions'].update(dim)
    req = dict(margin_mm=.06, holes=[
        dict(feature_id='top', diameter=4., axis=[0, 0, 1], center=[0, 0, 0]),
        dict(feature_id='radial', diameter=4., axis=[1, 0, 0], center=[0, 0, 0], exit_mm=5.15)])
    s['passages'] = [dict(feature_id=k, diameter_mm=4., radial_margin_mm=.06,
                          clear_diameter_mm=3.99, passed=True) for k in ('top', 'radial')]
    answer = dict(holes=s['passages'], mesh_sha256=sha)
    if error == 'phase':
        s['original'] = s['cleanup']
        s['final_verification'] = 'original'
    if error == 'fine_hash': b['mesh_sha256'] = 'a'*64
    if error == 'coarse': a['offset_mm'] = .06
    if error == 'duplicate': b['offset_mm'] = .18
    if error == 'rim':
        b['faces']['2']['missing'] = [0]
        b['missing'] = 1
    if error == 'side_wall':
        a['faces']['3']['stock'] = [0]
        a['stock'] = 1
    if error == 'counts': b['faces']['2']['count'] = 1
    if error == 'diameter': answer['holes'][0]['diameter_mm'] = 5.
    if error == 'interval': req['holes'][1]['exit_mm'] = 4.
    if error == 'end_face':
        for row in [s['rows'][1], p['process_lookup']['items'][2]]:
            row['dimensions']['exit_face_tag'] = 4
    if error == 'passages': answer['mesh_sha256'] = '3'*64
    if error == 'order': answer['holes'].reverse()
    if error == 'centre': req['holes'][0]['center'][0] = 1
    if error in ('membrane', 'lying_flag'):
        answer['holes'][1].update(clear_diameter_mm=0., passed=error == 'lying_flag')
    if error == 'edge': a['boundary_or_nonmanifold_edges'] = b['boundary_or_nonmanifold_edges'] = 1
    if error == 'not_retained': i['replay']['pending'].append('pilot')
    for name, doc in [('comparison', a), ('fine', b), ('passages', req), ('passage_results', answer)]:
        if name == 'fine' and error == 'missing_file':
            continue
        (root/(name+'.json')).write_text(json.dumps(doc), encoding='utf8')
    return p, s, i


class DirectEvidence(unittest.TestCase):
    def test_matching_final_mesh_offsets_and_open_exit(self):
        for error in ('', 'phase', 'mesh', 'fine_hash', 'coarse', 'duplicate', 'rim', 'side_wall',
                      'counts', 'diameter', 'interval', 'end_face', 'passages', 'order', 'centre',
                      'membrane', 'lying_flag', 'missing_file', 'edge', 'not_retained'):
            with self.subTest(error=error), TemporaryDirectory() as tmp:
                root = Path(tmp) / 'cleanup'
                root.mkdir()
                args = evidence(root, error)
                before = deepcopy(args)
                report = audit(*args, folder=tmp)
                self.assertEqual(args, before)
                self.assertTrue(report['available'], report)
                self.assertFalse(report['production_release'])
                flags = {r['feature_id']: r['region_confirmed'] for r in report['regions']}
                self.assertIs(flags.pop('land'), True)
                expected = {'': (True, True), 'rim': (False, True), 'side_wall': (True, False),
                            'membrane': (True, False), 'not_retained': (None, True)}
                self.assertEqual((flags['top'], flags['radial']), expected.get(error, (None, None)), report['issues'])


if __name__ == '__main__':
    unittest.main()
