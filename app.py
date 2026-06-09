import json
import os
import random
import re
import string
from datetime import datetime, timedelta
from flask import Flask, render_template, request, jsonify

import sqlparse
from sqlparse.sql import Identifier, IdentifierList, Where, Comparison, Parenthesis
from sqlparse.tokens import Keyword, DML, Name, String, Number, Operator

app = Flask(__name__)

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
os.makedirs(DATA_DIR, exist_ok=True)

SCHEMA_FILE = os.path.join(DATA_DIR, 'schema.json')
SNIPPETS_FILE = os.path.join(DATA_DIR, 'snippets.json')

if not os.path.exists(SCHEMA_FILE):
    with open(SCHEMA_FILE, 'w', encoding='utf-8') as f:
        json.dump({}, f, ensure_ascii=False, indent=2)

if not os.path.exists(SNIPPETS_FILE):
    with open(SNIPPETS_FILE, 'w', encoding='utf-8') as f:
        json.dump([], f, ensure_ascii=False, indent=2)

TYPE_CATEGORIES = {
    'INT': 'numeric',
    'INTEGER': 'numeric',
    'BIGINT': 'numeric',
    'SMALLINT': 'numeric',
    'TINYINT': 'numeric',
    'FLOAT': 'numeric',
    'DOUBLE': 'numeric',
    'DECIMAL': 'numeric',
    'NUMERIC': 'numeric',
    'VARCHAR': 'string',
    'CHAR': 'string',
    'TEXT': 'string',
    'LONGTEXT': 'string',
    'MEDIUMTEXT': 'string',
    'TINYTEXT': 'string',
    'DATE': 'date',
    'DATETIME': 'date',
    'TIMESTAMP': 'date',
    'TIME': 'date',
    'BOOLEAN': 'boolean',
    'BOOL': 'boolean',
    'BIT': 'boolean',
    'BLOB': 'binary',
    'BINARY': 'binary',
    'VARBINARY': 'binary',
    'JSON': 'json',
    'ENUM': 'enum',
    'SET': 'set',
}


