"""Source485410 chain adapter candidate; not wired into CAM execution.

Source: research/source501_chain_contract_v1/CONTRACT.md and byte/export records.
Calls only the current NX installation's already-loaded libraries. This is not
a replacement for proving descriptor side faces or the original input order.
Python cleanup protects Python failures, not arbitrary native faults/unwinding.
"""
import ctypes as C
from collections import Counter
import hashlib
from pathlib import Path

VERSION = '0.1.0-unvalidated-native-chain'
MAX_EDGES = 2000
SORT_SCALAR = .01  # Original value; its parameter name/unit are not established.
MODULES = {
    'libpartmodl.dll': 'f6ada382c3c094c7a6b98952c91e4b69d6f52c21c885d2a4bfd46adb4e5395e0',
    'libsyss.dll': 'c6516ed52518f49e8331956a68d36759f8082e0d5f064c282dd5474771b05bb8',
    'libufun.dll': 'c2db7d35d7579cca6a481130cd79566358ca56457c33f65464b844c9f419c809',
}
SORT = '?SC_sort_wireframes_2@@YAHHPEAIN_N1PEAHPEAPEAPEAVSC_loop@UGS@@@Z'
ASK = '?ask_wireframes@SC_loop@UGS@@UEAAXPEAHPEAPEAIPEAPEA_N@Z'
DELETE = '?OM_delete_object@@YAXPEAX@Z'


def _require(condition, message):
    if not condition:
        raise ValueError(message)


class _LoadedApi:
    def __init__(self, root):
        _require(C.sizeof(C.c_void_p) == 8 and C.sizeof(C.c_uint) == 4 and C.sizeof(C.c_bool) == 1,
                 'NX Windows x64 ABI required')
        kernel = C.WinDLL('kernel32', use_last_error=True)
        kernel.GetModuleHandleW.argtypes = [C.c_wchar_p]
        kernel.GetModuleHandleW.restype = C.c_void_p
        kernel.GetModuleFileNameW.argtypes = [C.c_void_p, C.c_wchar_p, C.c_uint]
        kernel.GetModuleFileNameW.restype = C.c_uint
        modules = {}
        self.identities = {}
        for name, expected in MODULES.items():
            handle = kernel.GetModuleHandleW(name)
            _require(handle, 'Current NX has not loaded ' + name)
            buffer = C.create_unicode_buffer(32768)
            count = kernel.GetModuleFileNameW(handle, buffer, len(buffer))
            _require(0 < count < len(buffer), 'Loaded module path unavailable: ' + name)
            path = Path(buffer.value).resolve()
            _require(path == (root/'NXBIN'/name).resolve(), 'Loaded module outside current NX: ' + name)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            _require(digest == expected, 'NX binary changed; recheck chain ABI: ' + name)
            modules[name] = C.CDLL(str(path), handle=handle)
            self.identities[name] = dict(path=str(path), sha256=digest)
        self._sort = getattr(modules['libpartmodl.dll'], SORT)
        self._sort.argtypes = [C.c_int, C.POINTER(C.c_uint), C.c_double, C.c_bool, C.c_bool,
                              C.POINTER(C.c_int), C.POINTER(C.c_void_p)]
        self._sort.restype = C.c_int
        self._ask = getattr(modules['libpartmodl.dll'], ASK)
        self._ask.argtypes = [C.c_void_p, C.POINTER(C.c_int), C.POINTER(C.c_void_p), C.c_void_p]
        self._ask.restype = None
        self._delete = getattr(modules['libsyss.dll'], DELETE)
        self._delete.argtypes = [C.c_void_p]
        self._delete.restype = None
        self._free = modules['libufun.dll'].UF_free
        self._free.argtypes = [C.c_void_p]
        self._free.restype = None

    def sort(self, lease):
        return self._sort(len(lease.candidates), lease.candidates, SORT_SCALAR, True, True,
                          C.byref(lease.loop_count), C.byref(lease.loop_array))

    def ask(self, loop, lease):
        self._ask(loop, C.byref(lease.tag_count), C.byref(lease.tag_array), None)

    def delete(self, loop):
        self._delete(loop)

    def free(self, address):
        self._free(address)


class _Lease:
    """Own out-parameters before native calls; never depend on a copied list."""
    def __init__(self, tags):
        self.candidates = (C.c_uint * len(tags))(*tags)
        self.loop_count, self.loop_array = C.c_int(0), C.c_void_p()
        self.tag_count, self.tag_array = C.c_int(0), C.c_void_p()
        self.next_loop = C.c_int(0)

    def loop_at(self, index):
        return C.cast(self.loop_array, C.POINTER(C.c_void_p))[index]


def _copy_candidates(lease):
    return list(lease.candidates)


