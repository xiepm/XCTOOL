"""Native UI helper for explicit XC-local process file selection; import offline.

Only hole is emitted to config.process_selection. Shape/frame are diagnostics.
No source config writes, vendor DLL, NX import or implicit material/row fallback.
Block types and serialized sizing derive from the existing XC/MS dialog clones.
"""
import copy
from pathlib import Path
import xml.etree.ElementTree as ET

import xc_part_process_config as source

VERSION = '0.1.1-ui-refresh-candidate'
DLX = Path(__file__).resolve().parent/'Application/dlxs/XCPartProcessConfig.dlx'
MODES = {None: '保持当前流程（不指定原配置）', 'hole': '显式选择孔 CSV / 原刀库'}
DOMAIN_LABELS = {'shape': '外形 shape', 'frame': '型腔 frame', 'hole': '孔 hole'}
REASONS = {
    'LIBRARY_CONFLICT': '主选刀库与 CSV 声明不同',
    'DECLARED_LIBRARY_UNAVAILABLE': 'CSV 声明刀库缺失或不安全',
    'FILE_MISSING': '所选源文件不存在',
    'UNSUPPORTED_CSV_VERSION': '该 CSV 版本尚未接入',
    'AMBIGUOUS_FILENAME': '文件名大小写冲突，不能唯一选择',
    'UNSAFE_SELECTION_NAME': '文件名不符合安全选择合同',
}


class SelectionNotice(ValueError):
    """Short product message; original exception is retained as __cause__."""


def user_message(exc):
    if isinstance(exc, SelectionNotice):
        return str(exc)
    if isinstance(exc, source.ConfigError):
        errors = exc.details.get('errors', [exc.diagnostic()])
        conflict = next((e for e in errors if e.get('code') == 'LIBRARY_CONFLICT'), None)
        if conflict:
            return '孔工艺声明刀库“%s”，当前选择“%s”，请选择一致刀库。' % (
                conflict['declared'], conflict['selected'])
        codes = {exc.code} | {e.get('code') for e in errors}
        if codes & {'SOURCE_CHANGED', 'SOURCE_CHANGED_DURING_READ', 'MODULE_CHANGED_RELOAD_REQUIRED', 'CONTRACT_MODIFIED'}:
            return '来源文件已变化，请重新扫描并确认选择，再刷新加工计划。'
        if codes & {'FILE_MISSING', 'DECLARED_LIBRARY_UNAVAILABLE', 'REFERENCE_ROOT_UNAVAILABLE'}:
            return '所选工艺或其声明刀库文件不可用，请在详情中核对来源并重新选择。'
        if 'UNSUPPORTED_CSV_VERSION' in codes:
            return '当前工艺文件版本尚不支持，请选择已支持的孔工艺文件。'
        return '所选孔工艺与刀库尚未通过校验，请查看详情并重新选择。'
    return '配置窗口未能完成校验或刷新，请重新扫描来源；若仍失败，请关闭后重新打开。'


def request(tool_library, hole):
    return dict(domains=['hole'], selections=dict(tool_library=tool_library, hole=hole))


def normalize(value):
    if value is None:
        return None
    if (type(value) is not dict or set(value) != {'domains', 'selections'}
            or value['domains'] != ['hole'] or type(value['domains']) is not list
            or type(value['selections']) is not dict
            or set(value['selections']) != {'tool_library', 'hole'}
            or any(type(v) is not str or not v for v in value['selections'].values())):
        raise ValueError('原配置选择仅接受 domains=[hole] 及显式刀库/孔 CSV 无扩展名名称')
    for name in value['selections'].values():
        source._name(name)  # Same frozen path/name policy as the selection contract.
    return copy.deepcopy(value)


