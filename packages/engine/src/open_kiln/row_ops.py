"""Side-effect-free row transforms shared with standalone workflow exports."""
import ast
import operator
from collections import defaultdict


ROW_TRANSFORMS = {'filter', 'formula', 'regex', 'join', 'aggregate'}
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: operator.pow, ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Lt: operator.lt, ast.LtE: operator.le}


def formula_tree(expression):
    if not isinstance(expression, str) or len(expression) > 2000:
        raise ValueError('Formula must contain at most 2000 characters')
    try:
        tree = ast.parse(expression, mode='eval')
    except SyntaxError:
        raise ValueError('Invalid formula syntax') from None
    allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Name, ast.Load, ast.Constant, ast.IfExp, ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd, *OPS.keys())
    nodes = list(ast.walk(tree))
    if len(nodes) > 100 or any(not isinstance(node, allowed) for node in nodes):
        raise ValueError('Formula permits column names, arithmetic, comparisons and boolean expressions only')
    if any(isinstance(n, ast.Name) and n.id.startswith('_') for n in nodes):
        raise ValueError('Reserved formula names are forbidden')
    return tree.body


def calculate(node, row):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in row:
            raise ValueError(f'Formula column {node.id} does not exist')
        return row[node.id]
    if isinstance(node, ast.BinOp):
        left, right = calculate(node.left, row), calculate(node.right, row)
        if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
            raise ValueError('Formula arithmetic operands must be numbers')
        if isinstance(node.op, ast.Pow) and (abs(right) > 10 or abs(left) > 1e12):
            raise ValueError('Formula exponent exceeds safety bound')
        return OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp):
        value = calculate(node.operand, row)
        return not value if isinstance(node.op, ast.Not) else -value if isinstance(node.op, ast.USub) else +value
    if isinstance(node, ast.BoolOp):
        values = [bool(calculate(n, row)) for n in node.values]
        return all(values) if isinstance(node.op, ast.And) else any(values)
    if isinstance(node, ast.IfExp):
        return calculate(node.body if calculate(node.test, row) else node.orelse, row)
    if isinstance(node, ast.Compare):
        left = calculate(node.left, row)
        for op, right_node in zip(node.ops, node.comparators):
            right = calculate(right_node, row)
            if not OPS[type(op)](left, right):
                return False
            left = right
        return True
    raise ValueError('Unsupported formula expression')


def filter_row(row, cfg):
    col, op = cfg.get('column'), cfg.get('operator')
    if col not in row:
        raise ValueError(f'Filter column {col} does not exist')
    value, target = row[col], cfg.get('value')
    if op == 'is_null':
        return value is None
    if op == 'contains':
        return target in value if isinstance(value, (dict, list)) else str(target) in str(value) if value is not None else False
    ops = {'eq': operator.eq, 'ne': operator.ne, 'gt': operator.gt, 'gte': operator.ge, 'lt': operator.lt, 'lte': operator.le}
    if op not in ops:
        raise ValueError('Invalid filter operator')
    if value is None and op not in ('eq', 'ne'):
        return False
    return ops[op](value, target)


def transform_rows(typ, cfg, rows, right=(), right_schema=()):
    if typ == 'filter':
        return [r for r in rows if filter_row(r, cfg)]
    if typ == 'formula':
        tree = formula_tree(cfg['expression'])
        return [{**r, cfg['column']: calculate(tree, r)} for r in rows]
    if typ == 'regex':
        import regex as bounded_regex
        pattern = bounded_regex.compile(cfg['pattern'])
        out = []
        for row in rows:
            if cfg['source_column'] not in row:
                raise ValueError('Regex source column does not exist')
            text = str(row.get(cfg['source_column']) or '')
            if len(text) > 100000:
                raise ValueError('Regex input exceeds 100,000 character limit')
            match = pattern.search(text, timeout=.1)
            out.append({**row, cfg['output_column']: match.group(cfg.get('group', 0)) if match else None})
        return out
    if typ == 'join':
        right_names = list(dict.fromkeys([c['name'] for c in right_schema] + [k for r in right for k in r if k != '_lineage']))
        used = {k for r in rows for k in r}
        right_map = {}
        for key in right_names:
            output_key = key
            if output_key in used:
                output_key = key + '_right'
                suffix = 2
                while output_key in used:
                    output_key = key + '_right_' + str(suffix)
                    suffix += 1
            right_map[key] = output_key
            used.add(output_key)
        index = defaultdict(list)
        for r in right:
            if cfg['right_on'] not in r:
                raise ValueError('Join right column does not exist')
            if r[cfg['right_on']] is not None:
                index[str(r[cfg['right_on']])].append(r)
        out = []
        for left in rows:
            if cfg['left_on'] not in left:
                raise ValueError('Join left column does not exist')
            matches = index.get(str(left[cfg['left_on']]), []) if left[cfg['left_on']] is not None else []
            if not matches and cfg['how'] == 'left':
                out.append({**left, **{output_key: None for output_key in right_map.values()}})
            for r in matches:
                merged = dict(left)
                for key, output_key in right_map.items():
                    merged[output_key] = r.get(key)
                merged['_lineage'] = left.get('_lineage', []) + r.get('_lineage', [])
                out.append(merged)
                if len(out) > 100000:
                    raise ValueError('Join exceeds 100,000 output rows')
        return out
    if typ == 'aggregate':
        groups = defaultdict(list)
        for row in rows:
            if any(col not in row for col in cfg['group_by']):
                raise ValueError('Aggregate group column does not exist')
            groups[tuple(row[k] for k in cfg['group_by'])].append(row)
        if not rows and not cfg['group_by']:
            groups[()] = []
        out = []
        for key, group in groups.items():
            result = dict(zip(cfg['group_by'], key))
            for agg in cfg['aggregations']:
                if agg['op'] == 'count':
                    value = len(group) if agg.get('column') in (None, '', '*') else sum(r.get(agg['column']) is not None for r in group)
                else:
                    if any(agg['column'] not in r for r in group):
                        raise ValueError('Aggregate column does not exist')
                    values = [r[agg['column']] for r in group if r[agg['column']] is not None]
                    value = None if not values else sum(values) if agg['op'] == 'sum' else sum(values) / len(values) if agg['op'] == 'avg' else min(values) if agg['op'] == 'min' else max(values)
                result[agg['as']] = value
            result['_lineage'] = [ref for r in group for ref in r.get('_lineage', [])]
            out.append(result)
        return out
    raise ValueError(f'Unknown row transform {typ}')
