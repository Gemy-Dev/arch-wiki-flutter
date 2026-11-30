"""arch-wiki Flutter scanner.

Scans a Flutter project (any state management: BLoC/Cubit, Riverpod, Provider,
GetX, MobX, Stacked, plain StatefulWidget) and its backend (Supabase or
Firebase, plus plain REST via dio/http/retrofit) and returns a manifest dict
that flutter_html.py renders.

Standard library only (Python 3.9+). Regex based: it reads source text, it does
not run the Dart analyzer, so treat results as a map, not as ground truth.
"""
import base64
import datetime
import json
import os
import re

SKIP_DIRS = {'.dart_tool', 'build', '.git', '.idea', '.vscode', 'node_modules', 'ios', 'android',
             'macos', 'linux', 'windows', 'web', '.fvm', '.symlinks', 'Pods', 'coverage', '.firebase'}
GENERATED_SUFFIXES = ('.g.dart', '.freezed.dart', '.gr.dart', '.config.dart', '.mocks.dart',
                      '.gen.dart', '.chopper.dart', '.mapper.dart')

# --------------------------------------------------------------------------- packages

STATE_PACKAGES = [
    ('flutter_bloc', 'BLoC / Cubit'), ('bloc', 'BLoC / Cubit'), ('hydrated_bloc', 'BLoC / Cubit'),
    ('hooks_riverpod', 'Riverpod'), ('flutter_riverpod', 'Riverpod'), ('riverpod', 'Riverpod'),
    ('riverpod_annotation', 'Riverpod'), ('provider', 'Provider'), ('get', 'GetX'),
    ('mobx', 'MobX'), ('flutter_mobx', 'MobX'), ('stacked', 'Stacked'), ('signals', 'Signals'),
    ('signals_flutter', 'Signals'),
    ('flutter_redux', 'Redux'), ('redux', 'Redux'), ('states_rebuilder', 'States Rebuilder'),
]
BACKEND_PACKAGES = {
    'supabase_flutter': 'Supabase', 'supabase': 'Supabase',
    'firebase_core': 'Firebase', 'cloud_firestore': 'Firebase', 'firebase_auth': 'Firebase',
    'firebase_database': 'Firebase', 'firebase_storage': 'Firebase', 'cloud_functions': 'Firebase',
    'appwrite': 'Appwrite', 'pocketbase': 'PocketBase', 'parse_server_sdk_flutter': 'Parse',
}
CATEGORY_PACKAGES = {
    'routing': ['go_router', 'auto_route', 'beamer', 'routemaster', 'fluro', 'get'],
    'di': ['get_it', 'injectable', 'kiwi', 'get'],
    'network': ['dio', 'http', 'retrofit', 'chopper', 'graphql_flutter', 'graphql', 'grpc'],
    'localStorage': ['shared_preferences', 'hive', 'hive_flutter', 'isar', 'drift', 'sqflite', 'objectbox',
                     'flutter_secure_storage', 'get_storage', 'sembast'],
    'codegen': ['freezed', 'json_serializable', 'build_runner', 'riverpod_generator', 'injectable_generator',
                'auto_route_generator', 'retrofit_generator', 'mobx_codegen', 'hive_generator'],
    'payments': ['pay', 'flutter_stripe', 'paymob', 'paymob_payment', 'purchases_flutter', 'in_app_purchase',
                 'moyasar', 'flutter_paystack'],
    'notifications': ['firebase_messaging', 'onesignal_flutter', 'flutter_local_notifications', 'awesome_notifications'],
    'analytics': ['firebase_analytics', 'firebase_crashlytics', 'sentry_flutter', 'mixpanel_flutter', 'amplitude_flutter'],
    'localization': ['easy_localization', 'intl', 'flutter_localizations', 'slang'],
}


def _read(path):
    try:
        with open(path, encoding='utf-8', errors='ignore') as f:
            return f.read()
    except OSError:
        return ''


def parse_pubspec(path):
    """Tiny YAML subset reader for pubspec.yaml (top-level scalars + dependency maps)."""
    out = {'name': None, 'description': None, 'version': None, 'sdk': None, 'flutterSdk': None,
           'dependencies': {}, 'dev_dependencies': {}, 'paths': {}}
    section, sub = None, None
    for raw in _read(path).splitlines():
        line = raw.split(' #')[0].rstrip()
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        if indent == 0:
            sub = None
            m = re.match(r'([\w_]+):\s*(.*)$', stripped)
            if not m:
                continue
            key, val = m.group(1), m.group(2).strip().strip('"\'')
            section = key
            if key in ('name', 'description', 'version') and val:
                out[key] = val
            continue
        m = re.match(r'([\w_]+):\s*(.*)$', stripped)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip().strip('"\'')
        if section == 'environment' and indent <= 4:
            if key == 'sdk':
                out['sdk'] = val
            elif key == 'flutter':
                out['flutterSdk'] = val
        elif section in ('dependencies', 'dev_dependencies'):
            if indent <= 2:
                sub = key
                inline_flutter_sdk = key == 'flutter' and bool(re.search(r'\bsdk\s*:\s*flutter\b', val))
                out[section][key] = 'sdk' if key == 'flutter' and (not val or inline_flutter_sdk) else (val or 'path/git')
            elif sub and key == 'version' and val:
                out[section][sub] = val
            elif sub and key == 'path' and val and section == 'dependencies':
                out['paths'][sub] = val
                out[section][sub] = 'path: ' + val
    return out


# --------------------------------------------------------------------------- dart lexing

def _skip_string(code, i):
    """Index just past the Dart string literal starting at i (handles r'', triple quotes, ${...})."""
    n, c = len(code), code[i]
    raw = i > 0 and code[i - 1] == 'r'
    triple = code.startswith(c * 3, i)
    q = c * 3 if triple else c
    j = i + len(q)
    while j < n:
        ch = code[j]
        if not raw and ch == '\\':
            j += 2
            continue
        if not raw and ch == '$' and j + 1 < n and code[j + 1] == '{':
            depth, j = 1, j + 2
            while j < n and depth:
                if code[j] in ('"', "'"):
                    j = _skip_string(code, j)
                    continue
                if code[j] == '{':
                    depth += 1
                elif code[j] == '}':
                    depth -= 1
                j += 1
            continue
        if code.startswith(q, j):
            return j + len(q)
        if not triple and ch == '\n':
            return j
        j += 1
    return n


def strip_dart(code):
    """Return (no_comments, structure) where structure also blanks string contents.

    Both keep the original length so offsets line up with the source.
    """
    n = len(code)
    nc = list(code)
    st = list(code)
    i = 0
    while i < n:
        c = code[i]
        nxt = code[i + 1] if i + 1 < n else ''
        if c == '/' and nxt == '/':
            j = code.find('\n', i)
            j = n if j == -1 else j
            for k in range(i, j):
                nc[k] = ' '; st[k] = ' '
            i = j
            continue
        if c == '/' and nxt == '*':
            depth, j = 1, i + 2
            while j < n and depth:
                if code.startswith('/*', j):
                    depth += 1; j += 2
                elif code.startswith('*/', j):
                    depth -= 1; j += 2
                else:
                    j += 1
            for k in range(i, j):
                if code[k] != '\n':
                    nc[k] = ' '; st[k] = ' '
            i = j
            continue
        if c in ('"', "'"):
            end = _skip_string(code, i)
            q = 3 if code.startswith(c * 3, i) else 1
            for k in range(i + q, max(i + q, end - q)):
                if code[k] != '\n':
                    st[k] = ' '
            i = end
            continue
        i += 1
    return ''.join(nc), ''.join(st)


def match_brace(struct, open_idx, opener='{', closer='}'):
    depth = 0
    for k in range(open_idx, len(struct)):
        ch = struct[k]
        if ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return k
    return len(struct) - 1


CLASS_RE = re.compile(r'\b((?:abstract|sealed|final|base|interface|mixin)\s+)*class\s+([A-Za-z_]\w*)')
ANNOT_RE = re.compile(r'@(\w+)')


def parse_classes(src, nc, st):
    classes = []
    for m in CLASS_RE.finditer(st):
        name = m.group(2)
        brace = st.find('{', m.end())
        semi = st.find(';', m.end())
        if brace == -1 or (semi != -1 and semi < brace):  # e.g. `class A = B with C;`
            continue
        header = re.sub(r'\s+', ' ', nc[m.end():brace]).strip()
        ext = re.search(r'\bextends\s+(.+?)(?=\bwith\b|\bimplements\b|$)', header)
        wth = re.search(r'\bwith\s+(.+?)(?=\bimplements\b|$)', header)
        imp = re.search(r'\bimplements\s+(.+)$', header)
        end = match_brace(st, brace)
        look = nc[max(0, m.start() - 240):m.start()]
        last_semi = max(look.rfind(';'), look.rfind('}'))
        annots = ANNOT_RE.findall(look[last_semi + 1:])
        classes.append({
            'name': name,
            'abstract': bool(m.group(1) and 'abstract' in m.group(1)),
            'extends': ext.group(1).strip() if ext else '',
            'with': wth.group(1).strip() if wth else '',
            'implements': imp.group(1).strip() if imp else '',
            'annotations': annots,
            'start': m.start(), 'bodyStart': brace, 'end': end,
            'line': src.count('\n', 0, m.start()) + 1,
        })
    return classes


def parse_enums(src, nc, st):
    enums = []
    for m in re.finditer(r'\benum\s+(\w+)[^{]*\{', st):
        brace = st.find('{', m.start())
        end = match_brace(st, brace)
        if end < 0:
            continue
        body = nc[brace + 1:end]
        values = [v.group(1) for v in re.finditer(r'(?:^|,)\s*([A-Za-z_]\w*)\s*(?=,|\(|$)', body)]
        enums.append({'name': m.group(1), 'values': values,
                      'start': m.start(), 'end': end,
                      'line': src.count('\n', 0, m.start()) + 1})
    return enums


def _generic_args(text):
    m = re.search(r'<(.+)>', text)
    if not m:
        return []
    parts, depth, cur = [], 0, ''
    for ch in m.group(1):
        if ch == '<':
            depth += 1
        elif ch == '>':
            depth -= 1
        if ch == ',' and depth == 0:
            parts.append(cur.strip()); cur = ''
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


# --------------------------------------------------------------------------- classification

WIDGET_BASES = ('StatelessWidget', 'StatefulWidget', 'ConsumerWidget', 'ConsumerStatefulWidget', 'HookWidget',
                'HookConsumerWidget', 'StatefulHookWidget', 'StatefulHookConsumerWidget', 'GetView', 'GetWidget',
                'StatelessObserverWidget', 'ViewModelBuilderWidget', 'StackedView', 'Observer')
SCREEN_SUFFIX = re.compile(r'(Screen|Page|Scaffold)$')
REPO_SUFFIX = re.compile(r'(Repository|RepositoryImpl|Repo|RepoImpl|Service|ServiceImpl|DataSource|Datasource|'
                         r'DataSourceImpl|RemoteDataSource|LocalDataSource|Api|ApiClient|ApiService|Client|Gateway|Dao)$')
USECASE_SUFFIX = re.compile(r'(UseCase|Usecase|Interactor)$')
MODEL_SUFFIX = re.compile(r'(Model|Entity|Dto|DTO|Response|Request)$')


def state_kind(cls):
    ext, wth, name = cls['extends'], cls['with'], cls['name']
    if re.match(r'(Hydrated)?Bloc\s*<', ext): return 'Bloc'
    if re.match(r'(Hydrated)?Cubit\s*<', ext): return 'Cubit'
    if re.match(r'StateNotifier\s*<', ext): return 'StateNotifier (Riverpod)'
    if re.match(r'(Auto\w*|Family\w*)?(Async|Stream)?Notifier\s*<', ext): return 'Notifier (Riverpod)'
    if ext.startswith('_$') and any(a in ('riverpod', 'Riverpod') for a in cls['annotations']):
        return 'Riverpod generator'
    if 'ChangeNotifier' in ext or 'ChangeNotifier' in wth: return 'ChangeNotifier (Provider)'
    if re.match(r'(GetxController|GetxService|FullLifeCycleController|SuperController)', ext): return 'GetX controller'
    if re.search(r'\bStore\b', wth) and name.startswith('_'): return 'MobX store'
    if re.match(r'(BaseViewModel|ReactiveViewModel|FutureViewModel|StreamViewModel|IndexTrackingViewModel)', ext):
        return 'Stacked ViewModel'
    if re.match(r'ValueNotifier\s*<', ext): return 'ValueNotifier'
    return None


def classify(cls, path=''):
    name, ext = cls['name'], cls['extends']
    if re.search(r'/(?:domain/)?entities/', '/' + path.replace('\\\\', '/') + '/'):
        return 'model', 'domain entity'
    sk = state_kind(cls)
    if sk:
        return 'state', sk
    base = re.split(r'[<\s]', ext)[0] if ext else ''
    if base in WIDGET_BASES or base.startswith('State') and ext.startswith('State<'):
        if base == 'State' or ext.startswith('State<') or ext.startswith('ConsumerState<'):
            return 'widgetState', None
        if (SCREEN_SUFFIX.search(name) and not name.startswith('_')) or 'RoutePage' in cls['annotations']:
            return 'screen', base
        return 'widget', base
    if ext.startswith('ConsumerState<'):
        return 'widgetState', None
    if 'RoutePage' in cls['annotations']:
        return 'screen', base or 'Widget'
    if USECASE_SUFFIX.search(name):
        return 'usecase', None
    if REPO_SUFFIX.search(name) and not name.endswith('Exception'):
        return 'repository', 'interface' if cls['abstract'] else 'implementation'
    if 'freezed' in cls['annotations'] or 'JsonSerializable' in cls['annotations'] or MODEL_SUFFIX.search(name):
        return 'model', None
    if re.search(r'(State|Event)$', name):
        return 'stateClass', None
    return 'other', None


VALUE_NOTIFIER_RE = re.compile(
    r'\b(?:final|late\s+final|var)\s+ValueNotifier\s*<([^>]+)>\s+(\w+)\s*=\s*ValueNotifier\s*\('
)

PROVIDER_DEF_RE = re.compile(
    r'(?:^|\n)\s*(?:final|const|var|late\s+final)\s+(?:[\w<>?, ]+\s+)?(\w+)\s*=\s*'
    r'((?:\w+)?Provider)((?:\.\w+)*)\s*(?:<([^=;]*?)>)?\s*\(')
RIVERPOD_FN_RE = re.compile(r'@(?:riverpod|Riverpod\([^)]*\))\s+(?:[\w<>?, ]+\s+)?(\w+)\s*\(')
SIGNAL_DEF_RE = re.compile(
    r'(?:^|\n)\s*(?:final|const|var|late\s+final)\s+(\w+)\s*=\s*'
    r'(?:signal|Signal|computed|Computed)\s*(?:<([^=;]*?)>)?\s*\(')
REDUX_STORE_RE = re.compile(
    r'(?:^|\n)\s*(?:final|var|late\s+final)\s+(\w+)\s*=\s*Store\s*<([^=;]*?)>\s*\(')
STATES_REBUILDER_RE = re.compile(
    r'(?:^|\n)\s*(?:final|var|late\s+final)\s+(\w+)\s*=\s*RM\.(inject|injectFuture|injectStream)'
    r'\s*(?:<([^=;]*?)>)?\s*\(')


def lower_camel(name):
    return name[:1].lower() + name[1:] if name else name


# --------------------------------------------------------------------------- backend calls in Dart

def _chain(st_text, nc_text, start, limit=600):
    """Return the method chain text following `start` up to the statement end."""
    depth, k, end = 0, start, min(len(st_text), start + limit)
    while k < end:
        ch = st_text[k]
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth -= 1
            if depth < 0:
                break
        elif ch == ';' and depth <= 0:
            break
        k += 1
    return nc_text[start:k]


def _ops(chain, names):
    return [o for o in names if re.search(r'\.' + o + r'\s*(?:<[^>]*>)?\(', chain)]


GEN_RET = r'(?:Future|Stream|FutureOr)<(?:[^<>]|<(?:[^<>]|<[^<>]*>)*>)*>'
SB_OPS = ['select', 'insert', 'update', 'upsert', 'delete', 'stream']
FS_OPS = ['get', 'set', 'add', 'update', 'delete', 'snapshots']