def inventory(reference_root=None):
    """Exact directory entries/byte identities, not display-name substring lookup."""
    root = source._root(source.REFERENCE_ROOT if reference_root is None else reference_root)
    result = dict(reference_root=str(root), tools=[], csv={k: [] for k in DOMAIN_LABELS}, errors=[])
    for role, folder, suffix in [('tools', source.TOOL_FOLDER, '.ms')]+[
            (k, source.FOLDERS[k], '.csv') for k in DOMAIN_LABELS]:
        directory = root/folder
        try:
            source._no_links(directory, root)
            candidates = sorted(directory.iterdir(), key=lambda p: p.name.casefold())
        except (OSError, source.ConfigError) as exc:
            result['errors'].append((role, str(exc))); continue
        for path in candidates:
            if path.suffix.casefold() != suffix:
                continue
            try:
                identity, data = source._named(root, folder, path.stem, suffix)
                row = dict(name=path.stem, filename=path.name, source=identity)
                if role != 'tools':
                    row['envelope'] = source._csv_envelope(data)
                target = result['tools'] if role == 'tools' else result['csv'][role]
                if any(r['name'].casefold() == row['name'].casefold() for r in target):
                    raise ValueError('重复目录项：'+path.name)
                target.append(row)
            except (ValueError, OSError) as exc:
                result['errors'].append((role, path.name+': '+str(exc)))
    return result


def _inventory_current(value, catalog, contract):
    for key, rows, actual in (
            ('tool_library', catalog['tools'], contract['domains']['hole']['selected_library']),
            ('hole', catalog['csv']['hole'], contract['domains']['hole']['strategy'])):
        selected = value['selections'][key]
        found = [r for r in rows if r['name'] == selected]
        if len(found) != 1 or found[0]['source'] != actual:
            raise ValueError('来源目录/文件已变化或选择不唯一，请重新扫描来源后确认：'+selected)


def validate(value, *, previous_contract=None, catalog=None, reference_root=None):
    value = normalize(value)
    if value is None:
        return None
    root = source.REFERENCE_ROOT if reference_root is None else reference_root
    if previous_contract is not None:
        old = previous_contract.get('request', {})
        if old.get('domains') != value['domains'] or old.get('selections') != value['selections']:
            raise ValueError('原配置选项与已确认来源合同不同，请重新确认')
        contract = source.assert_current(previous_contract)
        if Path(contract['request']['reference_root']).resolve() != Path(root).resolve():
            raise ValueError('来源合同不是当前 XC 参考目录')
    else:
        contract = source.resolve(reference_root=root, **value)
    if catalog is not None:
        _inventory_current(value, catalog, contract)
    source.for_plan(contract, 'hole')  # Reject missing/conflicting/changed bytes before UI acceptance.
    return contract


def _error_text(error):
    code = error.get('code', 'UNKNOWN')
    text = REASONS.get(code, code)
    if 'selected' in error or 'declared' in error:
        text += '；选择=%s；声明=%s' % (error.get('selected'), error.get('declared'))
    if error.get('cause'):
        text += '；' + _error_text(error['cause'])
    if 'version' in error:
        text += '；version=%s' % error['version']
    return '%s [%s]' % (text, code)


def contract_rows(contract, prefix='已选孔配置'):
    if contract is None:
        return [(prefix, 'None；沿用当前流程；没有隐式替换刀库/CSV')]
    rows = [(prefix+' / 合同', contract['contract_id'])]
    for domain, item in contract['domains'].items():
        name = prefix+' / '+DOMAIN_LABELS[domain]
        rows.append((name, item['name']+'；'+item['status']))
        for label, key in (('CSV', 'strategy'), ('所选刀库', 'selected_library')):
            value = item.get(key)
            if value:
                rows.append((name+' / '+label, value['path']+'；SHA256 '+value['sha256']))
        declaration = (item.get('envelope') or {}).get('library_declaration')
        rows.append((name+' / 声明刀库', '%s；原第%s行' % (declaration['name'], declaration['line'])
                     if declaration else 'CSV 未声明；不代表原程序选库优先级已验证'))
        rows.extend((name+' / 拒绝', _error_text(e)) for e in item['errors'])
        if domain != 'hole':
            rows.append((name+' / UI 范围', '仅来源诊断；shape/frame 配置执行包络未接入本入口'))
    return rows


