"""Flutter-mode scanner tests (run: python -m pytest tests/test_flutter.py)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'templates'))
import flutter_scan  # noqa: E402

FIX = os.path.join(HERE, 'fixtures')


def scan(name):
    return flutter_scan.scan_flutter(os.path.join(FIX, name))


def test_supabase_bloc():
    d = scan('flutter_supabase_bloc')
    assert d['stack']['state'] == ['BLoC / Cubit'] and 'Supabase' in d['stack']['backend']
    screens = {s['name']: s for s in d['screens']}
    assert set(screens) == {'OrdersScreen', 'OrderDetailsScreen', 'LoginPage'}
    assert screens['OrderDetailsScreen']['routes'] == ['/orders/:id']          # nested go_router path
    assert screens['OrdersScreen']['navigatesTo'] == ['OrderDetailsScreen']
    assert screens['OrdersScreen']['state'] == ['OrdersCubit']
    bloc = next(s for s in d['stateHolders'] if s['name'] == 'AuthBloc')
    assert bloc['kind'] == 'Bloc' and bloc['events'] == ['LoginRequested', 'LogoutRequested']
    calls = {(c['kind'], c['target'], tuple(c['ops'])) for c in d['backendCalls']}
    assert ('table', 'orders', ('select',)) in calls and ('table', 'orders', ('update',)) in calls
    assert ('rpc', 'restock_items', ()) in calls and ('edgeFunction', 'create-payment', ()) in calls
    tables = {t['name']: t for t in d['backend']['supabase']['tables']}
    assert tables['orders']['rls'] and len(tables['orders']['policies']) == 2
    assert not tables['order_items']['rls']
    titles = ' '.join(f['title'] for f in d['findings'])
    assert 'service_role' in titles and 'RLS is OFF' in titles and 'SECURITY DEFINER' in titles


def test_firebase_riverpod():
    d = scan('flutter_firebase_riverpod')
    assert d['stack']['state'] == ['Riverpod'] and d['stack']['backend'] == ['Firebase']
    screens = {s['name']: s for s in d['screens']}
    assert screens['DoctorScreen']['routes'] == ['/doctor/:id']               # auto_route
    assert screens['HomeScreen']['navigatesTo'] == ['DoctorScreen']
    gen = next(s for s in d['stateHolders'] if s['name'] == 'BookingNotifier')
    assert gen['kind'] == 'Riverpod generator' and 'BookingScreen' in gen['usedByScreens']
    assert 'AppRouter' not in {s['name'] for s in d['stateHolders']}
    colls = {c['target']: c['ops'] for c in d['backendCalls'] if c['kind'] == 'collection'}
    assert colls['users/{id}/appointments'] == ['add']
    fns = {f['name'] for f in d['backend']['firebase']['cloudFunctions']}
    assert fns == {'bookSlot', 'notifyDoctor', 'legacyCleanup'}
    titles = ' '.join(f['title'] for f in d['findings'])
    assert 'test mode' in titles and 'No Firestore rule matches `payments`' in titles


def test_getx_rest():
    d = scan('flutter_getx_rest')
    assert d['stack']['state'] == ['GetX']
    assert {c['target'] for c in d['backendCalls']} == {'/cart', '/cart/checkout'}
    cart = next(s for s in d['screens'] if s['name'] == 'CartView')
    assert cart['navigatesTo'] == ['CheckoutView'] and cart['state'] == ['CartController']


def test_dart_lexer_interpolation():
    src = "final a = 'x ${m['k']} }'; class A { void f() { print(\"}\"); } }\nclass B {}"
    nc, st = flutter_scan.strip_dart(src)
    assert [c['name'] for c in flutter_scan.parse_classes(src, nc, st)] == ['A', 'B']



def test_ast_navigation_detects_nested_page_route_builder_target():
    calls = [{
        "method": "push",
        "target": "Navigator.of(context)",
        "offset": 120,
        "arguments": ["PageRouteBuilder(pageBuilder: (_, __, ___) => FadeTransition(child: RoomDetailScreen()))"],
        "destinationConstructors": [
            {"name": "PageRouteBuilder", "offset": 130},
            {"name": "FadeTransition", "offset": 170},
            {"name": "RoomDetailScreen", "offset": 190},
        ],
    }]

    assert flutter_scan.scan_navigation_ast(calls) == [
        ("class", "RoomDetailScreen", 120)
    ]


def test_ast_navigation_detects_widget_push_and_named_route():
    calls = [
        {
            "method": "push",
            "target": "context",
            "offset": 12,
            "arguments": ["const DownloadsPage()"],
            "destinationConstructors": [{"name": "DownloadsPage", "offset": 20}],
        },
        {
            "method": "pushNamed",
            "target": "Navigator.of(context)",
            "offset": 80,
            "arguments": ["'/downloads'"],
            "destinationConstructors": [],
        },
    ]

    assert flutter_scan.scan_navigation_ast(calls) == [
        ("class", "DownloadsPage", 12),
        ("path", "/downloads", 80),
    ]