def scan_calls(nc, st, has):
    calls = []

    def add(kind, target, ops=None, pos=0, extra=None):
        d = {'kind': kind, 'target': target, 'ops': ops or [], 'pos': pos}
        if extra:
            d.update(extra)
        calls.append(d)

    if has.get('supabase'):
        for m in re.finditer(r'\.from\(\s*([\'"])([\w\-\.]+)\1\s*\)|\.from\(\s*([A-Za-z_][\w\.]*)\s*\)', nc):
            before = nc[max(0, m.start() - 40):m.start()]
            target = m.group(2) or m.group(3)
            chain = _chain(st, nc, m.end())
            if 'storage' in before:
                add('storage', target, _ops(chain, ['upload', 'uploadBinary', 'download', 'remove', 'getPublicUrl',
                                                    'createSignedUrl', 'list', 'update', 'move']), m.start())
            else:
                ops = _ops(chain, SB_OPS) or ['select']
                filters = sorted(set(re.findall(r'\.(?:eq|neq|gt|gte|lt|lte|like|ilike|in_|inFilter|contains|match)'
                                                r'\(\s*[\'"](\w+)', chain)))
                add('table', target, ops, m.start(), {'filters': filters, 'dynamic': m.group(3) is not None})
        for m in re.finditer(r'\.rpc\(\s*[\'"]([\w\-]+)', nc):
            add('rpc', m.group(1), [], m.start())
        for m in re.finditer(r'functions\.invoke\(\s*[\'"]([\w\-/]+)', nc):
            add('edgeFunction', m.group(1), [], m.start())
        for m in re.finditer(r'\.channel\(\s*[\'"]([^\'"]+)', nc):
            add('realtime', m.group(1), [], m.start())
        for m in re.finditer(r'\.auth\.(signInWithPassword|signUp|signInWithOtp|signInWithOAuth|signOut|verifyOTP|'
                             r'resetPasswordForEmail|updateUser|signInWithIdToken|signInAnonymously|refreshSession|'
                             r'onAuthStateChange)\b', nc):
            add('auth', m.group(1), [], m.start())

    if has.get('firebase'):
        consumed = -1
        for m in re.finditer(r'\.(collection|collectionGroup)\(\s*[\'"]([^\'"]+)[\'"]\s*\)', nc):
            if m.start() < consumed:
                continue
            chain = _chain(st, nc, m.end())
            consumed = m.end() + len(chain)
            path = m.group(2)
            sub = re.findall(r'\.collection\(\s*[\'"]([^\'"]+)', chain)
            if sub:
                path = path + '/{id}/' + '/{id}/'.join(sub)
            add('collection', path, _ops(chain, FS_OPS) or ['ref'], m.start(),
                {'group': m.group(1) == 'collectionGroup'})
        # Firestore also permits root document references via firestore.doc('users/id')
        # without a preceding collection('users') call.
        for m in re.finditer(r'\.doc\(\s*([\'"])([^\'"]+)\1\s*\)', nc):
            prefix = nc[max(0, m.start() - 180):m.start()]
            if re.search(r'\.collection(?:Group)?\(\s*[\'"][^\'"]+[\'"]\s*\)(?:\s*\.doc\([^)]*\))*\s*$', prefix):
                continue
            segments = [part for part in m.group(2).strip('/').split('/') if part]
            if not segments or len(segments) % 2:
                continue
            normalized = list(segments)
            normalized[1::2] = ['{id}'] * len(normalized[1::2])
            document_path = '/'.join(normalized)
            collection_path = '/'.join(normalized[:-1])
            chain = _chain(st, nc, m.end())
            add('collection', collection_path, _ops(chain, FS_OPS) or ['ref'], m.start(),
                {'document': document_path, 'group': False})

        for m in re.finditer(r'httpsCallable(?:FromUrl)?\(\s*[\'"]([^\'"]+)', nc):
            add('cloudFunction', m.group(1), [], m.start())
        storage_ref_re = re.compile(
            r'(FirebaseStorage[\w\.\(\)]*|storage[\w\.\(\)]*)\.ref\(\s*(?:([\'"])([^\'"]*)\2)?\s*\)')
        for m in storage_ref_re.finditer(nc):
            chain = _chain(st, nc, m.end())
            segments = [m.group(3)] if m.group(3) else []
            for child in re.finditer(r'\.child\(\s*(?:([\'"])([^\'"]+)\1|([A-Za-z_]\w*))\s*\)', chain):
                segment = child.group(2) or '{id}'
                segment = re.sub(r'\$\{?\w+\}?', '{id}', segment)
                segments.append(segment.strip('/'))
            path = '/'.join(part for part in segments if part) or '/'
            ops = _ops(chain, ['putFile', 'putData', 'putString', 'getDownloadURL', 'getMetadata',
                               'delete', 'listAll', 'list', 'writeToFile'])
            add('storage', path, ops, m.start())
        database_ref_re = re.compile(
            r'(FirebaseDatabase[\w\.\(\)]*)\.ref\(\s*(?:([\'"])([^\'"]*)\2)?\s*\)')
        for m in database_ref_re.finditer(nc):
            chain = _chain(st, nc, m.end())
            segments = [m.group(3)] if m.group(3) else []
            for child in re.finditer(r'\.child\(\s*(?:([\'"])([^\'"]+)\1|([A-Za-z_]\w*))\s*\)', chain):
                segment = child.group(2) or '{id}'
                segment = re.sub(r'\$\{?\w+\}?', '{id}', segment)
                segments.append(segment.strip('/'))
            path = '/'.join(part for part in segments if part) or '/'
            ops = _ops(chain, ['set', 'update', 'remove', 'get', 'once', 'onValue', 'onChildAdded',
                               'onChildChanged', 'onChildRemoved', 'onChildMoved', 'onDisconnect'])
            add('rtdb', path, ops, m.start())
        for m in re.finditer(r'\.(signInWithEmailAndPassword|createUserWithEmailAndPassword|signInWithCredential|'
                             r'signInWithPhoneNumber|verifyPhoneNumber|signInAnonymously|sendPasswordResetEmail|'
                             r'signInWithProvider|signInWithPopup|authStateChanges)\(', nc):
            add('auth', m.group(1), [], m.start())
        if re.search(r'\.signOut\(', nc) and 'FirebaseAuth' in nc:
            add('auth', 'signOut', [], nc.find('.signOut('))
        for m in re.finditer(r'FirebaseMessaging\.(instance|onMessage\w*)', nc):
            add('messaging', 'FCM', [], m.start())
            break

    for m in re.finditer(r'\b(\w*(?:[dD]io|[cC]lient|[aA]pi|http))\s*\.\s*(get|post|put|patch|delete)\s*'
                         r'(?:<(?:[^<>]|<[^<>]*>)*>)?\(\s*(?:Uri\.parse\(\s*)?([\'"])([^\'"]+)\3', nc):
        add('rest', m.group(4), [m.group(2).upper()], m.start())
    if re.search(r'package:(dio|http|chopper)/', nc):
        seen_pos = {c['pos'] for c in calls}
        for m in re.finditer(r'\.(get|post|put|patch|delete)\s*(?:<(?:[^<>]|<[^<>]*>)*>)?\(\s*(?:Uri\.parse\(\s*)?'
                             r'([\'"])((?:https?://|/|\$\{?\w*[bB]ase)[^\'"]*)\2', nc):
            if not any(abs(m.start() - p) < 80 for p in seen_pos):
                add('rest', m.group(3), [m.group(1).upper()], m.start())
    # Include custom client wrappers when the endpoint is a variable or constant.
    for m in re.finditer(r'\b(\w*(?:[dD]io|[cC]lient|[aA]pi|http))\s*\.\s*(get|post|put|patch|delete)\s*'
                         r'(?:<(?:[^<>]|<[^<>]*>)*>)?\(\s*([^,\n)]*)', nc):
        if not any(c['pos'] == m.start() for c in calls):
            add('rest', m.group(3).strip() or 'dynamic endpoint', [m.group(2).upper()], m.start())
    for m in re.finditer(r'Uri\.https?\(\s*[^,()]+,\s*[\'"]([^\'"]+)', nc):
        after = nc[m.end():m.end() + 400]
        verb = re.search(r'\.(get|post|put|patch|delete)(?:Uri)?\s*(?:<(?:[^<>]|<[^<>]*>)*>)?\(', after)
        add('rest', '/' + m.group(1).lstrip('/'), [verb.group(1).upper() if verb else 'GET'], m.start())
    for m in re.finditer(r'@(GET|POST|PUT|PATCH|DELETE)\(\s*[\'"]([^\'"]+)', nc):
        add('rest', m.group(2), [m.group(1)], m.start())
    return calls


# --------------------------------------------------------------------------- routes & navigation

def scan_routes(nc, st):
    routes = []
    spans = []
    for m in re.finditer(r'\bGoRoute\s*\(', st):
        op = st.find('(', m.start())
        end = match_brace(st, op, '(', ')')
        spans.append((op, end))
    for (op, end) in spans:
        body = nc[op:end]
        inner = [s for s in spans if s[0] > op and s[1] < end]
        own = body
        for s in inner:  # drop nested routes from this route's own text
            own = own.replace(nc[s[0]:s[1]], '')
        path = re.search(r'\bpath\s*:\s*(?:([\'"])([^\'"]*)\1|([\w\.]+))', own)
        name = re.search(r'\bname\s*:\s*(?:([\'"])([^\'"]*)\1|([\w\.]+))', own)
        target = re.search(r'(?:builder|pageBuilder)\s*:[^\n]*?=>\s*(?:const\s+)?(?:\w+Page\s*\(\s*(?:[^)]*child\s*:)?\s*)?'
                           r'(?:const\s+)?([A-Z]\w+)\s*\(', own, re.S) or \
            re.search(r'(?:const\s+)?([A-Z]\w*(?:Screen|Page|View))\s*\(', own)
        parent = None
        for s in spans:
            if s[0] < op and s[1] > end and (parent is None or s[0] > parent[0]):
                parent = s
        routes.append({'lib': 'go_router', 'path': (path.group(2) if path and path.group(2) is not None
                                                    else (path.group(3) if path else '')),
                       'name': (name.group(2) or name.group(3)) if name else None,
                       'target': target.group(1) if target else None, '_span': (op, end), '_parent': parent})
    by_span = {r['_span']: r for r in routes}

    def full(r):
        p = r['path'] or ''
        if r['_parent'] and not p.startswith('/') and r['_parent'] in by_span:
            base = full(by_span[r['_parent']]).rstrip('/')
            return f"{base}/{p}" if p else base
        return p
    for r in routes:
        r['fullPath'] = full(r)

    typed_routes = []
    for m in re.finditer(r'\bTypedGoRoute<(\w+)>\s*\(', st):
        op = st.find('(', m.start())
        end = match_brace(st, op, '(', ')')
        if end < 0:
            continue
        body = nc[op:end]
        path_match = re.search(r'\bpath\s*:\s*[\'"]([^\'"]*)', body)
        route_class = m.group(1)
        target = route_class
        class_match = re.search(r'\bclass\s+' + re.escape(route_class) + r'\b', st)
        if class_match:
            class_open = st.find('{', class_match.end())
            class_end = match_brace(st, class_open, '{', '}') if class_open >= 0 else -1
            if class_end > class_open:
                class_body = nc[class_open:class_end]
                built = re.search(r'\bbuild\s*\([^)]*\)\s*=>\s*(?:const\s+)?([A-Z]\w+)\s*\(', class_body)
                if not built:
                    built = re.search(r'\breturn\s+(?:const\s+)?([A-Z]\w+)\s*\(', class_body)
                if built:
                    target = built.group(1)
        typed_routes.append({'span': (op, end), 'path': path_match.group(1) if path_match else '',
                             'routeClass': route_class, 'target': target, 'parent': None})

    for route in typed_routes:
        parents = [p for p in typed_routes if p['span'][0] < route['span'][0]
                   and p['span'][1] > route['span'][1]]
        if parents:
            route['parent'] = max(parents, key=lambda p: p['span'][0])

    def typed_full(route):
        path = route['path'] or ''
        if route['parent'] and not path.startswith('/'):
            base = typed_full(route['parent']).rstrip('/')
            return f"{base}/{path}" if path else base
        return path

    for route in typed_routes:
        full_path = typed_full(route)
        routes.append({'lib': 'go_router', 'path': route['path'], 'fullPath': full_path,
                       'name': route['routeClass'], 'target': route['target']})

    for m in re.finditer(r'\bAutoRoute\s*\(', st):
        end = match_brace(st, st.find('(', m.start()), '(', ')')
        body = nc[m.start():end]
        page = re.search(r'page\s*:\s*(\w+?)Route\.page', body) or re.search(r'page\s*:\s*(\w+)', body)
        path = re.search(r'path\s*:\s*(?:[\'"]([^\'"]*)[\'"]|([\w\.]+))', body)
        target = page.group(1) if page else None
        auto_path = (path.group(1) or path.group(2)) if path else ''
        routes.append({'lib': 'auto_route', 'path': auto_path, 'fullPath': auto_path,
                       'name': (target + 'Route') if target else None, 'target': target})
    for m in re.finditer(r'\bGetPage\s*\(', st):
        end = match_brace(st, st.find('(', m.start()), '(', ')')
        body = nc[m.start():end]
        name = re.search(r'name\s*:\s*(?:[\'"]([^\'"]*)|([\w\.]+))', body)
        target = re.search(r'page\s*:\s*\(\s*\)\s*=>\s*(?:const\s+)?([A-Z]\w*)', body)
        p = (name.group(1) or name.group(2)) if name else ''
        routes.append({'lib': 'GetX', 'path': p, 'fullPath': p, 'name': p, 'target': target.group(1) if target else None})
    for m in re.finditer(r'[\'"](/[^\'"]*)[\'"]\s*:\s*\([^)]*\)\s*=>\s*(?:const\s+)?([A-Z]\w*)\s*\(', nc):
        routes.append({'lib': 'Navigator', 'path': m.group(1), 'fullPath': m.group(1), 'name': None, 'target': m.group(2)})
    # Named route maps may use a RouteList constant as the key.
    for m in re.finditer(r'([A-Z_]\w*\.[A-Za-z_]\w*)\s*:\s*\([^)]*\)\s*=>\s*(?:const\s+)?([A-Z]\w+)\s*\(', nc):
        routes.append({'lib': 'Navigator', 'path': m.group(1), 'fullPath': m.group(1),
                       'name': None, 'target': m.group(2)})
    for m in re.finditer(r'case\s+[\'"](/[^\'"]*)[\'"]\s*:', nc):
        seg = nc[m.end():m.end() + 400]
        t = re.search(r'(?:const\s+)?([A-Z]\w*(?:Screen|Page|View))\s*\(', seg)
        routes.append({'lib': 'onGenerateRoute', 'path': m.group(1), 'fullPath': m.group(1), 'name': None,
                       'target': t.group(1) if t else None})
    for r in routes:
        r.pop('_span', None); r.pop('_parent', None)
    return routes


NAV_RE = [
    (re.compile(r'\.(?:go|push|replace)\(\s*([A-Z]\w*\.\w+)\s*\)'), 'constant'),
    (re.compile(r'\.(?:goNamed|pushNamed|replaceNamed|pushReplacementNamed)\(\s*([A-Z]\w*\.\w+)\s*\)'), 'constant'),
    (re.compile(r'Navigator\.(?:of\([^)]*\)\.)?(?:pushNamed|pushReplacementNamed|pushNamedAndRemoveUntil|popAndPushNamed)'
                r'\(\s*(?:context\s*,\s*)?([A-Z]\w*\.\w+)'), 'constant'),
    (re.compile(r'Get\.(?:toNamed|offNamed|offAllNamed)\(\s*([A-Z]\w*\.\w+)\s*\)'), 'constant'),
    (re.compile(r'\.(?:go|push|replace|pushReplacement)\(\s*[\'"]([^\'"]+)'), 'path'),
    (re.compile(r'\.(?:goNamed|pushNamed|replaceNamed|pushReplacementNamed)\(\s*[\'"]([^\'"]+)'), 'name'),
    (re.compile(r'Navigator\.(?:of\([^)]*\)\.)?(?:pushNamed|pushReplacementNamed|pushNamedAndRemoveUntil|popAndPushNamed)'
                r'\(\s*(?:context\s*,\s*)?[\'"]([^\'"]+)'), 'path'),
    (re.compile(r'Get\.(?:toNamed|offNamed|offAllNamed)\(\s*[\'"]([^\'"]+)'), 'path'),
    (re.compile(r'(?:MaterialPageRoute|CupertinoPageRoute)\s*\([^;]*?=>\s*(?:const\s+)?([A-Z]\w+)\s*\(', re.S), 'class'),
    (re.compile(r'PageRouteBuilder\s*\([^;]*?child\s*:\s*(?:const\s+)?([A-Z]\w+)\s*\(', re.S), 'class'),
    (re.compile(r'\b([A-Z]\w*(?:Page|Screen|View))\.(?:route|go|push)\s*\('), 'class'),
    (re.compile(r'Get\.(?:to|off|offAll)\(\s*\(\s*\)\s*=>\s*(?:const\s+)?([A-Z]\w+)'), 'class'),
    (re.compile(r'\.(?:go|push|replace)\(\s*(?:const\s+)?([A-Z]\w*Route)\s*\([^)]*\)\.location'), 'class'),
    (re.compile(r'\.(?:push|replace|navigate)\(\s*(?:const\s+)?([A-Z]\w+)Route\s*\('), 'autoroute'),
]


def scan_navigation(nc):
    out = []
    for rx, kind in NAV_RE:
        for m in rx.finditer(nc):
            out.append((kind, m.group(1), m.start()))
    return out


# --------------------------------------------------------------------------- supabase project files

def _split_top(s):
    parts, depth, cur, q = [], 0, '', None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
            continue
        if ch in "'\"":
            q = ch
        elif ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        if ch == ',' and depth == 0:
            parts.append(cur.strip()); cur = ''
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _sql_statements(sql):
    sql = re.sub(r'--[^\n]*', '', sql)
    sql = re.sub(r'/\*.*?\*/', '', sql, flags=re.S)
    out, cur, depth, q, dollar = [], '', 0, None, None
    i = 0
    while i < len(sql):
        ch = sql[i]
        if dollar:
            if sql.startswith(dollar, i):
                cur += dollar; i += len(dollar); dollar = None; continue
            cur += ch; i += 1; continue
        if q:
            cur += ch
            if ch == q:
                q = None
            i += 1; continue
        m = re.match(r'\$\w*\$', sql[i:])
        if m:
            dollar = m.group(0); cur += dollar; i += len(dollar); continue
        if ch == "'":
            q = ch
        elif ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        if ch == ';' and depth <= 0:
            if cur.strip():
                out.append(cur.strip())
            cur = ''
        else:
            cur += ch
        i += 1
    if cur.strip():
        out.append(cur.strip())
    return out


def _ident(s):
    s = s.strip().strip('"')
    return s.split('.')[-1].strip('"')


def _paren_after(text, keyword):
    m = re.search(keyword + r'\s*\(', text, re.I)
    if not m:
        return None
    start = m.end() - 1
    depth = 0
    for k in range(start, len(text)):
        if text[k] == '(':
            depth += 1
        elif text[k] == ')':
            depth -= 1
            if depth == 0:
                return re.sub(r'\s+', ' ', text[start + 1:k]).strip()
    return None


