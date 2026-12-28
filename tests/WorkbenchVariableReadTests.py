"""Read-only NX stepover witnesses. Fixtures mirror the R11f and P4 modes."""
import copy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import WorkbenchVariableRead as reader


modes = NS(Constant=1, PercentToolFlat=3, UseCutDepth=10, NotSet=0, Multiple=4,
           Number=5, UserDefined=20)
patterns = NS(Spiral=0, Helical=1, HelicalAndSpiral=2, Circular=3)
nx = NS(CAM=NS(StepoverBuilder=NS(StepoverTypes=modes),
               CylinderMillingBuilder=NS(CutPatternTypes=patterns,
                                          DepthPerRevolutionTypes=NS(Distance=0, RampAngle=1)),
               ParamValueIntent=NS(PartUnits=0, ToolDep=1, Function=2)))


def table(*data):
    return NS(GetNumberOfStepovers=lambda: len(data), GetData=data.__getitem__)


def operation(kind, **attrs):
    return type(kind, (NS,), {})(**attrs)


def step(mode, value=0., intent=0):
    return NS(StepoverType=mode, DistanceBuilder=NS(Value=value, Intent=intent),
              MultipleBuilder=table(), UserDefined=table())


def view(key, builder, uf):
    return reader.step_evidence(key, nx, builder, uf)