def _query(tags, api):
    """Preserve native ordering. Added validation never reorders/deduplicates."""
    if not tags:
        return dict(sort_called=False, sort_return=None, loops=[], flattened_tags=[],
                    input_tags_after_sort=[], cleanup_complete=True)
    lease = _Lease(tags)
    loops, cleanup_errors = [], []
    failure = None

    def clean(action, address):
        if address:
            try:
                getattr(api, action)(address)
            except Exception as exc:
                cleanup_errors.append(dict(action=action, address=address, error=repr(exc)))

    def release_one():
        index = lease.next_loop.value
        loop = lease.loop_at(index)
        # The original native array remains the ownership ledger. Avoid relying
        # on a Python list/set that could fail while registering native results.
        duplicate = any(lease.loop_at(j) == loop for j in range(index))
        lease.next_loop.value = index + 1
        try:
            if not duplicate:
                clean('delete', loop)
        finally:
            pointer = lease.tag_array.value
            lease.tag_array.value = None
            clean('free', pointer)

    try:
        # Both calls write directly into the already-owned holder. A Python
        # exception during/after either return cannot hide filled out-pointers.
        status = api.sort(lease)
        count = lease.loop_count.value
        _require(0 <= count <= MAX_EDGES, 'Invalid returned native loop count; ownership unknown')
        _require(count == 0 or lease.loop_array.value, 'Missing native loop array')
        mutated = _copy_candidates(lease)
        while lease.next_loop.value < count:
            index = lease.next_loop.value
            loop = lease.loop_at(index)
            _require(loop and all(lease.loop_at(j) != loop for j in range(index)),
                     'Invalid or aliased native loop handles')
            lease.tag_count.value = 0
            lease.tag_array.value = None
            try:
                api.ask(loop, lease)
                length = lease.tag_count.value
                _require(0 <= length <= MAX_EDGES, 'Invalid returned edge count')
                _require(length == 0 or lease.tag_array.value, 'Missing native tag array')
                if length:
                    values = C.cast(lease.tag_array, C.POINTER(C.c_uint))
                    loops.append([int(values[i]) for i in range(length)])
            finally:
                release_one()
        flattened = [tag for loop in loops for tag in loop]
        _require(Counter(flattened) == Counter(tags), 'Native chains changed candidate membership/multiplicity')
    except Exception as exc:
        failure = exc
    finally:
        try:
            if lease.loop_array.value and 0 <= lease.loop_count.value <= MAX_EDGES:
                while lease.next_loop.value < lease.loop_count.value:
                    release_one()
        finally:
            array = lease.loop_array.value
            lease.loop_array.value = None
            clean('free', array)
    if cleanup_errors:
        raise RuntimeError('Native chain cleanup incomplete: ' + repr(cleanup_errors)) from failure
    if failure:
        raise failure
    return dict(sort_called=True, sort_return=status, input_tags_after_sort=mutated,
                loops=loops, flattened_tags=flattened, cleanup_complete=True)


def capture_ordered_chains(part, body, candidate_tags):
    """Query original sort/ask sequence, without creating CAM or generating paths.

    Requires current millimetre body and explicit fresh edge tags. Returning a
    native chain alone does not establish original descriptor/input equivalence.
    """
    import NXOpen as nx
    session = nx.Session.GetSession()
    _require(session.Parts.Work == part and body.OwningPart == part and not body.IsOccurrence,
             'Current native owner required')
    _require(part.PartUnits == nx.BasePart.Units.Millimeters, 'Millimetre scope required')
    _require(isinstance(candidate_tags, list) and len(candidate_tags) <= MAX_EDGES and
             all(type(t) is int and 0 < t < 2**32 for t in candidate_tags), 'Invalid unsigned candidate tags')
    edges = {int(e.Tag): e for f in body.GetFaces() for e in f.GetEdges()}
    for tag in candidate_tags:
        _require(tag in edges, 'Candidate edge outside current body')
        edge = edges[tag]
        _require(edge.OwningPart == part and edge.GetBody() == body and not edge.IsOccurrence,
                 'Candidate edge owner changed')
    api = None
    if candidate_tags:
        root = Path(session.GetEnvironmentVariableValue('UGII_BASE_DIR'))
        api = _LoadedApi(root)
    result = _query(list(candidate_tags), api)
    result.update(schema='xc.source501.ordered_chains.v1', version=VERSION,
        part_tag=int(part.Tag), body_tag=int(body.Tag), input_tags=list(candidate_tags),
        sort_scalar=SORT_SCALAR, sort_scalar_unit=None, sort_flags=[True, True],
        sort_flag_meanings_verified=False, optional_bool_output_requested=False,
        optional_bool_output_semantics_verified=False,
        source_side_faces_equivalent=False, original_input_order_equivalent=False,
        source_chain_equivalence_verified=False, used_for_cam_execution=False,
        cam_created=False, simulation_called=False,
        evidence='research/source501_chain_contract_v1/CONTRACT.md',
        modules={} if api is None else api.identities,
        limitation='Python cleanup does not establish recovery from native faults or C++ exceptions.')
    return result