def scan_supabase_project(root):
    sb = {'present': False, 'projectId': None, 'migrations': [], 'tables': {}, 'functions': [], 'triggers': [],
          'buckets': [], 'edgeFunctions': [], 'views': []}
    sdir = os.path.join(root, 'supabase')
    sql_files = []
    for base in ('supabase', 'database', 'db', 'sql', 'backend/supabase'):
        b = os.path.join(root, base)
        if os.path.isdir(b):
            for r, ds, fs in os.walk(b):
                ds[:] = [d for d in ds if d not in ('functions', 'node_modules', '.temp')]
                for f in sorted(fs):
                    if f.endswith('.sql'):
                        sql_files.append(os.path.join(r, f))
    if os.path.isdir(sdir) or sql_files:
        sb['present'] = True
    cfg = _read(os.path.join(sdir, 'config.toml'))
    m = re.search(r'project_id\s*=\s*"([^"]+)"', cfg)
    if m:
        sb['projectId'] = m.group(1)
    for path in sorted(sql_files):
        rel = os.path.relpath(path, root).replace('\\', '/')
        sb['migrations'].append(rel)
        for stmt in _sql_statements(_read(path)):
            low = stmt.lower()
            flat = re.sub(r'\s+', ' ', stmt)
            m = re.match(r'create\s+(?:unlogged\s+)?table\s+(?:if\s+not\s+exists\s+)?([\w\."]+)\s*\(', stmt, re.I)
            if m:
                name = _ident(m.group(1))
                body = stmt[stmt.find('(') + 1:stmt.rfind(')')]
                cols = []
                for part in _split_top(body):
                    first = part.split()[0].lower() if part.split() else ''
                    if first in ('constraint', 'primary', 'foreign', 'unique', 'check', 'exclude', 'like'):
                        continue
                    toks = part.split()
                    if len(toks) < 2:
                        continue
                    ref = re.search(r'references\s+([\w\."]+)', part, re.I)
                    cols.append({'name': toks[0].strip('"'), 'type': toks[1],
                                 'pk': 'primary key' in part.lower(),
                                 'notNull': 'not null' in part.lower() or 'primary key' in part.lower(),
                                 'references': _ident(ref.group(1)) if ref else None})
                t = sb['tables'].setdefault(name, {'name': name, 'columns': [], 'rls': False, 'policies': [],
                                                   'file': rel})
                t['columns'] = cols; t['file'] = rel
                continue
            m = re.match(r'alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?([\w\."]+)\s+(.*)$', flat, re.I)
            if m:
                name = _ident(m.group(1))
                t = sb['tables'].setdefault(name, {'name': name, 'columns': [], 'rls': False, 'policies': [],
                                                   'file': rel})
                rest = m.group(2).lower()
                if 'enable row level security' in rest:
                    t['rls'] = True
                if 'disable row level security' in rest:
                    t['rls'] = False
                for am in re.finditer(r'add\s+column\s+(?:if\s+not\s+exists\s+)?"?(\w+)"?\s+([\w\(\)\[\]]+)', m.group(2), re.I):
                    if not any(c['name'] == am.group(1) for c in t['columns']):
                        t['columns'].append({'name': am.group(1), 'type': am.group(2), 'pk': False,
                                             'notNull': False, 'references': None})
                continue
            m = re.match(r'create\s+policy\s+(?:"([^"]+)"|(\w+))\s+on\s+([\w\."]+)(.*)$', flat, re.I | re.S)
            if m:
                name = _ident(m.group(3))
                rest = m.group(4)
                cmd = re.search(r'\bfor\s+(all|select|insert|update|delete)\b', rest, re.I)
                roles = re.search(r'\bto\s+([\w, ]+?)(?=\s+using|\s+with\s+check|$)', rest, re.I)
                t = sb['tables'].setdefault(name, {'name': name, 'columns': [], 'rls': False, 'policies': [],
                                                   'file': rel})
                t['policies'].append({'name': m.group(1) or m.group(2), 'command': (cmd.group(1).upper() if cmd else 'ALL'),
                                      'roles': [r.strip() for r in roles.group(1).split(',')] if roles else ['public'],
                                      'using': _paren_after(rest, r'\busing'),
                                      'withCheck': _paren_after(rest, r'\bwith\s+check'), 'file': rel})
                continue
            m = re.match(r'create\s+(?:or\s+replace\s+)?function\s+([\w\."]+)\s*\((.*?)\)\s*returns\s+(.+?)\s+'
                         r'(?:language|as|security|stable|immutable|volatile|set)\b', flat, re.I | re.S)
            if m:
                sb['functions'].append({'name': _ident(m.group(1)), 'args': m.group(2).strip(),
                                        'returns': m.group(3).strip(),
                                        'securityDefiner': 'security definer' in low, 'file': rel})
                continue
            m = re.match(r'create\s+(?:or\s+replace\s+)?(?:constraint\s+)?trigger\s+(\w+)\s+(before|after|instead\s+of)\s+'
                         r'(.+?)\s+on\s+([\w\."]+).*?execute\s+(?:function|procedure)\s+([\w\."]+)', flat, re.I)
            if m:
                sb['triggers'].append({'name': m.group(1), 'timing': m.group(2).upper(), 'events': m.group(3).upper(),
                                       'table': _ident(m.group(4)), 'function': _ident(m.group(5)), 'file': rel})
                continue
            m = re.match(r'create\s+(?:or\s+replace\s+)?(?:materialized\s+)?view\s+([\w\."]+)', flat, re.I)
            if m:
                sb['views'].append({'name': _ident(m.group(1)), 'file': rel})
                continue
            if re.match(r'insert\s+into\s+storage\.buckets', flat, re.I):
                vals = re.search(r'values\s*(.*)$', flat, re.I | re.S)
                if vals:
                    for bm in re.finditer(r'\(\s*\'([^\']+)\'\s*,\s*\'([^\']+)\'(?:\s*,\s*(true|false))?', vals.group(1), re.I):
                        sb['buckets'].append({'id': bm.group(1), 'name': bm.group(2),
                                              'public': (bm.group(3) or '').lower() == 'true', 'file': rel})
    fdir = os.path.join(sdir, 'functions')
    if os.path.isdir(fdir):
        for name in sorted(os.listdir(fdir)):
            p = os.path.join(fdir, name)
            if not os.path.isdir(p) or name.startswith(('_', '.')):
                continue
            entry = next((os.path.join(p, f) for f in ('index.ts', 'index.js', 'main.ts') if os.path.isfile(os.path.join(p, f))), None)
            if not entry:
                continue
            txt = _read(entry)
            sb['edgeFunctions'].append({
                'name': name, 'file': os.path.relpath(entry, root).replace('\\', '/'),
                'env': sorted(set(re.findall(r'Deno\.env\.get\(\s*[\'"](\w+)', txt))),
                'checksAuth': bool(re.search(r'auth\.getUser|Authorization|verify(?:Jwt|JWT)|jwt', txt)),
                'usesServiceRole': 'SERVICE_ROLE' in txt.upper(),
                'tables': sorted(set(re.findall(r'\.from\(\s*[\'"]([\w\-]+)', txt))),
            })
    sb['tables'] = sorted(sb['tables'].values(), key=lambda t: t['name'])
    return sb


# --------------------------------------------------------------------------- firebase project files

def parse_rules(text, kind):
    """Parse Firestore / Storage security rules into flat {path, ops, condition, line}."""
    rules = []
    nc, st = strip_dart(text)  # same comment/string syntax
    stack = []
    i = 0
    tokens = re.finditer(r'match\s+(/\S*)\s*\{|allow\s+([\w,\s]+?)\s*(?::\s*if\s+(.*?))?;|\}|\{', nc, re.S)
    for t in tokens:
        g = t.group(0)
        if g.startswith('match'):
            stack.append(t.group(1).strip())
        elif g.startswith('allow'):
            path = ''.join(p for p in stack if not p.startswith('/databases/') and not p.startswith('/b/'))
            cond = re.sub(r'\s+', ' ', t.group(3)).strip() if t.group(3) else 'true'
            rules.append({'path': path or '/', 'ops': [o.strip() for o in t.group(2).split(',') if o.strip()],
                          'condition': cond, 'line': text.count('\n', 0, t.start()) + 1})
        elif g == '}':
            if stack:
                stack.pop()
        elif g == '{':
            stack.append('')
    for r in rules:
        r['path'] = re.sub(r'/+', '/', r['path'])
    return rules


def scan_firebase_project(root):
    fb = {'present': False, 'projectId': None, 'services': [], 'firestoreRules': [], 'storageRules': [],
          'rulesFiles': [], 'indexes': 0, 'cloudFunctions': []}
    fj = os.path.join(root, 'firebase.json')
    conf = {}
    if os.path.isfile(fj):
        fb['present'] = True
        try:
            conf = json.loads(_read(fj))
            fb['services'] = sorted(k for k in conf.keys() if k not in ('flutter', 'emulators'))
        except ValueError:
            conf = {}

    def config_entries(service):
        value = conf.get(service, [])
        return value if isinstance(value, list) else [value]

    def configured_paths(service, field):
        return [entry[field] for entry in config_entries(service)
                if isinstance(entry, dict) and isinstance(entry.get(field), str) and entry[field]]
    rc = _read(os.path.join(root, '.firebaserc'))
    m = re.search(r'"default"\s*:\s*"([^"]+)"', rc)
    if m:
        fb['projectId'] = m.group(1)
    opts = _read(os.path.join(root, 'lib', 'firebase_options.dart'))
    if opts:
        fb['present'] = True
        m = re.search(r"projectId:\s*'([^']+)'", opts)
        if m and not fb['projectId']:
            fb['projectId'] = m.group(1)
    for name, key, service in (('firestore.rules', 'firestoreRules', 'firestore'),
                              ('storage.rules', 'storageRules', 'storage')):
        candidates = configured_paths(service, 'rules') + [name, os.path.join('firebase', name)]
        seen = set()
        for cand in candidates:
            normalized = os.path.normpath(cand)
            p = os.path.realpath(os.path.join(root, normalized))
            if normalized in seen or not _is_within(p, root) or not os.path.isfile(p):
                continue
            seen.add(normalized)
            fb[key].extend(parse_rules(_read(p), key))
            fb['rulesFiles'].append(normalized.replace('\\', '/'))

    index_candidates = configured_paths('firestore', 'indexes') + ['firestore.indexes.json']
    for cand in index_candidates:
        p = os.path.realpath(os.path.join(root, os.path.normpath(cand)))
        if _is_within(p, root) and os.path.isfile(p):
            try:
                fb['indexes'] = len(json.loads(_read(p)).get('indexes', []))
            except ValueError:
                pass
            break

    function_sources = configured_paths('functions', 'source') or ['functions']
    for source in dict.fromkeys(function_sources):
        fdir = os.path.realpath(os.path.join(root, source))
        if not _is_within(fdir, root) or not os.path.isdir(fdir):
            continue
        for r, ds, fs in os.walk(fdir):
            ds[:] = [d for d in ds if d not in ('node_modules', 'lib', 'build', 'venv', '__pycache__')]
            for f in fs:
                if not f.endswith(('.ts', '.js', '.py')) or f.endswith('.d.ts') or '.test.' in f or '.spec.' in f:
                    continue
                path = os.path.join(r, f)
                txt = _read(path)
                rel = os.path.relpath(path, root).replace('\\', '/')
                for m in re.finditer(r'exports\.(\w+)\s*=\s*functions(?:\s*\.\s*\w+\([^)]*\))*\s*\.\s*([\w\.]+?)'
                                     r'(?:\(\s*[\'"]([^\'"]*)[\'"]\s*\))?\s*\.\s*(on\w+)', txt):
                    fb['cloudFunctions'].append({'name': m.group(1), 'trigger': f"{m.group(2)}.{m.group(4)}",
                                                 'resource': m.group(3), 'file': rel})
                for m in re.finditer(r'exports\.(\w+)\s*=\s*functions(?:\s*\.\s*\w+\([^)]*\))*\s*\.\s*https\s*\.\s*(onCall|onRequest)', txt):
                    if not any(c['name'] == m.group(1) for c in fb['cloudFunctions']):
                        fb['cloudFunctions'].append({'name': m.group(1), 'trigger': f'https.{m.group(2)}',
                                                     'resource': None, 'file': rel})
                for m in re.finditer(r'export\s+const\s+(\w+)\s*=\s*(onCall|onRequest|onDocument\w+|onSchedule|onObject\w+|'
                                     r'onValue\w+|onMessagePublished|beforeUserCreated|beforeUserSignedIn|onTaskDispatched)'
                                     r'\s*(?:<[^>]*>)?\(\s*(?:[\'"]([^\'"]+)[\'"]|\{[^}]*?(?:document|schedule|ref)\s*:\s*[\'"]([^\'"]+))?', txt):
                    fb['cloudFunctions'].append({'name': m.group(1), 'trigger': m.group(2),
                                                 'resource': m.group(3) or m.group(4), 'file': rel})
                for m in re.finditer(r'@(https_fn\.on_call|https_fn\.on_request|firestore_fn\.on_document_\w+|'
                                     r'scheduler_fn\.on_schedule)\(([^)]*)\)\s*\ndef\s+(\w+)', txt):
                    res = re.search(r'[\'"]([^\'"]+)', m.group(2))
                    fb['cloudFunctions'].append({'name': m.group(3), 'trigger': m.group(1),
                                                 'resource': res.group(1) if res else None, 'file': rel})
        if fb['cloudFunctions']:
            fb['present'] = True
    if fb['firestoreRules'] or fb['storageRules']:
        fb['present'] = True
    return fb


def rule_matches(rule_path, coll_path):
    """Does a rules `match` path cover a collection path like users/{id}/orders?"""
    rp = [s for s in rule_path.strip('/').split('/') if s]
    cp = [s for s in coll_path.strip('/').split('/') if s]
    i = 0
    for seg in rp:
        if seg.startswith('{') and seg.endswith('=**}'):
            return True
        if i >= len(cp):
            return i > 0
        if seg.startswith('{'):
            i += 1
            continue
        if cp[i].startswith('{') or seg == cp[i]:
            i += 1
            continue
        return False
    return i >= len(cp) or (i == len(cp) - 1 and cp[-1].startswith('{'))


# --------------------------------------------------------------------------- feature grouping

FEATURE_DIRS = ('features', 'feature', 'modules', 'module', 'screens', 'pages', 'views', 'presentation', 'ui')
LAYER_DIRS = {'presentation', 'domain', 'data', 'application', 'infrastructure', 'ui', 'view', 'views', 'pages',
              'screens', 'widgets', 'bloc', 'blocs', 'cubit', 'cubits', 'providers', 'provider', 'controllers',
              'controller', 'repositories', 'repository', 'datasources', 'data_sources', 'models', 'model',
              'entities', 'services', 'service', 'usecases', 'use_cases', 'state', 'states', 'notifiers',
              'viewmodels', 'view_models', 'logic', 'usescases', 'src', 'lib', 'components'}
NAME_SUFFIXES = r'[_.](screen|page|view|body|cubit|bloc|state|event|provider|providers|notifier|controller|' \
                r'view_model|viewmodel|store|repository_impl|repository|repo|service|model|entity|' \
                r'remote_data_source|local_data_source|remote_datasource|local_datasource|data_source|datasource|' \
                r'usecase|use_case|api|client|widget|dto|routes?|interface|impl|utils?|helper|extension|constants?)$'
SHARED = {'core', 'common', 'shared', 'utils', 'util', 'config', 'constants', 'theme', 'helpers', 'di', 'http', 'l10n',
          'generated', 'gen', 'routes', 'router', 'routing', 'app', 'widgets', 'services', 'network'}


def feature_of(rel, use_dirs):
    parts = rel.split('/')
    if parts and parts[0] == 'lib':
        parts = parts[1:]
    stem = re.sub(r'\.dart$', '', parts[-1])
    stem2 = stem
    while True:
        stripped = re.sub(NAME_SUFFIXES, '', stem2)
        if stripped == stem2:
            break
        stem2 = stripped

    if len(parts) > 1 and parts[0] in SHARED and parts[1] in SHARED:
        return 'core'

    # Hybrid layer-first layouts may coexist with feature-first folders in
    # the same app. Resolve the explicit layer/<feature> shape before using
    # the global feature-first heuristic.
    if len(parts) > 2 and parts[0] in LAYER_DIRS:
        if parts[1] in SHARED:
            return 'core'
        if parts[0] == 'presentation' and parts[1] in ('journey', 'module', 'modules'):
            if parts[2] not in LAYER_DIRS and parts[2] not in SHARED:
                return parts[2]
        elif parts[1] not in LAYER_DIRS and parts[1] not in SHARED:
            return parts[1]

    # Explicit feature-first layouts are the strongest signal.
    if use_dirs:
        for i, p in enumerate(parts[:-1]):
            if p in FEATURE_DIRS and i + 1 < len(parts) - 1 and parts[i + 1] not in LAYER_DIRS:
                return parts[i + 1]
        if len(parts) > 1 and parts[0] in SHARED:
            return 'core'

    # Hybrid layer-first projects can still have a feature folder directly
    # below a layer (for example lib/data/auth/repository.dart).
    if len(parts) > 2 and parts[0] in LAYER_DIRS:
        if parts[0] == 'presentation' and parts[1] in ('journey', 'module', 'modules'):
            if parts[2] not in LAYER_DIRS and parts[2] not in SHARED:
                return parts[2]
        elif parts[1] not in LAYER_DIRS and parts[1] not in SHARED:
            return parts[1]

    # Layer-first projects often place a feature name in the file itself:
    # data/datasources/remote/todo_remote_datasource.dart,
    # domain/usecases/todo_usecase.dart, etc.
    if not use_dirs and len(parts) > 1 and parts[0] in LAYER_DIRS:
        if parts[0] == 'presentation' and len(parts) > 2:
            if parts[1] in ('journey', 'module', 'modules') and parts[2] not in LAYER_DIRS:
                return parts[2]
        if len(parts) > 1 and parts[1] in SHARED:
            return 'core'
        if stem2 in SHARED or stem2.startswith(('base_', 'shared_', 'common_')):
            return 'core'
        if stem2 and stem2 != stem:
            return stem2
        if len(parts) > 1 and parts[1] not in LAYER_DIRS and parts[1] not in SHARED:
            return parts[1]

    if not use_dirs and len(parts) > 1 and parts[0] not in SHARED and parts[0] not in LAYER_DIRS:
        return parts[0]  # lib/<feature>/{bloc,view,widgets}/... without a features/ folder
    if not use_dirs and len(parts) > 2 and (parts[0] in LAYER_DIRS or parts[0] in SHARED) \
            and parts[1] not in LAYER_DIRS and parts[1] not in SHARED:
        return parts[1]  # lib/{pages,providers,services}/<feature>/... (layer-first with domain folders)
    if stem2 == stem and (len(parts) == 1 or parts[0] in SHARED):
        return 'core'
    if stem2.startswith(('base_', 'shared_', 'common_')):
        return 'core'
    return stem2 or 'core'


# --------------------------------------------------------------------------- main scan

def _walk_dart(root):
    lib = os.path.join(root, 'lib')
    for r, ds, fs in os.walk(lib):
        ds[:] = [d for d in ds if d not in SKIP_DIRS and not d.startswith('.')]
        for f in sorted(fs):
            if f.endswith('.dart') and not f.endswith(GENERATED_SUFFIXES):
                yield os.path.join(r, f)


def _jwt_role(token):
    try:
        payload = token.split('.')[1]
        payload += '=' * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload.encode())).get('role')
    except Exception:
        return None


def _is_within(path, root):
    """Return whether path resolves inside root (including path-boundary checks)."""
    path = os.path.realpath(path)
    root = os.path.realpath(root)
    try:
        return os.path.commonpath((path, root)) == root
    except ValueError:  # Different drives on Windows.
        return False


def find_flutter_root(start):
    """Find a Flutter app by its actual SDK dependency, not a text substring."""
    candidates = ('', 'app', 'mobile', 'client', 'flutter', 'frontend', 'apps/mobile', 'apps/app',
                  'packages/app', 'packages/mobile')
    for cand in candidates:
        p = os.path.join(start, cand, 'pubspec.yaml') if cand else os.path.join(start, 'pubspec.yaml')
        if not os.path.isfile(p):
            continue
        pub = parse_pubspec(p)
        if pub['dependencies'].get('flutter') == 'sdk':
            return os.path.dirname(p)
    return None