class VariableRead(unittest.TestCase):
    def test_r11f_driver_selects_distance(self):
        st = step(modes.Constant, 4.)
        st.MultipleBuilder = table((0, 0., 0))
        b = operation('CavityMillingBuilder', BndStepover=st)
        uf = {1690: None, 270: 1, 272: 4., 273: 70., 275: [6, [0] * 6]}
        saved = copy.deepcopy(uf)
        e = view(1690, b, uf)
        self.assertEqual(e['fields'], dict(Distance=4., Intent='PartUnits'))
        self.assertEqual(e['status'], 'inactive')
        self.assertEqual(uf, saved)
        for distance in (None, 4.01, True, float('nan'), float('inf'), 0., -1.):
            self.assertEqual(view(1690, b, {**uf, 272: distance})['status'], 'unresolved')
        for intent in (True, False, 1, 2, None):
            st.DistanceBuilder.Intent = intent
            self.assertEqual(view(1690, b, uf)['status'], 'unresolved')

    def test_r11f_percent_is_not_distance(self):
        st = step(modes.PercentToolFlat, 70., 1)
        st.PercentToolFlatBuilder = NS(Value=50.)
        b = operation('VolumeBased25DMillingOperationBuilder', BndStepover=st)
        uf = {270: 4, 272: 70., 273: 50., 275: [6, [0] * 6]}
        e = view(1690, b, uf)
        self.assertEqual(e['fields'], dict(PercentToolFlat=50.))
        self.assertEqual(e['status'], 'inactive')
        self.assertEqual(view(1690, b, {**uf, 273: 70.})['status'], 'unresolved')
        for pct in (0, -1, 101, True, float('nan')):
            st.PercentToolFlatBuilder.Value = pct
            self.assertEqual(view(1690, b, {**uf, 273: pct})['status'], 'unresolved')

    def test_r11f_use_cut_depth(self):
        st = step(modes.UseCutDepth, .1)
        depth = step(modes.Constant, 1.)
        b = operation('ZLevelMillingBuilder', BndStepover=st, CutLevel=NS(GlobalDepthPerCut=depth))
        uf = {270: 7, 272: .1, 273: 50., 275: [6, [0] * 6], 342: 1., 5403: 0}
        self.assertEqual(view(1690, b, uf)['fields'], dict(GlobalDepthPerCut=1., Intent='PartUnits'))
        for change in ({5403: 1}, {5403: False}, {342: .1}, {342: None}):
            self.assertEqual(view(1690, b, {**uf, **change})['status'], 'unresolved')
        depth.StepoverType = modes.Multiple
        self.assertEqual(view(1690, b, uf)['status'], 'unresolved')

    def test_p4_helical_count_and_circular_setting_are_distinct(self):
        st = step(modes.Number, 50., 1)
        st.NumberOfStepovers = 1
        b = operation('CylinderMillingBuilder', AxialStepover=st, RadialStepover=step(modes.Constant, 20.),
                      CutPattern=patterns.Helical, DepthPerRevolution=0, AxialDistance=NS(Value=.5, Intent=0))
        uf = {270: 1, 272: 20., 275: [0, []], 7236: 2, 7235: 1, 7245: 50.,
              7246: [0, []], 7450: 0, 7451: .5}
        self.assertEqual(view(1690, b, uf)['fields']['RadialSetting'], 20.)
        self.assertEqual(view(7247, b, uf)['fields'], dict(NumberOfStepovers=1, AxialDistance=.5))
        b.AxialDistance.Intent = 1
        self.assertEqual(view(7247, b, uf)['status'], 'unresolved')
        b.AxialStepover = step(modes.Constant, 8.)
        uf.update({7236: 6, 7245: 8.})
        self.assertNotIn('AxialStepover', view(7247, b, uf)['fields'])
        b.CutPattern = patterns.Circular
        self.assertEqual(view(7247, b, uf)['fields']['AxialStepover'], 8.)
        self.assertEqual(view(7247, b, {**uf, 7245: 9.})['status'], 'unresolved')

    def test_j008_no_increment_not_a_zero_peck(self):
        st = step(modes.NotSet)
        b = operation('HoleDrillingBuilder', CycleTable=NS(AxialStepover=st))
        uf = {7462: 0, 7463: 0., 7464: [0, []], 7465: None, 7466: 100.}
        e = view(7465, b, uf)
        self.assertEqual(e['status'], 'inactive')
        self.assertEqual(e['fields'], dict(MultipleRows=0, UserDefinedRows=0, VariablePassRows=0))
        st.UserDefined = table((1, .25, 0))
        self.assertEqual(view(7465, b, uf)['status'], 'unresolved')
        st.StepoverType = modes.UserDefined
        e = view(7465, b, {**uf, 7462: 3, 7464: [1, [1]]})
        self.assertEqual(e['status'], 'blocked')
        self.assertEqual(e['entries'], [dict(passes=1, value=.25, intent=0)])

    def test_variable_values_preserve_intent_and_block(self):
        st = step(modes.Multiple)
        st.MultipleBuilder = table((3, .12, 0), (2, 30., 1))
        b = operation('CavityMillingBuilder', BndStepover=st)
        uf = {270: 3, 275: [6, [3, 2, 0, 0, 0, 0]]}
        e = view(1690, b, uf)
        self.assertEqual(e['status'], 'blocked')
        self.assertEqual(e['entries'][1], dict(passes=2, value=30., intent=1))
        self.assertIn('不符', view(1690, b, {**uf, 275: [2, [2, 3]]})['message'])
        for invalid in ((True, .25, 0), (1, .25, False), (1, float('nan'), 0)):
            st.MultipleBuilder = table(invalid)
            self.assertEqual(view(1690, b, uf)['status'], 'unresolved')
        st.MultipleBuilder = NS(GetNumberOfStepovers=lambda: 4097)
        self.assertEqual(view(1690, b, uf)['status'], 'unresolved')

    def test_missing_or_ambiguous_mode_never_gives_distance(self):
        st = step(modes.Constant, 2.)
        b = operation('CavityMillingBuilder', BndStepover=st)
        uf = {270: 1, 272: 2., 275: [6, [0] * 6]}
        for change in ({270: True}, {270: 3}, {275: [1, [False]]}, {275: [False, []]},
                       {275: [2, [0]]}, {275: [1, [1]]}, {275: None}, {272: None}):
            self.assertEqual(view(1690, b, {**uf, **change})['status'], 'unresolved')
        for incomplete in ({270: 1, 275: [6, [0] * 6]}, {**uf, 275: [0, []]}, {**uf, 275: [2, [0, 0]]}):
            self.assertEqual(view(1690, b, incomplete)['status'], 'unresolved')
        for mode in (None, 15, True):
            st.StepoverType = mode
            self.assertEqual(view(1690, b, uf)['status'], 'unresolved')


if __name__ == '__main__':
    unittest.main()