def preview(value, *, catalog=None, reference_root=None):
    rows, contract, error, exception = [], None, None, None
    root = source.REFERENCE_ROOT if reference_root is None else reference_root
    try:
        original = source.resolve(reference_root=root)
        rows.extend(contract_rows(original, '原主配置'))
    except (ValueError, OSError) as exc:
        rows.append(('原主配置 / 无法读取', str(exc)))
    try:
        selected = normalize(value)
        if selected is not None:
            rows.extend(contract_rows(source.resolve(reference_root=root, **selected), '显式选择诊断'))
        contract = validate(value, catalog=catalog, reference_root=root)
        rows.extend(contract_rows(contract))
    except (ValueError, OSError) as exc:
        exception = exc
        error = user_message(exc)
        rows.append(('已选孔配置 / 拒绝详情', str(exc)))
    rows.append(('材料与执行边界', '不读取材料系数；文件合同通过后仍须原行/工具/几何/整链与原生验证门'))
    rows.append(('整链来源边界', '文件 ready_for_adapter 不等于整链可执行；显式刀库与整链冻结来源不同时拒绝，不替换回示范主库。'))
    # Exception is callback-local diagnostic state, never copied into a receipt.
    return dict(ok=error is None, error=error, contract=contract, rows=rows, exception=exception)


def check_usage(value, *, automatic, operations, profile, method):
    """UI usage gate mirrors the parent's explicit profile/config schema."""
    value = normalize(value)
    if value is not None and (not automatic or 'holes' not in operations or profile is None):
        raise ValueError('显式孔配置要求自动模式、勾选孔加工，并选择原孔数值或完整序列工艺；当前数值不消费原配置')
    if automatic and profile == 'ms_hole_full_chain_v1' and ('holes' not in operations or method != 'mixed'):
        raise ValueError('原孔完整序列要求勾选孔加工、自动孔方法 mixed；不降级为单个工序')
    return value


def sequence_rows(receipt):
    """Show native/core evidence verbatim without equating file readiness to execution."""
    rows = contract_rows(receipt.get('process_config'), '核心来源合同')
    sequences = receipt.get('hole_sequences') or {}
    entries = sequences.items() if isinstance(sequences, dict) else enumerate(sequences)
    for key, item in entries:
        feature = item.get('feature_id') or ((item.get('specs') or [{}])[0].get('automatic_feature_id')) or key
        title = '完整孔序列 / '+str(feature)
        rows.append((title, 'status=%s；ready=%s；原行=%s；仍须原生整链门' % (
            item.get('status', '未知'), item.get('ready', '未知'), item.get('source_row_ids', []))))
        if item.get('binding_sha256'):
            rows.append((title+' / 绑定 SHA', item['binding_sha256']))
        for error in item.get('errors', []):
            rows.append((title+' / 拒绝', str(error)))
        for step in item.get('steps', []):
            source_row = step.get('source_row') or {}
            rows.append((title+' / 源步骤', 'index=%s；row=%s；原行=%s；ready=%s；errors=%s' % (
                step.get('index', '未知'), step.get('row_id', '未知'),
                source_row.get('source', {}).get('line', '未知'), step.get('ready', '未知'), step.get('errors', []))))
    return rows