def scan_flutter(root, project_root=None):
    project_root = project_root or root
    pub = parse_pubspec(os.path.join(root, 'pubspec.yaml'))
    deps = dict(pub['dependencies'])
    dev = dict(pub['dev_dependencies'])
    # local path packages (packages/auth_repository, ...) are part of the app: scan them too
    local_pkgs, queue = {}, [(root, pub)]
    while queue:
        base, pb = queue.pop()
        for name, rp in pb['paths'].items():
            pr = os.path.normpath(os.path.join(base, rp))
            if name in local_pkgs or not os.path.isfile(os.path.join(pr, 'pubspec.yaml')):
                continue
            if not _is_within(pr, project_root):
                continue
            local_pkgs[name] = pr
            sub_pub = parse_pubspec(os.path.join(pr, 'pubspec.yaml'))
            queue.append((pr, sub_pub))
    all_deps = dict(deps)
    for pr in local_pkgs.values():
        for k, v in parse_pubspec(os.path.join(pr, 'pubspec.yaml'))['dependencies'].items():
            all_deps.setdefault(k, v)
    stack = {'state': [], 'backend': [], 'routing': [], 'di': [], 'network': [], 'localStorage': [],
             'codegen': [], 'payments': [], 'notifications': [], 'analytics': [], 'localization': []}
    for pkg, label in STATE_PACKAGES:
        if pkg in all_deps and label not in stack['state']:
            stack['state'].append(label)
    for pkg, label in BACKEND_PACKAGES.items():
        if pkg in all_deps and label not in stack['backend']:
            stack['backend'].append(label)
    for cat, pkgs in CATEGORY_PACKAGES.items():
        for p in pkgs:
            if (p in all_deps or p in dev) and p not in stack[cat]:
                if p == 'get' and cat != 'routing' and 'GetX' not in stack['state']:
                    continue
                stack[cat].append(p)
    if 'REST' not in stack['backend'] and any(p in all_deps for p in ('dio', 'http', 'retrofit', 'chopper')):
        stack['backend'].append('REST API')

    has = {'supabase': 'Supabase' in stack['backend'], 'firebase': 'Firebase' in stack['backend']}
    files = [(p, None) for p in _walk_dart(root)]
    for name, pr in sorted(local_pkgs.items()):
        files += [(p, name) for p in _walk_dart(pr)]
    use_dirs = any(re.search(r'/lib/(?:\w+/)*?(?:features?|modules?)/', f.replace('\\', '/')) for f, _ in files)

    file_infos, symbols = [], {}
    for path, pkg in files:
        rel = os.path.relpath(path, root).replace('\\', '/')
        src = _read(path)
        nc, st = strip_dart(src)
        classes = parse_classes(src, nc, st)
        enums = parse_enums(src, nc, st)
        providers = []
        for m in VALUE_NOTIFIER_RE.finditer(nc):
            providers.append({'name': m.group(2), 'type': 'ValueNotifier', 'modifiers': [],
                              'generics': [m.group(1).strip()], 'start': m.start(),
                              'bodyStart': m.start(), 'end': m.end(),
                              'line': src.count('\\n', 0, m.start()) + 1})
        for m in PROVIDER_DEF_RE.finditer(nc):
            mods = [x for x in m.group(3).split('.') if x]
            gen = _generic_args('<' + m.group(4) + '>') if m.group(4) else []
            body_start = m.end() - 1
            body_end = match_brace(st, body_start, '(', ')')
            providers.append({'name': m.group(1), 'type': m.group(2), 'modifiers': mods, 'generics': gen,
                              'start': m.start(), 'bodyStart': body_start, 'end': body_end,
                              'line': src.count('\n', 0, m.start()) + 1})
        for m in RIVERPOD_FN_RE.finditer(nc):
            providers.append({'name': m.group(1) + 'Provider', 'type': '@riverpod', 'modifiers': [], 'generics': [],
                              'start': m.start(), 'bodyStart': m.end(), 'end': match_brace(st, st.find('{', m.end()))
                              if st.find('{', m.end()) != -1 else m.end(),
                              'line': src.count('\n', 0, m.start()) + 1})
        if 'signals' in all_deps or 'signals_flutter' in all_deps:
            for m in SIGNAL_DEF_RE.finditer(nc):
                providers.append({'name': m.group(1), 'type': 'Signals', 'modifiers': [], 
                                  'generics': [m.group(2)] if m.group(2) else [],
                                  'start': m.start(), 'bodyStart': m.end() - 1,
                                  'end': match_brace(st, m.end() - 1, '(', ')'),
                                  'line': src.count('\n', 0, m.start()) + 1})
        if 'redux' in all_deps or 'flutter_redux' in all_deps:
            for m in REDUX_STORE_RE.finditer(nc):
                providers.append({'name': m.group(1), 'type': 'Redux Store', 'modifiers': [],
                                  'generics': [m.group(2)] if m.group(2) else [],
                                  'start': m.start(), 'bodyStart': m.end() - 1,
                                  'end': match_brace(st, m.end() - 1, '(', ')'),
                                  'line': src.count('\n', 0, m.start()) + 1})
        if 'states_rebuilder' in all_deps:
            for m in STATES_REBUILDER_RE.finditer(nc):
                providers.append({'name': m.group(1), 'type': 'States Rebuilder', 'modifiers': [],
                                  'generics': [m.group(3)] if m.group(3) else [],
                                  'start': m.start(), 'bodyStart': m.end() - 1,
                                  'end': match_brace(st, m.end() - 1, '(', ')'),
                                  'line': src.count('\n', 0, m.start()) + 1})

        calls = scan_calls(nc, st, has)
        info = {'path': rel, 'src': src, 'nc': nc, 'st': st, 'classes': classes, 'providers': providers,
                'calls': calls, 'enums': enums, 'feature': pkg or feature_of(rel, use_dirs), 'package': pkg, 'routes': scan_routes(nc, st),
                'nav': scan_navigation(nc), 'loc': src.count('\n') + 1,
                'imports': re.findall(r'import\s+[\'"]([^\'"]+)', nc)}
        file_infos.append(info)
        for c in classes:
            kind, sub = classify(c, rel)
            if kind == 'widget' and not c['name'].startswith('_') and not re.search(r'(Widget|Tile|Item|Card|Button|Dialog|Sheet|Field|Bar|Icon|Image|'
                                                  r'Indicator|Row|List|Grid|Badge|Chip|Loader|Avatar|Section|Form)$', c['name']):
                body = nc[c['start']:c['end'] + 1]
                for c2 in classes:
                    if re.search(r'State\s*<\s*' + re.escape(c['name']) + r'\s*>', c2['extends']):
                        body += nc[c2['start']:c2['end'] + 1]
                if re.search(r'\b(Scaffold|CupertinoPageScaffold|SliverScaffold)\s*\(', body):
                    kind = 'screen'
            c['kind'], c['sub'] = kind, sub
            symbols.setdefault(c['name'], ('model' if kind == 'stateClass' else kind, rel))
            if kind == 'state' and sub == 'Riverpod generator':
                symbols.setdefault(lower_camel(c['name']) + 'Provider', ('provider', rel))
        for enum in enums:
            symbols.setdefault(enum['name'], ('model', rel))
        for p in providers:
            symbols.setdefault(p['name'], ('provider', rel))

    feat_names = {fi['feature'] for fi in file_infos}
    for fi in file_infos:  # merge `doctors` into `doctor` when both exist (layer-first naming drift)
        f = fi['feature']
        if f.endswith('s') and f[:-1] in feat_names:
            fi['feature'] = f[:-1]
        elif f.endswith('es') and f[:-2] in feat_names:
            fi['feature'] = f[:-2]
    ident_re = re.compile(r'\b[A-Za-z_]\w*\b')
    interesting = {k: v for k, v in symbols.items() if v[0] in ('state', 'repository', 'usecase', 'provider', 'model', 'screen')}

    def refs(text, exclude):
        found = []
        for tok in set(ident_re.findall(text)):
            if tok in interesting and tok != exclude:
                found.append(tok)
        return sorted(found)

    screens, states, repos, usecases, models, providers_out, widgets = [], [], [], [], [], [], 0
    routes, calls_out, nav_edges = [], [], []
    for fi in file_infos:
        cls_spans = []
        for enum in fi.get('enums', []):
            models.append({'name': enum['name'], 'file': fi['path'], 'line': enum['line'],
                           'feature': fi['feature'], 'enum': True, 'values': enum['values']})
        for c in fi['classes']:
            body = fi['nc'][c['start']:c['end'] + 1]
            entry = {'name': c['name'], 'file': fi['path'], 'line': c['line'], 'feature': fi['feature']}
            if c['kind'] in ('screen', 'widgetState'):
                cls_spans.append((c['start'], c['end'], c['name'] if c['kind'] == 'screen' else None, c))
            else:
                cls_spans.append((c['start'], c['end'], c['name'], c))
            if c['kind'] == 'screen':
                # include the paired State<...> class body in the screen's references
                state_body = ''
                for c2 in fi['classes']:
                    if c2['kind'] == 'widgetState' and re.search(r'State\s*<\s*' + c['name'] + r'\s*>', c2['extends']):
                        state_body += fi['nc'][c2['start']:c2['end'] + 1]
                        c2['owner'] = c['name']
                class_relations = refs(' '.join((c.get('extends', ''), c.get('with', ''), c.get('implements', ''))), c['name'])
                entry.update({'widgetType': c['sub'], 'extends': c.get('extends', ''), 'with': c.get('with', ''),
                              'implements': c.get('implements', ''),
                              'uses': sorted(set(refs(body + state_body, c['name']) + class_relations)),
                              'annotations': c['annotations']})
                screens.append(entry)
            elif c['kind'] == 'widget':
                widgets += 1
            elif c['kind'] == 'state':
                gen = _generic_args(c['extends'])
                st_type = gen[-1] if gen else None
                ev_type = gen[0] if c['sub'] == 'Bloc' and len(gen) > 1 else None
                events = []
                if c['sub'] == 'Bloc':
                    events = sorted(set(re.findall(r'\bon\s*<\s*(\w+)\s*>', body)))
                methods = sorted(set(m for m in re.findall(r'\n\s+(?:' + GEN_RET + r'|void)\s+(\w+)\s*\(', body)
                                     if not m.startswith('_')))
                entry.update({'kind': c['sub'], 'stateType': st_type, 'eventType': ev_type, 'events': events,
                              'methods': methods, 'uses': refs(body, c['name'])})
                states.append(entry)
            elif c['kind'] == 'repository':
                parents = refs(' '.join((c.get('extends', ''), c.get('with', ''), c.get('implements', ''))), c['name'])
                entry.update({'role': c['sub'], 'extends': c.get('extends', ''), 'with': c.get('with', ''),
                              'implements': c['implements'], 'uses': sorted(set(refs(body, c['name']) + parents)),
                              'methods': sorted(set(m for m in re.findall(GEN_RET + r'\s+(\w+)\s*\(', body)
                                                    if not m.startswith('_')))})
                repos.append(entry)
            elif c['kind'] == 'usecase':
                parents = refs(' '.join((c.get('extends', ''), c.get('with', ''), c.get('implements', ''))), c['name'])
                entry.update({'extends': c.get('extends', ''), 'with': c.get('with', ''),
                              'implements': c.get('implements', ''), 'uses': sorted(set(refs(body, c['name']) + parents))})
                usecases.append(entry)
            elif c['kind'] == 'other' and re.search(r'\b(fromJson|toJson|fromMap|toMap|fromFirestore)\b', body):
                c['kind'] = 'model'
                entry.update({'freezed': False, 'json': True})
                models.append(entry)
            elif c['kind'] == 'stateClass':
                entry.update({'stateClass': True, 'freezed': 'freezed' in c['annotations'],
                              'json': 'fromJson' in body})
                models.append(entry)
            elif c['kind'] == 'model':
                entry.update({'entityType': c.get('sub'), 'extends': c.get('extends', ''),
                              'with': c.get('with', ''), 'implements': c.get('implements', ''),
                              'freezed': 'freezed' in c['annotations'], 'json': 'fromJson' in body})
                models.append(entry)
        for p in fi['providers']:
            body = fi['nc'][p['start']:p['end'] + 1]
            target = None
            if p['generics']:
                target = p['generics'][0]
            created = re.search(r'=>\s*(?:\w+\.)?([A-Z]\w+)\s*\(', body)
            if created and created.group(1) in symbols:
                target = created.group(1)
            providers_out.append({'name': p['name'], 'type': p['type'], 'modifiers': p['modifiers'],
                                  'creates': target, 'file': fi['path'], 'line': p['line'], 'feature': fi['feature'],
                                  'uses': refs(body, p['name'])})
        for call in fi['calls']:
            owner = None
            for (s, e, nm, c) in cls_spans:
                if s <= call['pos'] <= e:
                    if c.get('kind') == 'widgetState':
                        nm = c.get('owner') or c['name']
                    if owner is None or s >= owner[0]:
                        owner = (s, nm)
            if owner is None:
                for p in fi['providers']:
                    if p['start'] <= call['pos'] <= p['end']:
                        owner = (p['start'], p['name'])
            d = {k: v for k, v in call.items() if k != 'pos'}
            d.update({'file': fi['path'], 'line': fi['src'].count('\n', 0, call['pos']) + 1,
                      'owner': owner[1] if owner else None, 'feature': fi['feature']})
            calls_out.append(d)
        for r in fi['routes']:
            r = dict(r); r['file'] = fi['path']
            routes.append(r)
        for kind, val, pos in fi['nav']:
            owner = None
            for start, end, name, cls in cls_spans:
                if start <= pos <= end:
                    resolved_name = cls.get('owner') or cls['name'] if cls.get('kind') == 'widgetState' else cls['name']
                    if owner is None or start >= owner[0]:
                        owner = (start, resolved_name)
            nav_edges.append({'from': owner[1] if owner else fi['path'],
                              'kind': kind, 'to': val, 'file': fi['path']})

    # ---- resolve routes -> screens and navigation edges
    screen_names = {s['name'] for s in screens}
    for r in routes:  # auto_route `HomeRoute.page` -> HomeScreen / HomePage / Home
        t = r.get('target')
        if t and t not in screen_names:
            for suf in ('Screen', 'Page', 'View'):
                if t + suf in screen_names or (t not in symbols and t + suf in symbols):
                    r['target'] = t + suf
                    break
    route_constants = {}
    const_re = re.compile(r'\b(?:static\s+)?const(?:\s+[\w<>?, ]+)?\s+(\w+)\s*=\s*[\'"]([^\'"]+)[\'"]')
    for fi in file_infos:
        for cm in const_re.finditer(fi['nc']):
            route_constants.setdefault(cm.group(1), cm.group(2))
        for cm in re.finditer(r'\bclass\s+(\w+)[^{]*\{', fi['st']):
            class_open = fi['st'].find('{', cm.start())
            class_end = match_brace(fi['st'], class_open, '{', '}')
            if class_end < 0:
                continue
            class_body = fi['nc'][class_open:class_end]
            for const_match in const_re.finditer(class_body):
                route_constants[cm.group(1) + '.' + const_match.group(1)] = const_match.group(2)

    for route in routes:
        route['_pathExpression'] = route.get('path') or ''
        route_path = route.get('path') or ''
        for constant, value in route_constants.items():
            if route_path == constant:
                route['path'] = value
            full_path = route.get('fullPath') or ''
            if full_path == constant or full_path.startswith(constant + '/'):
                route['fullPath'] = value + full_path[len(constant):]
            if route.get('name') == constant:
                route['name'] = value

    route_by_path, route_by_name = {}, {}
    for r in routes:
        if r.get('fullPath'):
            route_by_path.setdefault(r['fullPath'], r)
        if r.get('_pathExpression'):
            route_by_path.setdefault(r['_pathExpression'], r)
        if r.get('name'):
            route_by_name.setdefault(r['name'], r)
        if r.get('target') and r['target'] not in screen_names and r['target'] in symbols \
                and symbols[r['target']][0] in ('widget', 'other'):
            for fi in file_infos:
                for c in fi['classes']:
                    if c['name'] == r['target'] and c['kind'] == 'widget':
                        c['kind'] = 'screen'
                        screens.append({'name': c['name'], 'file': fi['path'], 'line': c['line'],
                                        'feature': fi['feature'], 'widgetType': c['sub'], 'annotations': c['annotations'],
                                        'uses': refs(fi['nc'][c['start']:c['end'] + 1], c['name'])})
                        screen_names.add(c['name'])
                        widgets -= 1
    for s in screens:
        s['routes'] = sorted({r.get('fullPath') or r.get('path') for r in routes if r.get('target') == s['name']} - {None, ''})
    for e in nav_edges:
        tgt = None
        if e['kind'] == 'class':
            if e['to'] in screen_names:
                tgt = e['to']
            else:
                typed_route = route_by_name.get(e['to'])
                tgt = typed_route.get('target') if typed_route else None
        elif e['kind'] == 'autoroute':
            tgt = e['to'] if e['to'] in screen_names else (e['to'] + 'Screen' if e['to'] + 'Screen' in screen_names
                                                           else (e['to'] + 'Page' if e['to'] + 'Page' in screen_names else None))
        elif e['kind'] == 'constant':
            resolved = route_constants.get(e['to'], e['to'])
            path = resolved.split('?')[0]
            r = route_by_path.get(e['to']) or route_by_path.get(path) or route_by_name.get(resolved)
            tgt = r.get('target') if r else None
        else:
            path = e['to'].split('?')[0]
            r = route_by_name.get(e['to']) if e['kind'] == 'name' else route_by_path.get(path)
            if not r and e['kind'] == 'path':
                for rp, rr in route_by_path.items():
                    if re.fullmatch(re.sub(r':\w+', r'[^/]+', re.escape(rp).replace('\\:', ':')), path):
                        r = rr; break
            tgt = r.get('target') if r else None
        e['toScreen'] = tgt
    for route in routes:
        route.pop('_pathExpression', None)
    for s in screens:
        s['navigatesTo'] = sorted({e['toScreen'] for e in nav_edges if e['from'] == s['name'] and e.get('toScreen')
                                   and e['toScreen'] != s['name']})

    # ---- link state <-> providers <-> screens
    prov_by_name = {p['name']: p for p in providers_out}
    for s in states:
        s['providers'] = sorted(p['name'] for p in providers_out if p['creates'] == s['name'])
        if s['kind'] == 'Riverpod generator':
            s['providers'].append(lower_camel(s['name']) + 'Provider')
        s['usedByScreens'] = sorted(sc['name'] for sc in screens if s['name'] in sc['uses']
                                    or any(pn in sc['uses'] for pn in s['providers']))
    for sc in screens:
        sc['state'] = sorted({st['name'] for st in states if sc['name'] in st['usedByScreens']})

    # ---- backend resources from code
    sb = scan_supabase_project(project_root) if has['supabase'] or os.path.isdir(os.path.join(project_root, 'supabase')) else None
    fb = scan_firebase_project(project_root) if has['firebase'] or os.path.isfile(os.path.join(project_root, 'firebase.json')) else None

    def owners_for(kind, target):
        return sorted({c['owner'] for c in calls_out if c['kind'] == kind and c['target'] == target and c['owner']})

    code_tables = sorted({c['target'] for c in calls_out if c['kind'] == 'table'})
    code_collections = sorted({c['target'] for c in calls_out if c['kind'] == 'collection'})

    # ---- findings
    findings = []

    def finding(sev, title, detail, file=None):
        findings.append({'severity': sev, 'title': title, 'detail': detail, 'file': file})

    for fi in file_infos:
        for tok in set(re.findall(r'eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}', fi['src'])):
            if _jwt_role(tok) == 'service_role':
                finding('critical', 'Supabase service_role key inside the app',
                        'This key bypasses every RLS policy. Anyone can extract it from the APK/IPA. Move the '
                        'privileged work to an Edge Function and rotate the key now.', fi['path'])
        if re.search(r'\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{10,}\b', fi['src']):
            finding('critical', 'Stripe secret key inside the app', 'Secret keys must live on the server only.', fi['path'])
        if re.search(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----', fi['src']):
            finding('critical', 'Private key embedded in the Flutter app',
                    'Remove private keys from the client bundle and rotate the exposed key.', fi['path'])
        for m in re.finditer(r'\b(?:api[_-]?key|secret|password|private[_-]?key|access[_-]?token|auth[_-]?token)\s*[:=]\s*[\'"]([^\'"\s]{16,})[\'"]', fi['nc'], re.I):
            if 'anonKey' in fi['nc'][max(0, m.start() - 20):m.start() + 20] or 'firebase_options' in fi['path']:
                continue
            finding('warning', 'Hard-coded secret-looking string',
                    'Check whether this value is really public. Prefer --dart-define or a backend call.', fi['path'])
            break
    if sb and sb['present']:
        sb_tables = {t['name']: t for t in sb['tables']}
        for t in sb['tables']:
            if t['columns'] and not t['rls']:
                finding('critical', f"RLS is OFF on table `{t['name']}`",
                        'With RLS disabled, the anon key that ships in the app can read and write every row.', t['file'])
            elif t['rls'] and not t['policies']:
                finding('info', f"RLS on `{t['name']}` with no policies",
                        'Nobody can access this table from the app (deny all). Fine if only Edge Functions use it.', t['file'])
            for p in t['policies']:
                u = (p.get('using') or '').strip().lower()
                w = (p.get('withCheck') or '').strip().lower()
                if u == 'true' or (p['command'] in ('INSERT', 'UPDATE', 'ALL') and w == 'true'):
                    finding('warning', f"Policy `{p['name']}` on `{t['name']}` is open to everyone",
                            f"{p['command']} with condition `true`. Make sure that is intended.", p['file'])
        for name in code_tables:
            if name not in sb_tables and sb['migrations']:
                finding('info', f"Table `{name}` is used in code but not found in migrations",
                        'It was probably created from the dashboard. Pull it with `supabase db pull` so it is versioned '
                        'and its RLS can be reviewed.', None)
        for f in sb['functions']:
            if f['securityDefiner']:
                finding('warning', f"`{f['name']}()` is SECURITY DEFINER",
                        'It runs with owner rights and skips RLS. Check it validates auth.uid() and set search_path.', f['file'])
        for ef in sb['edgeFunctions']:
            if not ef['checksAuth']:
                finding('warning', f"Edge Function `{ef['name']}` does not check the caller",
                        'No getUser()/Authorization check found. Anyone with the URL can call it.', ef['file'])
        for b in sb['buckets']:
            if b['public']:
                finding('info', f"Storage bucket `{b['name']}` is public", 'Files are readable by URL without login.', b['file'])
    if fb and fb['present']:
        for kind, rules in (('Firestore', fb['firestoreRules']), ('Storage', fb['storageRules'])):
            for r in rules:
                c = r['condition'].strip()
                writes = [o for o in r['ops'] if o in ('write', 'create', 'update', 'delete')]
                if c == 'true' and not writes:
                    finding('info', f"{kind}: `{r['path']}` is publicly readable",
                            'Anyone can read it without signing in. Fine for public catalogs only.', None)
                elif c == 'true':
                    finding('critical', f"{kind} rule allows {', '.join(r['ops'])} to everyone on `{r['path']}`",
                            'Condition is `true` (or missing). Anyone with your project id can do this.', None)
                elif 'request.time <' in c:
                    finding('critical', f"{kind} rules are in test mode on `{r['path']}`",
                            'Time-limited open access. Replace with real auth-based rules before launch.', None)
                elif re.fullmatch(r'request\.auth\s*!=\s*null', c) and any(o in r['ops'] for o in ('write', 'create', 'update', 'delete')):
                    finding('warning', f"{kind}: any signed-in user can {', '.join(r['ops'])} `{r['path']}`",
                            'Usually you want to compare request.auth.uid with the document owner.', None)
        if fb['rulesFiles'] and fb['firestoreRules']:
            for coll in code_collections:
                if not any(rule_matches(r['path'], coll) for r in fb['firestoreRules']):
                    finding('warning', f"No Firestore rule matches `{coll}`",
                            'Requests to it will be denied (or a wildcard rule you did not expect applies).', None)
        elif has['firebase'] and code_collections:
            finding('warning', 'firestore.rules not found in the repo',
                    'Rules edited only in the console are not reviewed or versioned. Run `firebase init firestore`.', None)

    # ---- features
    feats = {}

    def fget(name):
        return feats.setdefault(name, {'id': name, 'name': name.replace('_', ' ').title(), 'screens': [], 'state': [],
                                       'providers': [], 'repositories': [], 'usecases': [], 'models': [],
                                       'files': [], 'loc': 0, 'backend': {}})
    for fi in file_infos:
        f = fget(fi['feature']); f['files'].append(fi['path']); f['loc'] += fi['loc']
    for key, items in (('screens', screens), ('state', states), ('repositories', repos), ('usecases', usecases),
                       ('models', models), ('providers', providers_out)):
        for it in items:
            fget(it['feature'])[key].append(it['name'])
    for c in calls_out:
        f = fget(c['feature'])
        f['backend'].setdefault(c['kind'], [])
        if c['target'] not in f['backend'][c['kind']]:
            f['backend'][c['kind']].append(c['target'])
    core = fget('core')
    for fid in list(feats):  # folders that only hold widgets/models/utils are not features: fold into core
        f = feats[fid]
        if fid != 'core' and not (f['screens'] or f['state'] or f['providers'] or f['repositories'] or f['usecases']
                                  or f['backend']):
            core['files'] += f['files']; core['loc'] += f['loc']; core['models'] += f['models']
            del feats[fid]
    features = sorted(feats.values(), key=lambda f: (f['id'] == 'core', -len(f['screens']), f['id']))

    meta = {
        'mode': 'flutter',
        'displayName': (pub['name'] or os.path.basename(root)).replace('_', ' ').title(),
        'package': pub['name'], 'description': pub['description'] or '', 'version': pub['version'] or '0.0.0',
        'generatedAt': datetime.date.today().isoformat(), 'dartSdk': pub['sdk'], 'flutterSdk': pub['flutterSdk'],
        'appRoot': os.path.relpath(root, project_root).replace('\\', '/') if root != project_root else '.',
        'architectureStyle': 'feature-first' if use_dirs else 'layer-first',
    }
    stats = {'dartFiles': len(file_infos), 'loc': sum(f['loc'] for f in file_infos), 'screens': len(screens),
             'stateHolders': len(states), 'providers': len(providers_out), 'repositories': len(repos),
             'models': len(models), 'widgets': widgets, 'routes': len(routes), 'backendCalls': len(calls_out),
             'features': len([f for f in features if f['id'] != 'core'])}
    base_urls = sorted({m.group(1) for fi in file_infos
                        for m in re.finditer(r'baseUrl\s*[:=]\s*[\'"]([^\'"]+)', fi['nc'])})
    meta['apiBaseUrls'] = base_urls
    backend = {'supabase': sb, 'firebase': fb,
               'codeTables': [{'name': t, 'ops': sorted({o for c in calls_out if c['kind'] == 'table' and c['target'] == t for o in c['ops']}),
                               'usedBy': owners_for('table', t)} for t in code_tables],
               'codeCollections': [{'name': t, 'ops': sorted({o for c in calls_out if c['kind'] == 'collection' and c['target'] == t for o in c['ops']}),
                                    'usedBy': owners_for('collection', t)} for t in code_collections]}
    sev_order = {'critical': 0, 'warning': 1, 'info': 2}
    findings.sort(key=lambda f: sev_order[f['severity']])
    return {'meta': meta, 'stack': stack, 'stats': stats,
            'packages': {'dependencies': deps, 'devDependencies': dev},
            'features': features, 'screens': sorted(screens, key=lambda s: (s['feature'], s['name'])),
            'stateHolders': sorted(states, key=lambda s: (s['feature'], s['name'])),
            'providers': providers_out, 'repositories': repos, 'usecases': usecases, 'models': models,
            'routes': routes, 'navigation': [e for e in nav_edges if e.get('toScreen')],
            'backendCalls': calls_out, 'backend': backend, 'findings': findings}
)
REPO_SUFFIX = re.compile(r'(Repository|RepositoryImpl|Repo|RepoImpl|Service|ServiceImpl|DataSource|Datasource|'
                         r'DataSourceImpl|RemoteDataSource|LocalDataSource|Api|ApiClient|ApiService|Client|Gateway|Dao)$')