def load_schema():
    with open(SCHEMA_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_schema(schema):
    with open(SCHEMA_FILE, 'w', encoding='utf-8') as f:
        json.dump(schema, f, ensure_ascii=False, indent=2)


def load_snippets():
    with open(SNIPPETS_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_snippets(snippets):
    with open(SNIPPETS_FILE, 'w', encoding='utf-8') as f:
        json.dump(snippets, f, ensure_ascii=False, indent=2)


def normalize_type(sql_type):
    base_type = re.sub(r'\(.*\)', '', sql_type).strip().upper()
    return TYPE_CATEGORIES.get(base_type, 'unknown')


def format_sql(sql):
    return sqlparse.format(
        sql,
        reindent=True,
        keyword_case='upper',
        identifier_case='lower',
        comma_first=False,
        indent_width=4,
        wrap_after=80
    )


def parse_sql(sql):
    try:
        parsed = sqlparse.parse(sql)
        if not parsed:
            return None, "无法解析SQL语句"
        return parsed[0], None
    except Exception as e:
        return None, f"解析错误: {str(e)}"


def check_syntax(sql):
    errors = []
    warnings = []

    stripped = sql.strip()
    if not stripped:
        errors.append("SQL语句为空")
        return errors, warnings

    if not stripped.endswith(';'):
        warnings.append("建议在SQL语句末尾添加分号")

    parsed, parse_error = parse_sql(sql)
    if parse_error:
        errors.append(parse_error)
        return errors, warnings

    if parsed.get_type() == 'UNKNOWN':
        errors.append("无法识别的SQL语句类型")

    return errors, warnings


def extract_tables(parsed):
    tables = set()
    table_keywords = {'FROM', 'JOIN', 'INNER', 'LEFT', 'RIGHT', 'OUTER', 'CROSS', 'UPDATE', 'INTO', 'TABLE'}
    expect_table = False

    def walk_tokens(token):
        nonlocal expect_table
        
        if token.ttype is Keyword:
            token_upper = token.value.strip().upper()
            if token_upper in table_keywords:
                expect_table = True
            elif token_upper in {'WHERE', 'SET', 'VALUES', 'ON', 'GROUP', 'ORDER', 'LIMIT', 'HAVING', 'SELECT', 'DELETE'}:
                expect_table = False
        
        if expect_table and isinstance(token, Identifier):
            real_name = token.get_real_name()
            if real_name:
                tables.add(real_name.lower())
                expect_table = False
        
        if hasattr(token, 'tokens'):
            for t in token.tokens:
                walk_tokens(t)

    walk_tokens(parsed)
    return tables


def extract_columns(parsed):
    columns = set()
    table_keywords = {'FROM', 'JOIN', 'INNER', 'LEFT', 'RIGHT', 'OUTER', 'CROSS', 'UPDATE', 'INTO'}
    expect_table = False

    def walk_tokens(token):
        nonlocal expect_table
        
        if token.ttype is Keyword:
            token_upper = token.value.strip().upper()
            if token_upper in table_keywords:
                expect_table = True
            elif token_upper in {'WHERE', 'SET', 'VALUES', 'ON', 'GROUP', 'ORDER', 'LIMIT', 'HAVING', 'SELECT', 'DELETE'}:
                expect_table = False
        
        if isinstance(token, Identifier) and not expect_table:
            real_name = token.get_real_name()
            if real_name:
                if '.' in str(token):
                    parts = str(token).split('.')
                    if len(parts) == 2:
                        col = parts[1].strip().lower()
                        if col and col != '*':
                            columns.add(col)
                else:
                    col = real_name.lower()
                    if col and col != '*' and token.ttype is None:
                        columns.add(col)
        
        if isinstance(token, Comparison):
            left = token.left
            right = token.right
            if isinstance(left, Identifier):
                real_name = left.get_real_name()
                if real_name:
                    columns.add(real_name.lower())
            if isinstance(right, Identifier):
                real_name = right.get_real_name()
                if real_name:
                    columns.add(real_name.lower())
        
        if hasattr(token, 'tokens'):
            for t in token.tokens:
                walk_tokens(t)

    walk_tokens(parsed)
    return columns


def extract_where_comparisons(parsed):
    comparisons = []

    def walk_tokens(token):
        if isinstance(token, Where):
            find_comparisons(token)
        if hasattr(token, 'tokens'):
            for t in token.tokens:
                walk_tokens(t)

    def find_comparisons(token):
        if isinstance(token, Comparison):
            comparisons.append(token)
        if hasattr(token, 'tokens'):
            for t in token.tokens:
                find_comparisons(t)

    walk_tokens(parsed)
    return comparisons


def validate_against_schema(sql, schema):
    errors = []
    warnings = []

    parsed, parse_error = parse_sql(sql)
    if parse_error:
        errors.append(parse_error)
        return errors, warnings

    tables_in_sql = extract_tables(parsed)
    columns_in_sql = extract_columns(parsed)
    schema_lower = {k.lower(): v for k, v in schema.items()}

    for table_name in tables_in_sql:
        if table_name not in schema_lower:
            errors.append(f"表 '{table_name}' 不存在于虚拟表结构中")

    valid_columns = set()
    for table_name, columns in schema_lower.items():
        for col in columns:
            valid_columns.add(col['name'].lower())

    for col_name in columns_in_sql:
        if col_name not in valid_columns and col_name != '*' and not col_name.startswith('count(') and not col_name.startswith('sum(') and not col_name.startswith('avg(') and not col_name.startswith('max(') and not col_name.startswith('min('):
            warnings.append(f"列 '{col_name}' 可能不存在于任何表中")

    comparisons = extract_where_comparisons(parsed)
    for comp in comparisons:
        left = comp.left
        right = comp.right

        if isinstance(left, Identifier):
            col_name = left.get_real_name().lower()
            col_type = None
            for table_name, columns in schema_lower.items():
                for col in columns:
                    if col['name'].lower() == col_name:
                        col_type = normalize_type(col['type'])
                        break

            if col_type and right is not None:
                right_val = str(right).strip()

                if right.ttype in (Number.Integer, Number.Float):
                    if col_type == 'string':
                        errors.append(f"类型不匹配: 字符串列 '{col_name}' 不能与数字比较")
                    elif col_type == 'date':
                        errors.append(f"类型不匹配: 日期列 '{col_name}' 不能直接与数字比较")
                    elif col_type == 'boolean':
                        errors.append(f"类型不匹配: 布尔列 '{col_name}' 不能与数字比较")

                if right.ttype in (String.Single, String.Double):
                    if col_type == 'numeric':
                        errors.append(f"类型不匹配: 数字列 '{col_name}' 不能与字符串比较")
                    elif col_type == 'boolean':
                        if right_val.strip("'\"").lower() not in ('true', 'false', '1', '0'):
                            errors.append(f"类型不匹配: 布尔列 '{col_name}' 只能与 true/false 比较")

    return errors, warnings


def generate_mock_data(schema, table_name, columns=None, limit=10):
    table_name_lower = table_name.lower()
    schema_lower = {k.lower(): v for k, v in schema.items()}

    if table_name_lower not in schema_lower:
        return []

    table_columns = schema_lower[table_name_lower]

    if columns is None or columns == ['*']:
        columns = [col['name'] for col in table_columns]

    result = []
    for _ in range(limit):
        row = {}
        for col_name in columns:
            col_info = next((c for c in table_columns if c['name'].lower() == col_name.lower()), None)
            if not col_info:
                row[col_name] = None
                continue

            col_type = normalize_type(col_info['type'])
            row[col_name] = generate_mock_value(col_type, col_info)

        result.append(row)

    return result


def generate_mock_value(col_type, col_info):
    if col_type == 'numeric':
        return random.randint(1, 10000) if 'INT' in col_info['type'].upper() else round(random.uniform(0, 1000), 2)
    elif col_type == 'string':
        length_match = re.search(r'\((\d+)\)', col_info['type'])
        max_len = int(length_match.group(1)) if length_match else 20
        max_len = min(max_len, 50)
        return ''.join(random.choices(string.ascii_letters + string.digits, k=random.randint(5, max_len)))
    elif col_type == 'date':
        start = datetime.now() - timedelta(days=365)
        random_date = start + timedelta(days=random.randint(0, 365))
        if 'TIME' in col_info['type'].upper():
            return random_date.strftime('%Y-%m-%d %H:%M:%S')
        return random_date.strftime('%Y-%m-%d')
    elif col_type == 'boolean':
        return random.choice([True, False])
    elif col_type == 'json':
        return json.dumps({'key': random.randint(1, 100), 'value': 'mock_data_' + str(random.randint(1, 100))})
    else:
        return 'mock_value_' + str(random.randint(1, 1000))


def parse_select_columns(parsed):
    columns = []
    found_select = False

    def walk_tokens(token):
        nonlocal found_select
        if token.ttype is DML and token.value.upper() == 'SELECT':
            found_select = True
            return
        if found_select:
            if isinstance(token, IdentifierList):
                for identifier in token.get_identifiers():
                    alias = identifier.get_alias() or identifier.get_real_name()
                    columns.append(alias or str(identifier).strip())
                return
            elif isinstance(token, Identifier):
                alias = token.get_alias() or token.get_real_name()
                columns.append(alias or str(token).strip())
                return
            elif token.ttype is Keyword and token.value.upper() == 'FROM':
                found_select = False
                return
        if hasattr(token, 'tokens'):
            for t in token.tokens:
                walk_tokens(t)

    walk_tokens(parsed)

    if not columns:
        columns = ['*']

    return columns


def parse_select_tables(parsed):
    tables = []
    found_from = False

    def walk_tokens(token):
        nonlocal found_from
        if token.ttype is Keyword and token.value.upper() == 'FROM':
            found_from = True
            return
        if found_from:
            if isinstance(token, IdentifierList):
                for identifier in token.get_identifiers():
                    table_name = identifier.get_real_name()
                    if table_name:
                        tables.append(table_name)
                return
            elif isinstance(token, Identifier):
                table_name = token.get_real_name()
                if table_name:
                    tables.append(table_name)
                return
            elif token.ttype is Keyword and token.value.upper() in ('WHERE', 'GROUP', 'ORDER', 'LIMIT', 'JOIN', 'LEFT', 'RIGHT', 'INNER'):
                found_from = False
                return
        if hasattr(token, 'tokens'):
            for t in token.tokens:
                walk_tokens(t)

    walk_tokens(parsed)
    return tables


def build_sql_structure(parsed):
    structure = []

    def walk_tokens(token, depth=0):
        token_info = {
            'type': str(token.ttype) if token.ttype else type(token).__name__,
            'value': str(token).strip(),
            'depth': depth
        }
        structure.append(token_info)

        if hasattr(token, 'tokens'):
            for t in token.tokens:
                walk_tokens(t, depth + 1)

    walk_tokens(parsed)
    return structure


def compare_sql_structure(sql1, sql2):
    parsed1, err1 = parse_sql(sql1)
    parsed2, err2 = parse_sql(sql2)

    if err1 or err2:
        return {
            'error': f"解析错误: {err1 or ''} {err2 or ''}",
            'identical': False,
            'differences': []
        }

    struct1 = build_sql_structure(parsed1)
    struct2 = build_sql_structure(parsed2)

    type1 = parsed1.get_type()
    type2 = parsed2.get_type()

    differences = []

    if type1 != type2:
        differences.append({
            'type': 'statement_type',
            'message': f"语句类型不同: {type1} vs {type2}"
        })

    tables1 = extract_tables(parsed1)
    tables2 = extract_tables(parsed2)

    only_in_1 = tables1 - tables2
    only_in_2 = tables2 - tables1

    if only_in_1:
        differences.append({
            'type': 'tables',
            'message': f"仅在SQL1中存在的表: {', '.join(only_in_1)}"
        })
    if only_in_2:
        differences.append({
            'type': 'tables',
            'message': f"仅在SQL2中存在的表: {', '.join(only_in_2)}"
        })

    columns1 = extract_columns(parsed1)
    columns2 = extract_columns(parsed2)

    cols_only_in_1 = columns1 - columns2
    cols_only_in_2 = columns2 - columns1

    if cols_only_in_1:
        differences.append({
            'type': 'columns',
            'message': f"仅在SQL1中存在的列: {', '.join(cols_only_in_1)}"
        })
    if cols_only_in_2:
        differences.append({
            'type': 'columns',
            'message': f"仅在SQL2中存在的列: {', '.join(cols_only_in_2)}"
        })

    return {
        'identical': len(differences) == 0 and type1 == type2 and tables1 == tables2,
        'differences': differences,
        'structure1': struct1,
        'structure2': struct2,
        'type1': type1,
        'type2': type2
    }


def generate_create_table_sql(schema):
    sql_statements = []

    for table_name, columns in schema.items():
        if not columns:
            continue

        sql = f"CREATE TABLE {table_name} (\n"
        column_defs = []

        for col in columns:
            col_def = f"    {col['name']} {col['type']}"
            if col.get('nullable') is False:
                col_def += " NOT NULL"
            if col.get('primary_key'):
                col_def += " PRIMARY KEY"
            if col.get('auto_increment'):
                col_def += " AUTO_INCREMENT"
            column_defs.append(col_def)

        sql += ",\n".join(column_defs)
        sql += "\n);"
        sql_statements.append(sql)

    return "\n\n".join(sql_statements)


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/schema', methods=['GET'])
def get_schema():
    return jsonify(load_schema())


@app.route('/api/schema', methods=['POST'])
def update_schema():
    try:
        data = request.json
        table_name = data.get('table_name')
        columns = data.get('columns', [])

        if not table_name:
            return jsonify({'error': '表名不能为空'}), 400

        schema = load_schema()
        schema[table_name] = columns
        save_schema(schema)

        return jsonify({'success': True, 'schema': schema})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/schema/<table_name>', methods=['DELETE'])
def delete_table(table_name):
    try:
        schema = load_schema()
        if table_name in schema:
            del schema[table_name]
            save_schema(schema)
            return jsonify({'success': True, 'schema': schema})
        return jsonify({'error': '表不存在'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/schema/export', methods=['GET'])
def export_schema():
    schema = load_schema()
    sql = generate_create_table_sql(schema)
    return jsonify({'sql': sql})


@app.route('/api/sql/format', methods=['POST'])
def format_sql_endpoint():
    try:
        data = request.json
        sql = data.get('sql', '')
        formatted = format_sql(sql)
        return jsonify({'formatted': formatted})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/sql/validate', methods=['POST'])
def validate_sql():
    try:
        data = request.json
        sql = data.get('sql', '')
        schema = load_schema()

        syntax_errors, syntax_warnings = check_syntax(sql)
        schema_errors, schema_warnings = validate_against_schema(sql, schema)

        errors = syntax_errors + schema_errors
        warnings = syntax_warnings + schema_warnings

        return jsonify({
            'valid': len(errors) == 0,
            'errors': errors,
            'warnings': warnings
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/sql/execute', methods=['POST'])
def execute_sql():
    try:
        data = request.json
        sql = data.get('sql', '')
        schema = load_schema()

        parsed, parse_error = parse_sql(sql)
        if parse_error:
            return jsonify({'error': parse_error}), 400

        stmt_type = parsed.get_type()

        if stmt_type == 'SELECT':
            columns = parse_select_columns(parsed)
            tables = parse_select_tables(parsed)

            if not tables:
                return jsonify({'error': '未找到查询的表'}), 400

            all_data = []
            all_columns = set()

            for table in tables:
                table_data = generate_mock_data(schema, table, columns if columns != ['*'] else None, limit=5)
                all_data.extend(table_data)
                for row in table_data:
                    all_columns.update(row.keys())

            return jsonify({
                'type': 'SELECT',
                'columns': list(all_columns),
                'data': all_data,
                'row_count': len(all_data)
            })

        elif stmt_type == 'INSERT':
            return jsonify({
                'type': 'INSERT',
                'message': '模拟插入成功（未操作真实数据库）',
                'affected_rows': random.randint(1, 10)
            })

        elif stmt_type == 'UPDATE':
            return jsonify({
                'type': 'UPDATE',
                'message': '模拟更新成功（未操作真实数据库）',
                'affected_rows': random.randint(1, 50)
            })

        elif stmt_type == 'DELETE':
            return jsonify({
                'type': 'DELETE',
                'message': '模拟删除成功（未操作真实数据库）',
                'affected_rows': random.randint(1, 20)
            })

        else:
            return jsonify({
                'type': stmt_type,
                'message': f'支持语句类型: {stmt_type}',
                'note': '此语句类型仅做语法校验，不执行模拟'
            })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/snippets', methods=['GET'])
def get_snippets():
    return jsonify(load_snippets())


@app.route('/api/snippets', methods=['POST'])
def save_snippet():
    try:
        data = request.json
        name = data.get('name')
        sql = data.get('sql')
        description = data.get('description', '')

        if not name or not sql:
            return jsonify({'error': '名称和SQL不能为空'}), 400

        snippets = load_snippets()
        snippet = {
            'id': int(datetime.now().timestamp()),
            'name': name,
            'sql': sql,
            'description': description,
            'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        snippets.append(snippet)
        save_snippets(snippets)

        return jsonify({'success': True, 'snippet': snippet})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/snippets/<snippet_id>', methods=['DELETE'])
def delete_snippet(snippet_id):
    try:
        snippets = load_snippets()
        snippet_id = int(snippet_id)
        snippets = [s for s in snippets if s['id'] != snippet_id]
        save_snippets(snippets)
        return jsonify({'success': True, 'snippets': snippets})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/sql/compare', methods=['POST'])
def compare_sql():
    try:
        data = request.json
        sql1 = data.get('sql1', '')
        sql2 = data.get('sql2', '')

        result = compare_sql_structure(sql1, sql2)
        return jsonify(result)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/autocomplete', methods=['GET'])
def autocomplete():
    schema = load_schema()
    keywords = [
        'SELECT', 'FROM', 'WHERE', 'AND', 'OR', 'NOT', 'IN', 'LIKE', 'BETWEEN',
        'IS', 'NULL', 'ORDER', 'BY', 'ASC', 'DESC', 'GROUP', 'HAVING', 'JOIN',
        'LEFT', 'RIGHT', 'INNER', 'OUTER', 'ON', 'AS', 'COUNT', 'SUM', 'AVG',
        'MAX', 'MIN', 'DISTINCT', 'LIMIT', 'OFFSET', 'INSERT', 'INTO', 'VALUES',
        'UPDATE', 'SET', 'DELETE', 'CREATE', 'TABLE', 'ALTER', 'DROP', 'INDEX',
        'PRIMARY', 'KEY', 'FOREIGN', 'REFERENCES', 'UNIQUE', 'DEFAULT',
        'AUTO_INCREMENT', 'COMMENT', 'ENGINE', 'CHARSET', 'COLLATE'
    ]

    tables = list(schema.keys())
    columns = []
    for table_name, cols in schema.items():
        for col in cols:
            columns.append(f"{table_name}.{col['name']}")
            columns.append(col['name'])

    suggestions = keywords + tables + list(set(columns))
    return jsonify({'suggestions': suggestions})


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