def entry_rows(op, display_names=None):
    tool = op.get('auto_tool') or {}
    config = op.get('operation_config') or {}
    fields = op.get('source_fields') or {}
    template = op.get('entry_template') or op.get('template') or {}
    rows = [('原孔整链源行', str(op.get('source_row_id', '未知'))),
            ('整链步骤 / 绑定', 'sequence=%s；entry_index=%s；source_id=%s' % (
                op.get('hole_sequence_id', '未知'), op.get('entry_index', '未知'), tool.get('source_id', '未知'))),
            ('源刀 / 实际尺寸', '%s；family=%s；%s mm' % (tool.get('name', '未知'), tool.get('family', '未知'),
                ' / '.join('%s %s' % (k, tool.get('dimensions_mm', {}).get(k, '未知')) for k in ('D', 'R', 'FL', 'L')))),
            ('刀库 / SHA', '%s；%s' % (tool.get('source', '未知'), tool.get('sha256', '未知'))),
            ('整链 S / F', 'S %s rpm；F %s mm/min（绑定适配器显式字段）' % (
                config.get('spindle', '未知'), config.get('feed', '未知'))),
            ('整链切深 / 深度依据', 'cutdepth_action=%s；原cutdepth=%s；use_model_depth=%s；tipZ=%s mm' % (
                config.get('cutdepth_action', '未知'), config.get('source_cutdepth', '未知'),
                config.get('use_model_depth', '未知'), config.get('expected_tip_z_mm', '未知')))]
    if isinstance(template, dict):
        manifest = template.get('manifest') or {}
        def caption(key, source):
            value = template.get(key, '未知')
            if not display_names or value == '未知':
                return value
            return display_names.resource(value, (manifest.get(source) or {}).get('sha256'))
        rows.append(('整链原模板 / 原生路线', '%s/%s → %s/%s；cycle=%s' % (
            caption('source_template', 'source_hole'), template.get('source_subtype', '未知'),
            caption('type', 'modern'), template.get('subtype', '未知'), template.get('cycle_type', '未知'))))
    for key, field in (fields.get('resolved', {}).get('fields') or {}).items():
        rows.append(('整链源字段 / '+key, 'raw=%s；action=%s；value=%s；origin=%s' % (
            field.get('raw', '未知'), field.get('action', '未知'), field.get('value', '未知'), field.get('origin', '未知'))))
    rows.append(('整链验证边界', '绑定/计划不等于已生成；顺序、工具回读、最终 CLSF 与原生过切门以本轮核心回执为准；非生产验收'))
    return rows