USECASE_SUFFIX = re.compile(r'(UseCase|Usecase|Interactor)$')
MODEL_SUFFIX = re.compile(r'(Model|Entity|Dto|DTO|Response|Request)$')


def state_kind(cls):
    ext, wth, name = cls['extends'], cls['with'], cls['name']
    if re.match(r'(Hydrated)?Bloc\s*<', ext): return 'Bloc'
    if re.match(r'(Hydrated)?Cubit\s*<', ext): return 'Cubit'
    if re.match(r'StateNotifier\s*<', ext): return 'StateNotifier (Riverpod)'
    if re.match(r'(Auto\w*|Family\w*)?(Async|Stream)?Notifier\s*<', ext): return 'Notifier (Riverpod)'
    if ext.startswith('_$') and any(a in ('riverpod', 'Riverpod') for a in cls['annotations']):
        return 'Riverpod generator'
    if 'ChangeNotifier' in ext or 'ChangeNotifier' in wth: return 'ChangeNotifier (Provider)'
    if re.match(r'(GetxController|GetxService|FullLifeCycleController|SuperController)', ext): return 'GetX controller'
    if re.search(r'\bStore\b', wth) and name.startswith('_'): return 'MobX store'
    if re.match(r'(BaseViewModel|ReactiveViewModel|FutureViewModel|StreamViewModel|IndexTrackingViewModel)', ext):
        return 'Stacked ViewModel'
    if re.match(r'ValueNotifier\s*<', ext): return 'ValueNotifier'
    return None


def classify(cls):
    name, ext = cls['name'], cls['extends']
    sk = state_kind(cls)
    if sk:
        return 'state', sk
    base = re.split(r'[<\s]', ext)[0] if ext else ''
    if base in WIDGET_BASES or base.startswith('State') and ext.startswith('State<'):
        if base == 'State' or ext.startswith('State<') or ext.startswith('ConsumerState<'):
            return 'widgetState', None
        if (SCREEN_SUFFIX.search(name) and not name.startswith('_')) or 'RoutePage' in cls['annotations']:
            return 'screen', base
        return 'widget', base
    if ext.startswith('ConsumerState<'):
        return 'widgetState', None
    if 'RoutePage' in cls['annotations']:
        return 'screen', base or 'Widget'
    if USECASE_SUFFIX.search(name):
        return 'usecase', None
    if REPO_SUFFIX.search(name) and not name.endswith('Exception'):
        return 'repository', 'interface' if cls['abstract'] else 'implementation'
    if 'freezed' in cls['annotations'] or 'JsonSerializable' in cls['annotations'] or MODEL_SUFFIX.search(name):
        return 'model', None
    if re.search(r'(State|Event)$', name):
        return 'stateClass', None
    return 'other', None


PROVIDER_DEF_RE = re.compile(
    r'(?:^|\n)\s*(?:final|const|var|late\s+final)\s+(?:[\w<>?, ]+\s+)?(\w+)\s*=\s*'
    r'((?:\w+)?Provider)((?:\.\w+)*)\s*(?:<([^=;]*?)>)?\s*\(')
RIVERPOD_FN_RE = re.compile(r'@(?:riverpod|Riverpod\([^)]*\))\s+(?:[\w<>?, ]+\s+)?(\w+)\s*\(')
SIGNAL_DEF_RE = re.compile(
    r'(?:^|\n)\s*(?:final|const|var|late\s+final)\s+(\w+)\s*=\s*'
    r'(?:signal|Signal|computed|Computed)\s*(?:<([^=;]*?)>)?\s*\(')
REDUX_STORE_RE = re.compile(
    r'(?:^|\n)\s*(?:final|var|late\s+final)\s+(\w+)\s*=\s*Store\s*<([^=;]*?)>\s*\(')
STATES_REBUILDER_RE = re.compile(
    r'(?:^|\n)\s*(?:final|var|late\s+final)\s+(\w+)\s*=\s*RM\.(inject|injectFuture|injectStream)'
    r'\s*(?:<([^=;]*?)>)?\s*\(')


def lower_camel(name):
    return name[:1].lower() + name[1:] if name else name


# --------------------------------------------------------------------------- backend calls in Dart

def _chain(st_text, nc_text, start, limit=600):
    """Return the method chain text following `start` up to the statement end."""
    depth, k, end = 0, start, min(len(st_text), start + limit)
    while k < end:
        ch = st_text[k]
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth -= 1
            if depth < 0:
                break
        elif ch == ';' and depth <= 0:
            break
        k += 1
    return nc_text[start:k]


def _ops(chain, names):
    return [o for o in names if re.search(r'\.' + o + r'\s*(?:<[^>]*>)?\(', chain)]


GEN_RET = r'(?:Future|Stream|FutureOr)<(?:[^<>]|<(?:[^<>]|<[^<>]*>)*>)*>'
SB_OPS = ['select', 'insert', 'update', 'upsert', 'delete', 'stream']
FS_OPS = ['get', 'set', 'add', 'update', 'delete', 'snapshots']


def scan_calls(nc, st, has):
    calls = []

    def add(kind, target, ops=None, pos=0, extra=None):
        d = {'kind': kind, 'target': target, 'ops': ops or [], 'pos': pos}
        if extra:
            d.update(extra)
        calls.append(d)

    if has.get('supabase'):
        for m in re.finditer(r'\.from\(\s*([\'"])([\w\-\.]+)\1\s*\)|\.from\(\s*([A-Za-z_][\w\.]*)\s*\)', nc):
            before = nc[max(0, m.start() - 40):m.start()]
            target = m.group(2) or m.group(3)
            chain = _chain(st, nc, m.end())
            if 'storage' in before:
                add('storage', target, _ops(chain, ['upload', 'uploadBinary', 'download', 'remove', 'getPublicUrl',
                                                    'createSignedUrl', 'list', 'update', 'move']), m.start())
            else:
                ops = _ops(chain, SB_OPS) or ['select']
                filters = sorted(set(re.findall(r'\.(?:eq|neq|gt|gte|lt|lte|like|ilike|in_|inFilter|contains|match)'
                                                r'\(\s*[\'"](\w+)', chain)))
                add('table', target, ops, m.start(), {'filters': filters, 'dynamic': m.group(3) is not None})
        for m in re.finditer(r'\.rpc\(\s*[\'"]([\w\-]+)', nc):
            add('rpc', m.group(1), [], m.start())
        for m in re.finditer(r'functions\.invoke\(\s*[\'"]([\w\-/]+)', nc):
            add('edgeFunction', m.group(1), [], m.start())
        for m in re.finditer(r'\.channel\(\s*[\'"]([^\'"]+)', nc):
            add('realtime', m.group(1), [], m.start())
        for m in re.finditer(r'\.auth\.(signInWithPassword|signUp|signInWithOtp|signInWithOAuth|signOut|verifyOTP|'
                             r'resetPasswordForEmail|updateUser|signInWithIdToken|signInAnonymously|refreshSession|'
                             r'onAuthStateChange)\b', nc):
            add('auth', m.group(1), [], m.start())

    if has.get('firebase'):
        consumed = -1
        for m in re.finditer(r'\.(collection|collectionGroup)\(\s*[\'"]([^\'"]+)[\'"]\s*\)', nc):
            if m.start() < consumed:
                continue
            chain = _chain(st, nc, m.end())
            consumed = m.end() + len(chain)
            path = m.group(2)
            sub = re.findall(r'\.collection\(\s*[\'"]([^\'"]+)', chain)
            if sub:
                path = path + '/{id}/' + '/{id}/'.join(sub)
            add('collection', path, _ops(chain, FS_OPS) or ['ref'], m.start(),
                {'group': m.group(1) == 'collectionGroup'})
        # Firestore also permits root document references via firestore.doc('users/id')
        # without a preceding collection('users') call.
        for m in re.finditer(r'\.doc\(\s*([\'"])([^\'"]+)\1\s*\)', nc):
            prefix = nc[max(0, m.start() - 180):m.start()]
            if re.search(r'\.collection(?:Group)?\(\s*[\'"][^\'"]+[\'"]\s*\)(?:\s*\.doc\([^)]*\))*\s*$', prefix):
                continue
            segments = [part for part in m.group(2).strip('/').split('/') if part]
            if not segments or len(segments) % 2:
                continue
            normalized = list(segments)
            normalized[1::2] = ['{id}'] * len(normalized[1::2])
            document_path = '/'.join(normalized)
            collection_path = '/'.join(normalized[:-1])
            chain = _chain(st, nc, m.end())
            add('collection', collection_path, _ops(chain, FS_OPS) or ['ref'], m.start(),
                {'document': document_path, 'group': False})

        for m in re.finditer(r'httpsCallable(?:FromUrl)?\(\s*[\'"]([^\'"]+)', nc):
            add('cloudFunction', m.group(1), [], m.start())
        storage_ref_re = re.compile(
            r'(FirebaseStorage[\w\.\(\)]*|storage[\w\.\(\)]*)\.ref\(\s*(?:([\'"])([^\'"]*)\2)?\s*\)')
        for m in storage_ref_re.finditer(nc):
            chain = _chain(st, nc, m.end())
            segments = [m.group(3)] if m.group(3) else []
            for child in re.finditer(r'\.child\(\s*(?:([\'"])([^\'"]+)\1|([A-Za-z_]\w*))\s*\)', chain):
                segment = child.group(2) or '{id}'
                segment = re.sub(r'\$\{?\w+\}?', '{id}', segment)
                segments.append(segment.strip('/'))
            path = '/'.join(part for part in segments if part) or '/'
            ops = _ops(chain, ['putFile', 'putData', 'putString', 'getDownloadURL', 'getMetadata',
                               'delete', 'listAll', 'list', 'writeToFile'])
            add('storage', path, ops, m.start())
        database_ref_re = re.compile(
            r'(FirebaseDatabase[\w\.\(\)]*)\.ref\(\s*(?:([\'"])([^\'"]*)\2)?\s*\)')
        for m in database_ref_re.finditer(nc):
            chain = _chain(st, nc, m.end())
            segments = [m.group(3)] if m.group(3) else []
            for child in re.finditer(r'\.child\(\s*(?:([\'"])([^\'"]+)\1|([A-Za-z_]\w*))\s*\)', chain):
                segment = child.group(2) or '{id}'
                segment = re.sub(r'\$\{?\w+\}?', '{id}', segment)
                segments.append(segment.strip('/'))
            path = '/'.join(part for part in segments if part) or '/'
            ops = _ops(chain, ['set', 'update', 'remove', 'get', 'once', 'onValue', 'onChildAdded',
                               'onChildChanged', 'onChildRemoved', 'onChildMoved', 'onDisconnect'])
            add('rtdb', path, ops, m.start())
        for m in re.finditer(r'\.(signInWithEmailAndPassword|createUserWithEmailAndPassword|signInWithCredential|'
                             r'signInWithPhoneNumber|verifyPhoneNumber|signInAnonymously|sendPasswordResetEmail|'
                             r'signInWithProvider|signInWithPopup|authStateChanges)\(', nc):
            add('auth', m.group(1), [], m.start())
        if re.search(r'\.signOut\(', nc) and 'FirebaseAuth' in nc:
            add('auth', 'signOut', [], nc.find('.signOut('))
        for m in re.finditer(r'FirebaseMessaging\.(instance|onMessage\w*)', nc):
            add('messaging', 'FCM', [], m.start())
            break

    for m in re.finditer(r'\b(\w*(?:[dD]io|[cC]lient|[aA]pi|http))\s*\.\s*(get|post|put|patch|delete)\s*'
                         r'(?:<(?:[^<>]|<[^<>]*>)*>)?\(\s*(?:Uri\.parse\(\s*)?([\'"])([^\'"]+)\3', nc):
        add('rest', m.group(4), [m.group(2).upper()], m.start())
    if re.search(r'package:(dio|http|chopper)/', nc):
        seen_pos = {c['pos'] for c in calls}
        for m in re.finditer(r'\.(get|post|put|patch|delete)\s*(?:<(?:[^<>]|<[^<>]*>)*>)?\(\s*(?:Uri\.parse\(\s*)?'
                             r'([\'"])((?:https?://|/|\$\{?\w*[bB]ase)[^\'"]*)\2', nc):
            if not any(abs(m.start() - p) < 80 for p in seen_pos):
                add('rest', m.group(3), [m.group(1).upper()], m.start())
    for m in re.finditer(r'Uri\.https?\(\s*[^,()]+,\s*[\'"]([^\'"]+)', nc):
        after = nc[m.end():m.end() + 400]
        verb = re.search(r'\.(get|post|put|patch|delete)(?:Uri)?\s*(?:<(?:[^<>]|<[^<>]*>)*>)?\(', after)
        add('rest', '/' + m.group(1).lstrip('/'), [verb.group(1).upper() if verb else 'GET'], m.start())
    for m in re.finditer(r'@(GET|POST|PUT|PATCH|DELETE)\(\s*[\'"]([^\'"]+)', nc):
        add('rest', m.group(2), [m.group(1)], m.start())
    return calls


# --------------------------------------------------------------------------- routes & navigation

def scan_routes(nc, st):
    routes = []
    spans = []
    for m in re.finditer(r'\bGoRoute\s*\(', st):
        op = st.find('(', m.start())
        end = match_brace(st, op, '(', ')')
        spans.append((op, end))
    for (op, end) in spans:
        body = nc[op:end]
        inner = [s for s in spans if s[0] > op and s[1] < end]
        own = body
        for s in inner:  # drop nested routes from this route's own text
            own = own.replace(nc[s[0]:s[1]], '')
        path = re.search(r'\bpath\s*:\s*(?:([\'"])([^\'"]*)\1|([\w\.]+))', own)
        name = re.search(r'\bname\s*:\s*(?:([\'"])([^\'"]*)\1|([\w\.]+))', own)
        target = re.search(r'(?:builder|pageBuilder)\s*:[^\n]*?=>\s*(?:const\s+)?(?:\w+Page\s*\(\s*(?:[^)]*child\s*:)?\s*)?'
                           r'(?:const\s+)?([A-Z]\w+)\s*\(', own, re.S) or \
            re.search(r'(?:const\s+)?([A-Z]\w*(?:Screen|Page|View))\s*\(', own)
        parent = None
        for s in spans:
            if s[0] < op and s[1] > end and (parent is None or s[0] > parent[0]):
                parent = s
        routes.append({'lib': 'go_router', 'path': (path.group(2) if path and path.group(2) is not None
                                                    else (path.group(3) if path else '')),
                       'name': (name.group(2) or name.group(3)) if name else None,
                       'target': target.group(1) if target else None, '_span': (op, end), '_parent': parent})
    by_span = {r['_span']: r for r in routes}

    def full(r):
        p = r['path'] or ''
        if r['_parent'] and not p.startswith('/') and r['_parent'] in by_span:
            base = full(by_span[r['_parent']]).rstrip('/')
            return f"{base}/{p}" if p else base
        return p
    for r in routes:
        r['fullPath'] = full(r)

    typed_routes = []
    for m in re.finditer(r'\bTypedGoRoute<(\w+)>\s*\(', st):
        op = st.find('(', m.start())
        end = match_brace(st, op, '(', ')')
        if end < 0:
            continue
        body = nc[op:end]
        path_match = re.search(r'\bpath\s*:\s*[\'"]([^\'"]*)', body)
        route_class = m.group(1)
        target = route_class
        class_match = re.search(r'\bclass\s+' + re.escape(route_class) + r'\b', st)
        if class_match:
            class_open = st.find('{', class_match.end())
            class_end = match_brace(st, class_open, '{', '}') if class_open >= 0 else -1
            if class_end > class_open:
                class_body = nc[class_open:class_end]
                built = re.search(r'\bbuild\s*\([^)]*\)\s*=>\s*(?:const\s+)?([A-Z]\w+)\s*\(', class_body)
                if not built:
                    built = re.search(r'\breturn\s+(?:const\s+)?([A-Z]\w+)\s*\(', class_body)
                if built:
                    target = built.group(1)
        typed_routes.append({'span': (op, end), 'path': path_match.group(1) if path_match else '',
                             'routeClass': route_class, 'target': target, 'parent': None})

    for route in typed_routes:
        parents = [p for p in typed_routes if p['span'][0] < route['span'][0]
                   and p['span'][1] > route['span'][1]]
        if parents:
            route['parent'] = max(parents, key=lambda p: p['span'][0])

    def typed_full(route):
        path = route['path'] or ''
        if route['parent'] and not path.startswith('/'):
            base = typed_full(route['parent']).rstrip('/')
            return f"{base}/{path}" if path else base
        return path

    for route in typed_routes:
        full_path = typed_full(route)
        routes.append({'lib': 'go_router', 'path': route['path'], 'fullPath': full_path,
                       'name': route['routeClass'], 'target': route['target']})

    for m in re.finditer(r'\bAutoRoute\s*\(', st):
        end = match_brace(st, st.find('(', m.start()), '(', ')')
        body = nc[m.start():end]
        page = re.search(r'page\s*:\s*(\w+?)Route\.page', body) or re.search(r'page\s*:\s*(\w+)', body)
        path = re.search(r'path\s*:\s*(?:[\'"]([^\'"]*)[\'"]|([\w\.]+))', body)
        target = page.group(1) if page else None
        auto_path = (path.group(1) or path.group(2)) if path else ''
        routes.append({'lib': 'auto_route', 'path': auto_path, 'fullPath': auto_path,
                       'name': (target + 'Route') if target else None, 'target': target})
    for m in re.finditer(r'\bGetPage\s*\(', st):
        end = match_brace(st, st.find('(', m.start()), '(', ')')
        body = nc[m.start():end]
        name = re.search(r'name\s*:\s*(?:[\'"]([^\'"]*)|([\w\.]+))', body)
        target = re.search(r'page\s*:\s*\(\s*\)\s*=>\s*(?:const\s+)?([A-Z]\w*)', body)
        p = (name.group(1) or name.group(2)) if name else ''
        routes.append({'lib': 'GetX', 'path': p, 'fullPath': p, 'name': p, 'target': target.group(1) if target else None})
    for m in re.finditer(r'[\'"](/[^\'"]*)[\'"]\s*:\s*\([^)]*\)\s*=>\s*(?:const\s+)?([A-Z]\w*)\s*\(', nc):
        routes.append({'lib': 'Navigator', 'path': m.group(1), 'fullPath': m.group(1), 'name': None, 'target': m.group(2)})
    for m in re.finditer(r'case\s+[\'"](/[^\'"]*)[\'"]\s*:', nc):
        seg = nc[m.end():m.end() + 400]
        t = re.search(r'(?:const\s+)?([A-Z]\w*(?:Screen|Page|View))\s*\(', seg)
        routes.append({'lib': 'onGenerateRoute', 'path': m.group(1), 'fullPath': m.group(1), 'name': None,
                       'target': t.group(1) if t else None})
    for r in routes:
        r.pop('_span', None); r.pop('_parent', None)
    return routes


NAV_RE = [
    (re.compile(r'\.(?:go|push|replace)\(\s*([A-Z]\w*\.\w+)\s*\)'), 'constant'),
    (re.compile(r'\.(?:goNamed|pushNamed|replaceNamed|pushReplacementNamed)\(\s*([A-Z]\w*\.\w+)\s*\)'), 'constant'),
    (re.compile(r'Navigator\.(?:of\([^)]*\)\.)?(?:pushNamed|pushReplacementNamed|pushNamedAndRemoveUntil|popAndPushNamed)'
                r'\(\s*(?:context\s*,\s*)?([A-Z]\w*\.\w+)'), 'constant'),
    (re.compile(r'Get\.(?:toNamed|offNamed|offAllNamed)\(\s*([A-Z]\w*\.\w+)\s*\)'), 'constant'),
    (re.compile(r'\.(?:go|push|replace|pushReplacement)\(\s*[\'"]([^\'"]+)'), 'path'),
    (re.compile(r'\.(?:goNamed|pushNamed|replaceNamed|pushReplacementNamed)\(\s*[\'"]([^\'"]+)'), 'name'),
    (re.compile(r'Navigator\.(?:of\([^)]*\)\.)?(?:pushNamed|pushReplacementNamed|pushNamedAndRemoveUntil|popAndPushNamed)'
                r'\(\s*(?:context\s*,\s*)?[\'"]([^\'"]+)'), 'path'),
    (re.compile(r'Get\.(?:toNamed|offNamed|offAllNamed)\(\s*[\'"]([^\'"]+)'), 'path'),
    (re.compile(r'(?:MaterialPageRoute|CupertinoPageRoute|PageRouteBuilder)\s*\([^;]*?=>\s*(?:const\s+)?([A-Z]\w+)\s*\(',
                re.S), 'class'),
    (re.compile(r'\b([A-Z]\w*(?:Page|Screen|View))\.(?:route|go|push)\s*\('), 'class'),
    (re.compile(r'Get\.(?:to|off|offAll)\(\s*\(\s*\)\s*=>\s*(?:const\s+)?([A-Z]\w+)'), 'class'),
    (re.compile(r'\.(?:go|push|replace)\(\s*(?:const\s+)?([A-Z]\w*Route)\s*\([^)]*\)\.location'), 'class'),
    (re.compile(r'\.(?:push|replace|navigate)\(\s*(?:const\s+)?([A-Z]\w+)Route\s*\('), 'autoroute'),
]


def scan_navigation(nc):
    out = []
    for rx, kind in NAV_RE:
        for m in rx.finditer(nc):
            out.append((kind, m.group(1), m.start()))
    return out


# --------------------------------------------------------------------------- supabase project files

def _split_top(s):
    parts, depth, cur, q = [], 0, '', None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
            continue
        if ch in "'\"":
            q = ch
        elif ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        if ch == ',' and depth == 0:
            parts.append(cur.strip()); cur = ''
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _sql_statements(sql):
    sql = re.sub(r'--[^\n]*', '', sql)
    sql = re.sub(r'/\*.*?\*/', '', sql, flags=re.S)
    out, cur, depth, q, dollar = [], '', 0, None, None
    i = 0
    while i < len(sql):
        ch = sql[i]
        if dollar:
            if sql.startswith(dollar, i):
                cur += dollar; i += len(dollar); dollar = None; continue
            cur += ch; i += 1; continue
        if q:
            cur += ch
            if ch == q:
                q = None
            i += 1; continue
        m = re.match(r'\$\w*\$', sql[i:])
        if m:
            dollar = m.group(0); cur += dollar; i += len(dollar); continue
        if ch == "'":
            q = ch
        elif ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        if ch == ';' and depth <= 0:
            if cur.strip():
                out.append(cur.strip())
            cur = ''
        else:
            cur += ch
        i += 1
    if cur.strip():
        out.append(cur.strip())
    return out


def _ident(s):
    s = s.strip().strip('"')
    return s.split('.')[-1].strip('"')


def _paren_after(text, keyword):
    m = re.search(keyword + r'\s*\(', text, re.I)
    if not m:
        return None
    start = m.end() - 1
    depth = 0
    for k in range(start, len(text)):
        if text[k] == '(':
            depth += 1
        elif text[k] == ')':
            depth -= 1
            if depth == 0:
                return re.sub(r'\s+', ' ', text[start + 1:k]).strip()
    return None


def scan_supabase_project(root):
    sb = {'present': False, 'projectId': None, 'migrations': [], 'tables': {}, 'functions': [], 'triggers': [],
          'buckets': [], 'edgeFunctions': [], 'views': []}
    sdir = os.path.join(root, 'supabase')
    sql_files = []
    for base in ('supabase', 'database', 'db', 'sql', 'backend/supabase'):
        b = os.path.join(root, base)
        if os.path.isdir(b):
            for r, ds, fs in os.walk(b):
                ds[:] = [d for d in ds if d not in ('functions', 'node_modules', '.temp')]
                for f in sorted(fs):
                    if f.endswith('.sql'):
                        sql_files.append(os.path.join(r, f))
    if os.path.isdir(sdir) or sql_files:
        sb['present'] = True
    cfg = _read(os.path.join(sdir, 'config.toml'))
    m = re.search(r'project_id\s*=\s*"([^"]+)"', cfg)
    if m:
        sb['projectId'] = m.group(1)
    for path in sorted(sql_files):
        rel = os.path.relpath(path, root).replace('\\', '/')
        sb['migrations'].append(rel)
        for stmt in _sql_statements(_read(path)):
            low = stmt.lower()
            flat = re.sub(r'\s+', ' ', stmt)
            m = re.match(r'create\s+(?:unlogged\s+)?table\s+(?:if\s+not\s+exists\s+)?([\w\."]+)\s*\(', stmt, re.I)
            if m:
                name = _ident(m.group(1))
                body = stmt[stmt.find('(') + 1:stmt.rfind(')')]
                cols = []
                for part in _split_top(body):
                    first = part.split()[0].lower() if part.split() else ''
                    if first in ('constraint', 'primary', 'foreign', 'unique', 'check', 'exclude', 'like'):
                        continue
                    toks = part.split()
                    if len(toks) < 2:
                        continue
                    ref = re.search(r'references\s+([\w\."]+)', part, re.I)
                    cols.append({'name': toks[0].strip('"'), 'type': toks[1],
                                 'pk': 'primary key' in part.lower(),
                                 'notNull': 'not null' in part.lower() or 'primary key' in part.lower(),
                                 'references': _ident(ref.group(1)) if ref else None})
                t = sb['tables'].setdefault(name, {'name': name, 'columns': [], 'rls': False, 'policies': [],
                                                   'file': rel})
                t['columns'] = cols; t['file'] = rel
                continue
            m = re.match(r'alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?([\w\."]+)\s+(.*)$', flat, re.I)
            if m:
                name = _ident(m.group(1))
                t = sb['tables'].setdefault(name, {'name': name, 'columns': [], 'rls': False, 'policies': [],
                                                   'file': rel})
                rest = m.group(2).lower()
                if 'enable row level security' in rest:
                    t['rls'] = True
                if 'disable row level security' in rest:
                    t['rls'] = False
                for am in re.finditer(r'add\s+column\s+(?:if\s+not\s+exists\s+)?"?(\w+)"?\s+([\w\(\)\[\]]+)', m.group(2), re.I):
                    if not any(c['name'] == am.group(1) for c in t['columns']):
                        t['columns'].append({'name': am.group(1), 'type': am.group(2), 'pk': False,
                                             'notNull': False, 'references': None})
                continue
            m = re.match(r'create\s+policy\s+(?:"([^"]+)"|(\w+))\s+on\s+([\w\."]+)(.*)$', flat, re.I | re.S)
            if m:
                name = _ident(m.group(3))
                rest = m.group(4)
                cmd = re.search(r'\bfor\s+(all|select|insert|update|delete)\b', rest, re.I)
                roles = re.search(r'\bto\s+([\w, ]+?)(?=\s+using|\s+with\s+check|$)', rest, re.I)
                t = sb['tables'].setdefault(name, {'name': name, 'columns': [], 'rls': False, 'policies': [],
                                                   'file': rel})
                t['policies'].append({'name': m.group(1) or m.group(2), 'command': (cmd.group(1).upper() if cmd else 'ALL'),
                                      'roles': [r.strip() for r in roles.group(1).split(',')] if roles else ['public'],
                                      'using': _paren_after(rest, r'\busing'),
                                      'withCheck': _paren_after(rest, r'\bwith\s+check'), 'file': rel})
                continue
            m = re.match(r'create\s+(?:or\s+replace\s+)?function\s+([\w\."]+)\s*\((.*?)\)\s*returns\s+(.+?)\s+'
                         r'(?:language|as|security|stable|immutable|volatile|set)\b', flat, re.I | re.S)
            if m:
                sb['functions'].append({'name': _ident(m.group(1)), 'args': m.group(2).strip(),
                                        'returns': m.group(3).strip(),
                                        'securityDefiner': 'security definer' in low, 'file': rel})
                continue
            m = re.match(r'create\s+(?:or\s+replace\s+)?(?:constraint\s+)?trigger\s+(\w+)\s+(before|after|instead\s+of)\s+'
                         r'(.+?)\s+on\s+([\w\."]+).*?execute\s+(?:function|procedure)\s+([\w\."]+)', flat, re.I)
            if m:
                sb['triggers'].append({'name': m.group(1), 'timing': m.group(2).upper(), 'events': m.group(3).upper(),
                                       'table': _ident(m.group(4)), 'function': _ident(m.group(5)), 'file': rel})
                continue
            m = re.match(r'create\s+(?:or\s+replace\s+)?(?:materialized\s+)?view\s+([\w\."]+)', flat, re.I)
            if m:
                sb['views'].append({'name': _ident(m.group(1)), 'file': rel})
                continue
            if re.match(r'insert\s+into\s+storage\.buckets', flat, re.I):
                vals = re.search(r'values\s*(.*)$', flat, re.I | re.S)
                if vals:
                    for bm in re.finditer(r'\(\s*\'([^\']+)\'\s*,\s*\'([^\']+)\'(?:\s*,\s*(true|false))?', vals.group(1), re.I):
                        sb['buckets'].append({'id': bm.group(1), 'name': bm.group(2),
                                              'public': (bm.group(3) or '').lower() == 'true', 'file': rel})
    fdir = os.path.join(sdir, 'functions')
    if os.path.isdir(fdir):
        for name in sorted(os.listdir(fdir)):
            p = os.path.join(fdir, name)
            if not os.path.isdir(p) or name.startswith(('_', '.')):
                continue
            entry = next((os.path.join(p, f) for f in ('index.ts', 'index.js', 'main.ts') if os.path.isfile(os.path.join(p, f))), None)
            if not entry:
                continue
            txt = _read(entry)
            sb['edgeFunctions'].append({
                'name': name, 'file': os.path.relpath(entry, root).replace('\\', '/'),
                'env': sorted(set(re.findall(r'Deno\.env\.get\(\s*[\'"](\w+)', txt))),
                'checksAuth': bool(re.search(r'auth\.getUser|Authorization|verify(?:Jwt|JWT)|jwt', txt)),
                'usesServiceRole': 'SERVICE_ROLE' in txt.upper(),
                'tables': sorted(set(re.findall(r'\.from\(\s*[\'"]([\w\-]+)', txt))),
            })
    sb['tables'] = sorted(sb['tables'].values(), key=lambda t: t['name'])
    return sb


# --------------------------------------------------------------------------- firebase project files

def parse_rules(text, kind):
    """Parse Firestore / Storage security rules into flat {path, ops, condition, line}."""
    rules = []
    nc, st = strip_dart(text)  # same comment/string syntax
    stack = []
    i = 0
    tokens = re.finditer(r'match\s+(/\S*)\s*\{|allow\s+([\w,\s]+?)\s*(?::\s*if\s+(.*?))?;|\}|\{', nc, re.S)
    for t in tokens:
        g = t.group(0)
        if g.startswith('match'):
            stack.append(t.group(1).strip())
        elif g.startswith('allow'):
            path = ''.join(p for p in stack if not p.startswith('/databases/') and not p.startswith('/b/'))
            cond = re.sub(r'\s+', ' ', t.group(3)).strip() if t.group(3) else 'true'
            rules.append({'path': path or '/', 'ops': [o.strip() for o in t.group(2).split(',') if o.strip()],
                          'condition': cond, 'line': text.count('\n', 0, t.start()) + 1})
        elif g == '}':
            if stack:
                stack.pop()
        elif g == '{':
            stack.append('')
    for r in rules:
        r['path'] = re.sub(r'/+', '/', r['path'])
    return rules