class SelectionDialog:
    """Standalone modal Block Styler dialog. Apply/OK accept only validated data.

    Draft edits/cancel do not mutate the parent. Standard Apply then Cancel keeps
    the last accepted selection. No layout sizing/WordWrap writes in Shown.
    """
    def __init__(self, context, current):
        self.c = context
        self.filename = DLX.name
        self.phase = 'create_dialog'
        self.action = 'create_dialog'
        self.current = normalize(current)
        self.dialog = context.ui.CreateDialog(str(DLX))
        self.blocks, self.nodes = {}, []
        self.initialized = self.syncing = self.accepted = False
        self.error = None; self.result = None; self.result_contract = None
        self.reviewed = None
        self.rendering = self.closing = False
        self.render_failed = False
        self.tooltip_rows = {}
        self.mode = 'hole' if self.current is not None else None
        self.tool_name = self.current['selections']['tool_library'] if self.current else None
        self.hole_name = self.current['selections']['hole'] if self.current else None
        for name, callback in (('Initialize', self.initialize), ('DialogShown', self.shown),
                               ('Update', self.update), ('Apply', self.apply), ('Ok', self.apply),
                               ('EnableOKButton', self.enable_ok)):
            getattr(self.dialog, 'Add'+name+'Handler')(callback)

    def initialize(self):
        try:
            self.action = 'initialize'
            for item in ET.parse(DLX).getroot().iter('item'):
                if item.get('type') == 'uicomp':
                    self.phase = 'bind:'+item.get('id')
                    self.blocks[item.get('id')] = self.dialog.TopBlock.FindBlock(item.get('id'))
            for key, label in {
                'groupSelection': '原配置来源 / 显式孔配置', 'groupSources': '来源与冲突诊断',
                'enumSourceMode': '配置使用方式', 'enumSourceTool': '原刀库文件',
                'enumSourceHole': '原孔 CSV 文件', 'buttonSourceDefaults': '载入原主配置选择（仍需校验）',
                'buttonSourceRefresh': '重新扫描来源 / 校验冲突',
                'labelSourceScope': '仅传孔域；shape/frame 只读诊断。孔工艺来源在主窗口另选，文件选择不替你切换工艺。',
            }.items():
                self.blocks[key].Label = label
            self.catalog = inventory()
            try:
                defaults = source.resolve()['config']['settings']
            except (ValueError, OSError):
                defaults = {}
            if self.current is None:
                self.tool_name = defaults.get('tool_library'); self.hole_name = defaults.get('hole')
            self._controls()
            self.blocks['treeSources'].ShowToolTips = True
            self.initialized = True
        except Exception as exc:
            self._report(exc)

    def _tooltip(self, tree, node, column):
        # A queued tooltip may arrive during deletion or after modal disposal.
        # Never fetch text through a stale native Node. Tags are acquired while
        # inserting rows; an expired callback wrapper is harmless here.
        if self.rendering or self.closing:
            return ''
        try:
            return self.tooltip_rows.get(int(node.Tag), {}).get(column, '')
        except Exception:
            return ''

    def _choices(self, key, values, current):
        labels = list(values.values())
        if current not in values:
            values = dict(values); values[current] = str(current)+'（文件已缺失；不可确认）'
            labels = list(values.values())
        block = self.blocks[key]
        self.phase = key+':set_members'
        block.SetEnumMembers(labels); block.ValueAsString = values[current]
        block.BalloonTooltipText = values[current]
        return values

    def _controls(self):
        display = getattr(self, 'display_names', None)
        def caption(row):
            return display.resource(row['name'], row['source'].get('sha256')) if display else row['filename']
        self.mode_choices = self._choices('enumSourceMode', MODES, self.mode)
        self.tool_choices = self._choices('enumSourceTool', dict({None: '请选择真实刀库文件'},
            **{r['name']: caption(r) for r in self.catalog['tools']}), self.tool_name)
        self.hole_choices = self._choices('enumSourceHole', dict({None: '请选择真实孔 CSV'},
            **{r['name']: caption(r)+' | v'+str(r['envelope']['version']['value']) for r in self.catalog['csv']['hole']}), self.hole_name)
        self._enable_choices()

    def _enable_choices(self):
        for key in ('enumSourceTool', 'enumSourceHole'):
            self.blocks[key].Enable = self.mode == 'hole'

    def _read(self):
        for key, choices, attribute in (('enumSourceMode', self.mode_choices, 'mode'),
                                        ('enumSourceTool', self.tool_choices, 'tool_name'),
                                        ('enumSourceHole', self.hole_choices, 'hole_name')):
            found = [code for code, label in choices.items() if label == self.blocks[key].ValueAsString]
            if len(found) != 1:
                raise ValueError('来源枚举与当前目录不一致，请重新扫描')
            setattr(self, attribute, found[0])
        return None if self.mode is None else request(self.tool_name, self.hole_name)

    def shown(self):
        if not self.initialized:
            return
        try:
            self.action = 'shown'
            self.syncing = True
            self._controls()  # Undo legacy dialog-memory values after Initialize.
            tree = self.blocks['treeSources']
            self.phase = 'tree:columns'
            tree.InsertColumn(0, '来源 / 状态', 220); tree.InsertColumn(1, '文件 / 声明 / 原因', 520)
            policies = self.c.nx.BlockStyler.Tree.ColumnResizePolicy
            tree.SetColumnResizePolicy(0, policies.ConstantWidth)
            tree.SetColumnResizePolicy(1, policies.ResizeWithTree)
            tree.SetToolTipTextHandler(self._tooltip)
            self.review()
        except Exception as exc:
            self._report(exc)
        finally:
            self.syncing = False

    def _render_rows(self, rows):
        tree = self.blocks['treeSources']
        self.rendering = True
        self.tooltip_rows.clear()  # Invalidate callbacks BEFORE deleting anything.
        self.nodes = []
        try:
            self.phase = 'tree:freeze_redraw'
            tree.Redraw(False)
            try:
                null = self.c.nx.BlockStyler.Node.Null
                count = 0
                while True:
                    self.phase = 'tree:current_root:%s' % count
                    node = tree.RootNode  # Fresh wrapper; never retry a cached/deleted Node.
                    if node is None or node == null:
                        break
                    if count >= 10000:
                        raise RuntimeError('Source tree root did not clear within its bounded row limit')
                    self.phase = 'tree:delete_current_root:%s' % count
                    tree.DeleteNode(node)
                    count += 1
                for index, (title, detail) in enumerate(rows):
                    self.phase = 'tree:create_row:%s' % index
                    node = tree.CreateNode(title)
                    self.phase = 'tree:insert_row:%s' % index
                    tree.InsertNode(node, null, null, self.c.nx.BlockStyler.Tree.NodeInsertOption.Last)
                    self.phase = 'tree:set_text:%s' % index
                    node.SetColumnDisplayText(1, detail)
                    self.tooltip_rows[int(node.Tag)] = {0: title, 1: detail}
                    self.nodes.append(node)
            finally:
                tree.Redraw(True)
        except Exception:
            self.render_failed = True
            self.tooltip_rows.clear()
            self.nodes = []
            raise
        finally:
            self.rendering = False
        self.render_failed = False

    def review(self, *, render=True):
        self.reviewed = None  # Failed refresh cannot leave a stale ready snapshot.
        self.phase = 'source:validate'
        reviewed = preview(self._read(), catalog=self.catalog)
        if render:
            self._render_rows(reviewed['rows']+[(role+' / 目录错误', text) for role, text in self.catalog['errors']])
        self.phase = 'status:label'
        self.blocks['labelSourceStatus'].Label = ('选择合同可确认；仍需具体原行与原生验证' if reviewed['ok']
            else reviewed['error'])
        self.reviewed = reviewed
        return reviewed

    def update(self, block):
        if not self.initialized or self.syncing: return 0
        try:
            self.action = 'update:'+next((k for k,v in self.blocks.items() if v == block), 'unknown')
            self.syncing = True; self._read()
            rebuild = False
            if block == self.blocks['buttonSourceRefresh']:
                self.phase = 'source:rescan'
                self.catalog = inventory()
                rebuild = True
            if block == self.blocks['buttonSourceDefaults']:
                self.phase = 'source:defaults'
                defaults = source.resolve()['config']['settings']
                self.mode, self.tool_name, self.hole_name = 'hole', defaults['tool_library'], defaults['hole']
                rebuild = True
            # An ordinary enum change must not replace its native member list
            # while NX is still processing that selection callback.
            if rebuild:self._controls()
            else:self._enable_choices()
            self.review()
            return 0
        except Exception as exc:
            self._report(exc); return 1
        finally:
            self.syncing = False

    def enable_ok(self):
        return self.initialized and self.error is None and not self.render_failed

    def apply(self):
        previous = self.syncing
        try:
            self.action = 'apply'
            self.syncing = True
            if self.render_failed:
                raise SelectionNotice('来源详情尚未刷新完成，请重新扫描并核对后再确认。')
            reviewed = self.review(render=False)  # OK validates; it never deletes/recreates tree Nodes.
            if not reviewed['ok']:
                raise SelectionNotice(reviewed['error']) from reviewed['exception']
            self.result = normalize(self._read())
            self.result_contract = copy.deepcopy(reviewed['contract'])
            self.accepted = True
            return 0
        except Exception as exc:
            self._report(exc); return 1
        finally:
            self.syncing = previous

    def _report(self, exc):
        # Lazy import avoids the UI -> helper import cycle. Reuse the parent's
        # exact chained traceback/file reporter, keeping its existing behavior.
        from xc_part_autocam_ui import Dialog
        original_phase = self.phase
        self.phase = 'process_helper=%s action=%s phase=%s mode=%r tool=%r hole=%r' % (
            VERSION, self.action, original_phase, self.mode, self.tool_name, self.hole_name)
        try:
            if isinstance(exc, SelectionNotice):
                Dialog.report(self, exc)
            else:
                try:
                    raise SelectionNotice(user_message(exc)) from exc
                except SelectionNotice as notice:
                    Dialog.report(self, notice)
        finally:
            self.phase = original_phase
            if self.initialized:self.error = None  # Correctable source/refresh errors must allow a retry.

    def run(self):
        try:
            self.dialog.Launch()
            return self.accepted, self.result, self.result_contract
        finally:
            self.closing = True
            self.tooltip_rows.clear()
            self.dialog.Dispose()


def open_selection(context, display_names=None):
    dialog = SelectionDialog(context, context.process_selection)
    dialog.display_names = display_names
    return dialog.run()