def scan_firebase_project(root):
    fb = {'present': False, 'projectId': None, 'services': [], 'firestoreRules': [], 'storageRules': [],
          'rulesFiles': [], 'indexes': 0, 'cloudFunctions': []}
    fj = os.path.join(root, 'firebase.json')
    conf = {}
    if os.path.isfile(fj):
        fb['present'] = True
        try:
            conf = json.loads(_read(fj))
            fb['services'] = sorted(k for k in conf.keys() if k not in ('flutter', 'emulators'))
        except ValueError:
            conf = {}

    def config_entries(service):
        value = conf.get(service, [])
        return value if isinstance(value, list) else [value]

    def configured_paths(service, field):
        return [entry[field] for entry in config_entries(service)
                if isinstance(entry, dict) and isinstance(entry.get(field), str) and entry[field]]
    rc = _read(os.path.join(root, '.firebaserc'))
    m = re.search(r'"default"\s*:\s*"([^"]+)"', rc)
    if m:
        fb['projectId'] = m.group(1)
    opts = _read(os.path.join(root, 'lib', 'firebase_options.dart'))
    if opts:
        fb['present'] = True
        m = re.search(r"projectId:\s*'([^']+)'", opts)
        if m and not fb['projectId']:
            fb['projectId'] = m.group(1)
    for name, key, service in (('firestore.rules', 'firestoreRules', 'firestore'),
                              ('storage.rules', 'storageRules', 'storage')):
        candidates = configured_paths(service, 'rules') + [name, os.path.join('firebase', name)]
        seen = set()
        for cand in candidates:
            normalized = os.path.normpath(cand)
            p = os.path.realpath(os.path.join(root, normalized))
            if normalized in seen or not _is_within(p, root) or not os.path.isfile(p):
                continue
            seen.add(normalized)
            fb[key].extend(parse_rules(_read(p), key))
            fb['rulesFiles'].append(normalized.replace('\\', '/'))

    index_candidates = configured_paths('firestore', 'indexes') + ['firestore.indexes.json']
    for cand in index_candidates:
        p = os.path.realpath(os.path.join(root, os.path.normpath(cand)))
        if _is_within(p, root) and os.path.isfile(p):
            try:
                fb['indexes'] = len(json.loads(_read(p)).get('indexes', []))
            except ValueError:
                pass
            break

    function_sources = configured_paths('functions', 'source') or ['functions']
    for source in dict.fromkeys(function_sources):
        fdir = os.path.realpath(os.path.join(root, source))
        if not _is_within(fdir, root) or not os.path.isdir(fdir):
            continue
        for r, ds, fs in os.walk(fdir):
            ds[:] = [d for d in ds if d not in ('node_modules', 'lib', 'build', 'venv', '__pycache__')]
            for f in fs:
                if not f.endswith(('.ts', '.js', '.py')) or f.endswith('.d.ts') or '.test.' in f or '.spec.' in f:
                    continue
                path = os.path.join(r, f)
                txt = _read(path)
                rel = os.path.relpath(path, root).replace('\\', '/')
                for m in re.finditer(r'exports\.(\w+)\s*=\s*functions(?:\s*\.\s*\w+\([^)]*\))*\s*\.\s*([\w\.]+?)'
                                     r'(?:\(\s*[\'"]([^\'"]*)[\'"]\s*\))?\s*\.\s*(on\w+)', txt):
                    fb['cloudFunctions'].append({'name': m.group(1), 'trigger': f"{m.group(2)}.{m.group(4)}",
                                                 'resource': m.group(3), 'file': rel})
                for m in re.finditer(r'exports\.(\w+)\s*=\s*functions(?:\s*\.\s*\w+\([^)]*\))*\s*\.\s*https\s*\.\s*(onCall|onRequest)', txt):
                    if not any(c['name'] == m.group(1) for c in fb['cloudFunctions']):
                        fb['cloudFunctions'].append({'name': m.group(1), 'trigger': f'https.{m.group(2)}',
                                                     'resource': None, 'file': rel})
                for m in re.finditer(r'export\s+const\s+(\w+)\s*=\s*(onCall|onRequest|onDocument\w+|onSchedule|onObject\w+|'
                                     r'onValue\w+|onMessagePublished|beforeUserCreated|beforeUserSignedIn|onTaskDispatched)'
                                     r'\s*(?:<[^>]*>)?\(\s*(?:[\'"]([^\'"]+)[\'"]|\{[^}]*?(?:document|schedule|ref)\s*:\s*[\'"]([^\'"]+))?', txt):
                    fb['cloudFunctions'].append({'name': m.group(1), 'trigger': m.group(2),
                                                 'resource': m.group(3) or m.group(4), 'file': rel})
                for m in re.finditer(r'@(https_fn\.on_call|https_fn\.on_request|firestore_fn\.on_document_\w+|'
                                     r'scheduler_fn\.on_schedule)\(([^)]*)\)\s*\ndef\s+(\w+)', txt):
                    res = re.search(r'[\'"]([^\'"]+)', m.group(2))
                    fb['cloudFunctions'].append({'name': m.group(3), 'trigger': m.group(1),
                                                 'resource': res.group(1) if res else None, 'file': rel})
        if fb['cloudFunctions']:
            fb['present'] = True
    if fb['firestoreRules'] or fb['storageRules']:
        fb['present'] = True
    return fb


def rule_matches(rule_path, coll_path):
    """Does a rules `match` path cover a collection path like users/{id}/orders?"""
    rp = [s for s in rule_path.strip('/').split('/') if s]
    cp = [s for s in coll_path.strip('/').split('/') if s]
    i = 0
    for seg in rp:
        if seg.startswith('{') and seg.endswith('=**}'):
            return True
        if i >= len(cp):
            return i > 0
        if seg.startswith('{'):
            i += 1
            continue
        if cp[i].startswith('{') or seg == cp[i]:
            i += 1
            continue
        return False
    return i >= len(cp) or (i == len(cp) - 1 and cp[-1].startswith('{'))


# --------------------------------------------------------------------------- feature grouping

FEATURE_DIRS = ('features', 'feature', 'modules', 'module', 'screens', 'pages', 'views', 'presentation', 'ui')
LAYER_DIRS = {'presentation', 'domain', 'data', 'application', 'infrastructure', 'ui', 'view', 'views', 'pages',
              'screens', 'widgets', 'bloc', 'blocs', 'cubit', 'cubits', 'providers', 'provider', 'controllers',
              'controller', 'repositories', 'repository', 'datasources', 'data_sources', 'models', 'model',
              'entities', 'services', 'service', 'usecases', 'use_cases', 'state', 'states', 'notifiers',
              'viewmodels', 'view_models', 'logic', 'usescases', 'src', 'lib', 'components'}
NAME_SUFFIXES = r'[_.](screen|page|view|body|cubit|bloc|state|event|provider|providers|notifier|controller|' \
                r'view_model|viewmodel|store|repository_impl|repository|repo|service|model|entity|' \
                r'remote_data_source|local_data_source|remote_datasource|local_datasource|data_source|datasource|' \
                r'usecase|use_case|api|client|widget|dto|routes?|interface|impl|utils?|helper|extension|constants?)$'
SHARED = {'core', 'common', 'shared', 'utils', 'util', 'config', 'constants', 'theme', 'helpers', 'di', 'http', 'l10n',
          'generated', 'gen', 'routes', 'router', 'routing', 'app', 'widgets', 'services', 'network'}


def feature_of(rel, use_dirs):
    parts = rel.split('/')
    if parts and parts[0] == 'lib':
        parts = parts[1:]
    stem = re.sub(r'\.dart$', '', parts[-1])
    stem2 = stem
    while True:
        stripped = re.sub(NAME_SUFFIXES, '', stem2)
        if stripped == stem2:
            break
        stem2 = stripped

    if len(parts) > 1 and parts[0] in SHARED and parts[1] in SHARED:
        return 'core'

    # Hybrid layer-first layouts may coexist with feature-first folders in
    # the same app. Resolve the explicit layer/<feature> shape before using
    # the global feature-first heuristic.
    if len(parts) > 2 and parts[0] in LAYER_DIRS:
        if parts[1] in SHARED:
            return 'core'
        if parts[0] == 'presentation' and parts[1] in ('journey', 'module', 'modules'):
            if parts[2] not in LAYER_DIRS and parts[2] not in SHARED:
                return parts[2]
        elif parts[1] not in LAYER_DIRS and parts[1] not in SHARED:
            return parts[1]

    # Explicit feature-first layouts are the strongest signal.
    if use_dirs:
        for i, p in enumerate(parts[:-1]):
            if p in FEATURE_DIRS and i + 1 < len(parts) - 1 and parts[i + 1] not in LAYER_DIRS:
                return parts[i + 1]
        if len(parts) > 1 and parts[0] in SHARED:
            return 'core'

    # Hybrid layer-first projects can still have a feature folder directly
    # below a layer (for example lib/data/auth/repository.dart).
    if len(parts) > 2 and parts[0] in LAYER_DIRS:
        if parts[0] == 'presentation' and parts[1] in ('journey', 'module', 'modules'):
            if parts[2] not in LAYER_DIRS and parts[2] not in SHARED:
                return parts[2]
        elif parts[1] not in LAYER_DIRS and parts[1] not in SHARED:
            return parts[1]

    # Layer-first projects often place a feature name in the file itself:
    # data/datasources/remote/todo_remote_datasource.dart,
    # domain/usecases/todo_usecase.dart, etc.
    if not use_dirs and len(parts) > 1 and parts[0] in LAYER_DIRS:
        if parts[0] == 'presentation' and len(parts) > 2:
            if parts[1] in ('journey', 'module', 'modules') and parts[2] not in LAYER_DIRS:
                return parts[2]
        if len(parts) > 1 and parts[1] in SHARED:
            return 'core'
        if stem2 in SHARED or stem2.startswith(('base_', 'shared_', 'common_')):
            return 'core'
        if stem2 and stem2 != stem:
            return stem2
        if len(parts) > 1 and parts[1] not in LAYER_DIRS and parts[1] not in SHARED:
            return parts[1]

    if not use_dirs and len(parts) > 1 and parts[0] not in SHARED and parts[0] not in LAYER_DIRS:
        return parts[0]  # lib/<feature>/{bloc,view,widgets}/... without a features/ folder
    if not use_dirs and len(parts) > 2 and (parts[0] in LAYER_DIRS or parts[0] in SHARED) \
            and parts[1] not in LAYER_DIRS and parts[1] not in SHARED:
        return parts[1]  # lib/{pages,providers,services}/<feature>/... (layer-first with domain folders)
    if stem2 == stem and (len(parts) == 1 or parts[0] in SHARED):
        return 'core'
    if stem2.startswith(('base_', 'shared_', 'common_')):
        return 'core'
    return stem2 or 'core'


# --------------------------------------------------------------------------- main scan

def _walk_dart(root):
    lib = os.path.join(root, 'lib')
    for r, ds, fs in os.walk(lib):
        ds[:] = [d for d in ds if d not in SKIP_DIRS and not d.startswith('.')]
        for f in sorted(fs):
            if f.endswith('.dart') and not f.endswith(GENERATED_SUFFIXES):
                yield os.path.join(r, f)


def _jwt_role(token):
    try:
        payload = token.split('.')[1]
        payload += '=' * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload.encode())).get('role')
    except Exception:
        return None


def _is_within(path, root):
    """Return whether path resolves inside root (including path-boundary checks)."""
    path = os.path.realpath(path)
    root = os.path.realpath(root)
    try:
        return os.path.commonpath((path, root)) == root
    except ValueError:  # Different drives on Windows.
        return False


def find_flutter_root(start):
    """Find a Flutter app by its actual SDK dependency, not a text substring."""
    candidates = ('', 'app', 'mobile', 'client', 'flutter', 'frontend', 'apps/mobile', 'apps/app',
                  'packages/app', 'packages/mobile')
    for cand in candidates:
        p = os.path.join(start, cand, 'pubspec.yaml') if cand else os.path.join(start, 'pubspec.yaml')
        if not os.path.isfile(p):
            continue
        pub = parse_pubspec(p)
        if pub['dependencies'].get('flutter') == 'sdk':
            return os.path.dirname(p)
    return None


def scan_flutter(root, project_root=None):
    project_root = project_root or root
    pub = parse_pubspec(os.path.join(root, 'pubspec.yaml'))
    deps = dict(pub['dependencies'])
    dev = dict(pub['dev_dependencies'])
    # local path packages (packages/auth_repository, ...) are part of the app: scan them too
    local_pkgs, queue = {}, [(root, pub)]
    while queue:
        base, pb = queue.pop()
        for name, rp in pb['paths'].items():
            pr = os.path.normpath(os.path.join(base, rp))
            if name in local_pkgs or not os.path.isfile(os.path.join(pr, 'pubspec.yaml')):
                continue
            if not _is_within(pr, project_root):
                continue
            local_pkgs[name] = pr
            sub_pub = parse_pubspec(os.path.join(pr, 'pubspec.yaml'))
            queue.append((pr, sub_pub))
    all_deps = dict(deps)
    for pr in local_pkgs.values():
        for k, v in parse_pubspec(os.path.join(pr, 'pubspec.yaml'))['dependencies'].items():
            all_deps.setdefault(k, v)
    stack = {'state': [], 'backend': [], 'routing': [], 'di': [], 'network': [], 'localStorage': [],
             'codegen': [], 'payments': [], 'notifications': [], 'analytics': [], 'localization': []}
    for pkg, label in STATE_PACKAGES:
        if pkg in all_deps and label not in stack['state']:
            stack['state'].append(label)
    for pkg, label in BACKEND_PACKAGES.items():
        if pkg in all_deps and label not in stack['backend']:
            stack['backend'].append(label)
    for cat, pkgs in CATEGORY_PACKAGES.items():
        for p in pkgs:
            if (p in all_deps or p in dev) and p not in stack[cat]:
                if p == 'get' and cat != 'routing' and 'GetX' not in stack['state']:
                    continue
                stack[cat].append(p)
    if 'REST' not in stack['backend'] and any(p in all_deps for p in ('dio', 'http', 'retrofit', 'chopper')):
        stack['backend'].append('REST API')

    has = {'supabase': 'Supabase' in stack['backend'], 'firebase': 'Firebase' in stack['backend']}
    files = [(p, None) for p in _walk_dart(root)]
    for name, pr in sorted(local_pkgs.items()):
        files += [(p, name) for p in _walk_dart(pr)]
    use_dirs = any(re.search(r'/lib/(?:\w+/)*?(?:features?|modules?)/', f.replace('\\', '/')) for f, _ in files)

    file_infos, symbols = [], {}
    for path, pkg in files:
        rel = os.path.relpath(path, root).replace('\\', '/')
        src = _read(path)
        nc, st = strip_dart(src)
        classes = parse_classes(src, nc, st)
        enums = parse_enums(src, nc, st)
        providers = []
        for m in PROVIDER_DEF_RE.finditer(nc):
            mods = [x for x in m.group(3).split('.') if x]
            gen = _generic_args('<' + m.group(4) + '>') if m.group(4) else []
            body_start = m.end() - 1
            body_end = match_brace(st, body_start, '(', ')')
            providers.append({'name': m.group(1), 'type': m.group(2), 'modifiers': mods, 'generics': gen,
                              'start': m.start(), 'bodyStart': body_start, 'end': body_end,
                              'line': src.count('\n', 0, m.start()) + 1})
        for m in RIVERPOD_FN_RE.finditer(nc):
            providers.append({'name': m.group(1) + 'Provider', 'type': '@riverpod', 'modifiers': [], 'generics': [],
                              'start': m.start(), 'bodyStart': m.end(), 'end': match_brace(st, st.find('{', m.end()))
                              if st.find('{', m.end()) != -1 else m.end(),
                              'line': src.count('\n', 0, m.start()) + 1})
        if 'signals' in all_deps or 'signals_flutter' in all_deps:
            for m in SIGNAL_DEF_RE.finditer(nc):
                providers.append({'name': m.group(1), 'type': 'Signals', 'modifiers': [], 
                                  'generics': [m.group(2)] if m.group(2) else [],
                                  'start': m.start(), 'bodyStart': m.end() - 1,
                                  'end': match_brace(st, m.end() - 1, '(', ')'),
                                  'line': src.count('\n', 0, m.start()) + 1})
        if 'redux' in all_deps or 'flutter_redux' in all_deps:
            for m in REDUX_STORE_RE.finditer(nc):
                providers.append({'name': m.group(1), 'type': 'Redux Store', 'modifiers': [],
                                  'generics': [m.group(2)] if m.group(2) else [],
                                  'start': m.start(), 'bodyStart': m.end() - 1,
                                  'end': match_brace(st, m.end() - 1, '(', ')'),
                                  'line': src.count('\n', 0, m.start()) + 1})
        if 'states_rebuilder' in all_deps:
            for m in STATES_REBUILDER_RE.finditer(nc):
                providers.append({'name': m.group(1), 'type': 'States Rebuilder', 'modifiers': [],
                                  'generics': [m.group(3)] if m.group(3) else [],
                                  'start': m.start(), 'bodyStart': m.end() - 1,
                                  'end': match_brace(st, m.end() - 1, '(', ')'),
                                  'line': src.count('\n', 0, m.start()) + 1})

        calls = scan_calls(nc, st, has)
        info = {'path': rel, 'src': src, 'nc': nc, 'st': st, 'classes': classes, 'providers': providers,
                'calls': calls, 'enums': enums, 'feature': pkg or feature_of(rel, use_dirs), 'package': pkg, 'routes': scan_routes(nc, st),
                'nav': scan_navigation(nc), 'loc': src.count('\n') + 1,
                'imports': re.findall(r'import\s+[\'"]([^\'"]+)', nc)}
        file_infos.append(info)
        for c in classes:
            kind, sub = classify(c)
            if kind == 'widget' and not c['name'].startswith('_') and not re.search(r'(Widget|Tile|Item|Card|Button|Dialog|Sheet|Field|Bar|Icon|Image|'
                                                  r'Indicator|Row|List|Grid|Badge|Chip|Loader|Avatar|Section|Form)$', c['name']):
                body = nc[c['start']:c['end'] + 1]
                for c2 in classes:
                    if re.search(r'State\s*<\s*' + re.escape(c['name']) + r'\s*>', c2['extends']):
                        body += nc[c2['start']:c2['end'] + 1]
                if re.search(r'\b(Scaffold|CupertinoPageScaffold|SliverScaffold)\s*\(', body):
                    kind = 'screen'
            c['kind'], c['sub'] = kind, sub
            symbols.setdefault(c['name'], ('model' if kind == 'stateClass' else kind, rel))
            if kind == 'state' and sub == 'Riverpod generator':
                symbols.setdefault(lower_camel(c['name']) + 'Provider', ('provider', rel))
        for enum in enums:
            symbols.setdefault(enum['name'], ('model', rel))
        for p in providers:
            symbols.setdefault(p['name'], ('provider', rel))

    feat_names = {fi['feature'] for fi in file_infos}
    for fi in file_infos:  # merge `doctors` into `doctor` when both exist (layer-first naming drift)
        f = fi['feature']
        if f.endswith('s') and f[:-1] in feat_names:
            fi['feature'] = f[:-1]
        elif f.endswith('es') and f[:-2] in feat_names:
            fi['feature'] = f[:-2]
    ident_re = re.compile(r'\b[A-Za-z_]\w*\b')
    interesting = {k: v for k, v in symbols.items() if v[0] in ('state', 'repository', 'usecase', 'provider', 'model', 'screen')}

    def refs(text, exclude):
        found = []
        for tok in set(ident_re.findall(text)):
            if tok in interesting and tok != exclude:
                found.append(tok)
        return sorted(found)

    screens, states, repos, usecases, models, providers_out, widgets = [], [], [], [], [], [], 0
    routes, calls_out, nav_edges = [], [], []
    for fi in file_infos:
        cls_spans = []
        for enum in fi.get('enums', []):
            models.append({'name': enum['name'], 'file': fi['path'], 'line': enum['line'],
                           'feature': fi['feature'], 'enum': True, 'values': enum['values']})
        for c in fi['classes']:
            body = fi['nc'][c['start']:c['end'] + 1]
            entry = {'name': c['name'], 'file': fi['path'], 'line': c['line'], 'feature': fi['feature']}
            if c['kind'] in ('screen', 'widgetState'):
                cls_spans.append((c['start'], c['end'], c['name'] if c['kind'] == 'screen' else None, c))
            else:
                cls_spans.append((c['start'], c['end'], c['name'], c))
            if c['kind'] == 'screen':
                # include the paired State<...> class body in the screen's references
                state_body = ''
                for c2 in fi['classes']:
                    if c2['kind'] == 'widgetState' and re.search(r'State\s*<\s*' + c['name'] + r'\s*>', c2['extends']):
                        state_body += fi['nc'][c2['start']:c2['end'] + 1]
                        c2['owner'] = c['name']
                entry.update({'widgetType': c['sub'], 'uses': refs(body + state_body, c['name']),
                              'annotations': c['annotations']})
                screens.append(entry)
            elif c['kind'] == 'widget':
                widgets += 1
            elif c['kind'] == 'state':
                gen = _generic_args(c['extends'])
                st_type = gen[-1] if gen else None
                ev_type = gen[0] if c['sub'] == 'Bloc' and len(gen) > 1 else None
                events = []
                if c['sub'] == 'Bloc':
                    events = sorted(set(re.findall(r'\bon\s*<\s*(\w+)\s*>', body)))
                methods = sorted(set(m for m in re.findall(r'\n\s+(?:' + GEN_RET + r'|void)\s+(\w+)\s*\(', body)
                                     if not m.startswith('_')))
                entry.update({'kind': c['sub'], 'stateType': st_type, 'eventType': ev_type, 'events': events,
                              'methods': methods, 'uses': refs(body, c['name'])})
                states.append(entry)
            elif c['kind'] == 'repository':
                entry.update({'role': c['sub'], 'implements': c['implements'], 'uses': refs(body, c['name']),
                              'methods': sorted(set(m for m in re.findall(GEN_RET + r'\s+(\w+)\s*\(', body)
                                                    if not m.startswith('_')))})
                repos.append(entry)
            elif c['kind'] == 'usecase':
                entry.update({'uses': refs(body, c['name'])})
                usecases.append(entry)
            elif c['kind'] == 'other' and re.search(r'\b(fromJson|toJson|fromMap|toMap|fromFirestore)\b', body):
                c['kind'] = 'model'
                entry.update({'freezed': False, 'json': True})
                models.append(entry)
            elif c['kind'] == 'stateClass':
                entry.update({'stateClass': True, 'freezed': 'freezed' in c['annotations'],
                              'json': 'fromJson' in body})
                models.append(entry)
            elif c['kind'] == 'model':
                entry.update({'freezed': 'freezed' in c['annotations'], 'json': 'fromJson' in body})
                models.append(entry)
        for p in fi['providers']:
            body = fi['nc'][p['start']:p['end'] + 1]
            target = None
            if p['generics']:
                target = p['generics'][0]
            created = re.search(r'=>\s*(?:\w+\.)?([A-Z]\w+)\s*\(', body)
            if created and created.group(1) in symbols:
                target = created.group(1)
            providers_out.append({'name': p['name'], 'type': p['type'], 'modifiers': p['modifiers'],
                                  'creates': target, 'file': fi['path'], 'line': p['line'], 'feature': fi['feature'],
                                  'uses': refs(body, p['name'])})
        for call in fi['calls']:
            owner = None
            for (s, e, nm, c) in cls_spans:
                if s <= call['pos'] <= e:
                    if c.get('kind') == 'widgetState':
                        nm = c.get('owner') or c['name']
                    if owner is None or s >= owner[0]:
                        owner = (s, nm)
            if owner is None:
                for p in fi['providers']:
                    if p['start'] <= call['pos'] <= p['end']:
                        owner = (p['start'], p['name'])
            d = {k: v for k, v in call.items() if k != 'pos'}
            d.update({'file': fi['path'], 'line': fi['src'].count('\n', 0, call['pos']) + 1,
                      'owner': owner[1] if owner else None, 'feature': fi['feature']})
            calls_out.append(d)
        for r in fi['routes']:
            r = dict(r); r['file'] = fi['path']
            routes.append(r)
        for kind, val, pos in fi['nav']:
            owner = None
            for start, end, name, cls in cls_spans:
                if start <= pos <= end:
                    resolved_name = cls.get('owner') or cls['name'] if cls.get('kind') == 'widgetState' else cls['name']
                    if owner is None or start >= owner[0]:
                        owner = (start, resolved_name)
            nav_edges.append({'from': owner[1] if owner else fi['path'],
                              'kind': kind, 'to': val, 'file': fi['path']})

    # ---- resolve routes -> screens and navigation edges
    screen_names = {s['name'] for s in screens}
    for r in routes:  # auto_route `HomeRoute.page` -> HomeScreen / HomePage / Home
        t = r.get('target')
        if t and t not in screen_names:
            for suf in ('Screen', 'Page', 'View'):
                if t + suf in screen_names or (t not in symbols and t + suf in symbols):
                    r['target'] = t + suf
                    break
    route_constants = {}
    const_re = re.compile(r'\b(?:static\s+)?const(?:\s+[\w<>?, ]+)?\s+(\w+)\s*=\s*[\'"]([^\'"]+)[\'"]')
    for fi in file_infos:
        for cm in const_re.finditer(fi['nc']):
            route_constants.setdefault(cm.group(1), cm.group(2))
        for cm in re.finditer(r'\bclass\s+(\w+)[^{]*\{', fi['st']):
            class_open = fi['st'].find('{', cm.start())
            class_end = match_brace(fi['st'], class_open, '{', '}')
            if class_end < 0:
                continue
            class_body = fi['nc'][class_open:class_end]
            for const_match in const_re.finditer(class_body):
                route_constants[cm.group(1) + '.' + const_match.group(1)] = const_match.group(2)

    for route in routes:
        route['_pathExpression'] = route.get('path') or ''
        route_path = route.get('path') or ''
        for constant, value in route_constants.items():
            if route_path == constant:
                route['path'] = value
            full_path = route.get('fullPath') or ''
            if full_path == constant or full_path.startswith(constant + '/'):
                route['fullPath'] = value + full_path[len(constant):]
            if route.get('name') == constant:
                route['name'] = value

    route_by_path, route_by_name = {}, {}
    for r in routes:
        if r.get('fullPath'):
            route_by_path.setdefault(r['fullPath'], r)
        if r.get('_pathExpression'):
            route_by_path.setdefault(r['_pathExpression'], r)
        if r.get('name'):
            route_by_name.setdefault(r['name'], r)
        if r.get('target') and r['target'] not in screen_names and r['target'] in symbols \
                and symbols[r['target']][0] in ('widget', 'other'):
            for fi in file_infos:
                for c in fi['classes']:
                    if c['name'] == r['target'] and c['kind'] == 'widget':
                        c['kind'] = 'screen'
                        screens.append({'name': c['name'], 'file': fi['path'], 'line': c['line'],
                                        'feature': fi['feature'], 'widgetType': c['sub'], 'annotations': c['annotations'],
                                        'uses': refs(fi['nc'][c['start']:c['end'] + 1], c['name'])})
                        screen_names.add(c['name'])
                        widgets -= 1
    for s in screens:
        s['routes'] = sorted({r.get('fullPath') or r.get('path') for r in routes if r.get('target') == s['name']} - {None, ''})
    for e in nav_edges:
        tgt = None
        if e['kind'] == 'class':
            if e['to'] in screen_names:
                tgt = e['to']
            else:
                typed_route = route_by_name.get(e['to'])
                tgt = typed_route.get('target') if typed_route else None
        elif e['kind'] == 'autoroute':
            tgt = e['to'] if e['to'] in screen_names else (e['to'] + 'Screen' if e['to'] + 'Screen' in screen_names
                                                           else (e['to'] + 'Page' if e['to'] + 'Page' in screen_names else None))
        elif e['kind'] == 'constant':
            resolved = route_constants.get(e['to'], e['to'])
            path = resolved.split('?')[0]
            r = route_by_path.get(e['to']) or route_by_path.get(path) or route_by_name.get(resolved)
            tgt = r.get('target') if r else None
        else:
            path = e['to'].split('?')[0]
            r = route_by_name.get(e['to']) if e['kind'] == 'name' else route_by_path.get(path)
            if not r and e['kind'] == 'path':
                for rp, rr in route_by_path.items():
                    if re.fullmatch(re.sub(r':\w+', r'[^/]+', re.escape(rp).replace('\\:', ':')), path):
                        r = rr; break
            tgt = r.get('target') if r else None
        e['toScreen'] = tgt
    for route in routes:
        route.pop('_pathExpression', None)
    for s in screens:
        s['navigatesTo'] = sorted({e['toScreen'] for e in nav_edges if e['from'] == s['name'] and e.get('toScreen')
                                   and e['toScreen'] != s['name']})

    # ---- link state <-> providers <-> screens
    prov_by_name = {p['name']: p for p in providers_out}
    for s in states:
        s['providers'] = sorted(p['name'] for p in providers_out if p['creates'] == s['name'])
        if s['kind'] == 'Riverpod generator':
            s['providers'].append(lower_camel(s['name']) + 'Provider')
        s['usedByScreens'] = sorted(sc['name'] for sc in screens if s['name'] in sc['uses']
                                    or any(pn in sc['uses'] for pn in s['providers']))
    for sc in screens:
        sc['state'] = sorted({st['name'] for st in states if sc['name'] in st['usedByScreens']})

    # ---- backend resources from code
    sb = scan_supabase_project(project_root) if has['supabase'] or os.path.isdir(os.path.join(project_root, 'supabase')) else None
    fb = scan_firebase_project(project_root) if has['firebase'] or os.path.isfile(os.path.join(project_root, 'firebase.json')) else None

    def owners_for(kind, target):
        return sorted({c['owner'] for c in calls_out if c['kind'] == kind and c['target'] == target and c['owner']})

    code_tables = sorted({c['target'] for c in calls_out if c['kind'] == 'table'})
    code_collections = sorted({c['target'] for c in calls_out if c['kind'] == 'collection'})

    # ---- findings
    findings = []

    def finding(sev, title, detail, file=None):
        findings.append({'severity': sev, 'title': title, 'detail': detail, 'file': file})

    for fi in file_infos:
        for tok in set(re.findall(r'eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}', fi['src'])):
            if _jwt_role(tok) == 'service_role':
                finding('critical', 'Supabase service_role key inside the app',
                        'This key bypasses every RLS policy. Anyone can extract it from the APK/IPA. Move the '
                        'privileged work to an Edge Function and rotate the key now.', fi['path'])
        if re.search(r'\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{10,}\b', fi['src']):
            finding('critical', 'Stripe secret key inside the app', 'Secret keys must live on the server only.', fi['path'])
        if re.search(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----', fi['src']):
            finding('critical', 'Private key embedded in the Flutter app',
                    'Remove private keys from the client bundle and rotate the exposed key.', fi['path'])
        for m in re.finditer(r'\b(?:api[_-]?key|secret|password|private[_-]?key|access[_-]?token|auth[_-]?token)\s*[:=]\s*[\'"]([^\'"\s]{16,})[\'"]', fi['nc'], re.I):
            if 'anonKey' in fi['nc'][max(0, m.start() - 20):m.start() + 20] or 'firebase_options' in fi['path']:
                continue
            finding('warning', 'Hard-coded secret-looking string',
                    'Check whether this value is really public. Prefer --dart-define or a backend call.', fi['path'])
            break
    if sb and sb['present']:
        sb_tables = {t['name']: t for t in sb['tables']}
        for t in sb['tables']:
            if t['columns'] and not t['rls']:
                finding('critical', f"RLS is OFF on table `{t['name']}`",
                        'With RLS disabled, the anon key that ships in the app can read and write every row.', t['file'])
            elif t['rls'] and not t['policies']:
                finding('info', f"RLS on `{t['name']}` with no policies",
                        'Nobody can access this table from the app (deny all). Fine if only Edge Functions use it.', t['file'])
            for p in t['policies']:
                u = (p.get('using') or '').strip().lower()
                w = (p.get('withCheck') or '').strip().lower()
                if u == 'true' or (p['command'] in ('INSERT', 'UPDATE', 'ALL') and w == 'true'):
                    finding('warning', f"Policy `{p['name']}` on `{t['name']}` is open to everyone",
                            f"{p['command']} with condition `true`. Make sure that is intended.", p['file'])
        for name in code_tables:
            if name not in sb_tables and sb['migrations']:
                finding('info', f"Table `{name}` is used in code but not found in migrations",
                        'It was probably created from the dashboard. Pull it with `supabase db pull` so it is versioned '
                        'and its RLS can be reviewed.', None)
        for f in sb['functions']:
            if f['securityDefiner']:
                finding('warning', f"`{f['name']}()` is SECURITY DEFINER",
                        'It runs with owner rights and skips RLS. Check it validates auth.uid() and set search_path.', f['file'])
        for ef in sb['edgeFunctions']:
            if not ef['checksAuth']:
                finding('warning', f"Edge Function `{ef['name']}` does not check the caller",
                        'No getUser()/Authorization check found. Anyone with the URL can call it.', ef['file'])
        for b in sb['buckets']:
            if b['public']:
                finding('info', f"Storage bucket `{b['name']}` is public", 'Files are readable by URL without login.', b['file'])
    if fb and fb['present']:
        for kind, rules in (('Firestore', fb['firestoreRules']), ('Storage', fb['storageRules'])):
            for r in rules:
                c = r['condition'].strip()
                writes = [o for o in r['ops'] if o in ('write', 'create', 'update', 'delete')]
                if c == 'true' and not writes:
                    finding('info', f"{kind}: `{r['path']}` is publicly readable",
                            'Anyone can read it without signing in. Fine for public catalogs only.', None)
                elif c == 'true':
                    finding('critical', f"{kind} rule allows {', '.join(r['ops'])} to everyone on `{r['path']}`",
                            'Condition is `true` (or missing). Anyone with your project id can do this.', None)
                elif 'request.time <' in c:
                    finding('critical', f"{kind} rules are in test mode on `{r['path']}`",
                            'Time-limited open access. Replace with real auth-based rules before launch.', None)
                elif re.fullmatch(r'request\.auth\s*!=\s*null', c) and any(o in r['ops'] for o in ('write', 'create', 'update', 'delete')):
                    finding('warning', f"{kind}: any signed-in user can {', '.join(r['ops'])} `{r['path']}`",
                            'Usually you want to compare request.auth.uid with the document owner.', None)
        if fb['rulesFiles'] and fb['firestoreRules']:
            for coll in code_collections:
                if not any(rule_matches(r['path'], coll) for r in fb['firestoreRules']):
                    finding('warning', f"No Firestore rule matches `{coll}`",
                            'Requests to it will be denied (or a wildcard rule you did not expect applies).', None)
        elif has['firebase'] and code_collections:
            finding('warning', 'firestore.rules not found in the repo',
                    'Rules edited only in the console are not reviewed or versioned. Run `firebase init firestore`.', None)

    # ---- features
    feats = {}

    def fget(name):
        return feats.setdefault(name, {'id': name, 'name': name.replace('_', ' ').title(), 'screens': [], 'state': [],
                                       'providers': [], 'repositories': [], 'usecases': [], 'models': [],
                                       'files': [], 'loc': 0, 'backend': {}})
    for fi in file_infos:
        f = fget(fi['feature']); f['files'].append(fi['path']); f['loc'] += fi['loc']
    for key, items in (('screens', screens), ('state', states), ('repositories', repos), ('usecases', usecases),
                       ('models', models), ('providers', providers_out)):
        for it in items:
            fget(it['feature'])[key].append(it['name'])
    for c in calls_out:
        f = fget(c['feature'])
        f['backend'].setdefault(c['kind'], [])
        if c['target'] not in f['backend'][c['kind']]:
            f['backend'][c['kind']].append(c['target'])
    core = fget('core')
    for fid in list(feats):  # folders that only hold widgets/models/utils are not features: fold into core
        f = feats[fid]
        if fid != 'core' and not (f['screens'] or f['state'] or f['providers'] or f['repositories'] or f['usecases']
                                  or f['backend']):
            core['files'] += f['files']; core['loc'] += f['loc']; core['models'] += f['models']
            del feats[fid]
    features = sorted(feats.values(), key=lambda f: (f['id'] == 'core', -len(f['screens']), f['id']))

    meta = {
        'mode': 'flutter',
        'displayName': (pub['name'] or os.path.basename(root)).replace('_', ' ').title(),
        'package': pub['name'], 'description': pub['description'] or '', 'version': pub['version'] or '0.0.0',
        'generatedAt': datetime.date.today().isoformat(), 'dartSdk': pub['sdk'], 'flutterSdk': pub['flutterSdk'],
        'appRoot': os.path.relpath(root, project_root).replace('\\', '/') if root != project_root else '.',
        'architectureStyle': 'feature-first' if use_dirs else 'layer-first',
    }
    stats = {'dartFiles': len(file_infos), 'loc': sum(f['loc'] for f in file_infos), 'screens': len(screens),
             'stateHolders': len(states), 'providers': len(providers_out), 'repositories': len(repos),
             'models': len(models), 'widgets': widgets, 'routes': len(routes), 'backendCalls': len(calls_out),
             'features': len([f for f in features if f['id'] != 'core'])}
    base_urls = sorted({m.group(1) for fi in file_infos
                        for m in re.finditer(r'baseUrl\s*[:=]\s*[\'"]([^\'"]+)', fi['nc'])})
    meta['apiBaseUrls'] = base_urls
    backend = {'supabase': sb, 'firebase': fb,
               'codeTables': [{'name': t, 'ops': sorted({o for c in calls_out if c['kind'] == 'table' and c['target'] == t for o in c['ops']}),
                               'usedBy': owners_for('table', t)} for t in code_tables],
               'codeCollections': [{'name': t, 'ops': sorted({o for c in calls_out if c['kind'] == 'collection' and c['target'] == t for o in c['ops']}),
                                    'usedBy': owners_for('collection', t)} for t in code_collections]}
    sev_order = {'critical': 0, 'warning': 1, 'info': 2}
    findings.sort(key=lambda f: sev_order[f['severity']])
    return {'meta': meta, 'stack': stack, 'stats': stats,
            'packages': {'dependencies': deps, 'devDependencies': dev},
            'features': features, 'screens': sorted(screens, key=lambda s: (s['feature'], s['name'])),
            'stateHolders': sorted(states, key=lambda s: (s['feature'], s['name'])),
            'providers': providers_out, 'repositories': repos, 'usecases': usecases, 'models': models,
            'routes': routes, 'navigation': [e for e in nav_edges if e.get('toScreen')],
            'backendCalls': calls_out, 'backend': backend, 'findings': findings}
