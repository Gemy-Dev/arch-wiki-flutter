"""Regression tests for Flutter scanner semantics."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'templates'))
import flutter_scan  # noqa: E402
import flutter_html  # noqa: E402


def test_firestore_query_modifiers_are_not_reported_as_operations():
    src = (
        "FirebaseFirestore.instance.collection('users').doc(uid)"
        ".collection('appointments').where('status', isEqualTo: 'open')"
        ".orderBy('createdAt').limit(10).get();"
    )
    nc, st = flutter_scan.strip_dart(src)
    calls = flutter_scan.scan_calls(nc, st, {'firebase': True, 'supabase': False})

    assert len(calls) == 1
    assert calls[0]['kind'] == 'collection'
    assert calls[0]['target'] == 'users/{id}/appointments'
    assert calls[0]['ops'] == ['get']


def test_firestore_snapshot_listener_is_a_read_operation():
    src = "FirebaseFirestore.instance.collection('messages').snapshots();"
    nc, st = flutter_scan.strip_dart(src)
    calls = flutter_scan.scan_calls(nc, st, {'firebase': True, 'supabase': False})

    assert calls[0]['ops'] == ['snapshots']



def test_flutter_root_requires_flutter_sdk_dependency(tmp_path):
    pubspec = tmp_path / "pubspec.yaml"
    pubspec.write_text(
        "name: plain_dart\n"
        "description: A Flutter-inspired utility\n"
        "dependencies:\n"
        "  http: ^1.0.0\n",
        encoding="utf-8",
    )

    assert flutter_scan.find_flutter_root(str(tmp_path)) is None


def test_flutter_root_accepts_flutter_sdk_dependency(tmp_path):
    pubspec = tmp_path / "pubspec.yaml"
    pubspec.write_text(
        "name: sample_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n",
        encoding="utf-8",
    )

    assert flutter_scan.find_flutter_root(str(tmp_path)) == str(tmp_path)


def test_local_package_path_must_stay_inside_project_root(tmp_path):
    project = tmp_path / "my_app"
    sibling = tmp_path / "my_app_backup"
    nested = project / "packages" / "shared"

    project.mkdir()
    sibling.mkdir()
    nested.mkdir(parents=True)

    assert flutter_scan._is_within(str(nested), str(project))
    assert not flutter_scan._is_within(str(sibling), str(project))


def test_flutter_root_accepts_inline_flutter_sdk_dependency(tmp_path):
    pubspec = tmp_path / "pubspec.yaml"
    pubspec.write_text(
        "name: inline_app\n"
        "dependencies:\n"
        "  flutter: { sdk: flutter }\n",
        encoding="utf-8",
    )

    assert flutter_scan.find_flutter_root(str(tmp_path)) == str(tmp_path)


def test_firestore_root_document_reference_is_mapped_to_its_collection():
    src = "FirebaseFirestore.instance.doc('users/user-123').get();"
    nc, st = flutter_scan.strip_dart(src)
    calls = flutter_scan.scan_calls(nc, st, {'firebase': True, 'supabase': False})

    assert len(calls) == 1
    assert calls[0]['kind'] == 'collection'
    assert calls[0]['target'] == 'users'
    assert calls[0]['document'] == 'users/{id}'
    assert calls[0]['ops'] == ['get']


def test_firestore_collection_document_chain_is_not_duplicated():
    src = "FirebaseFirestore.instance.collection('users').doc('user-123').get();"
    nc, st = flutter_scan.strip_dart(src)
    calls = flutter_scan.scan_calls(nc, st, {'firebase': True, 'supabase': False})

    assert len(calls) == 1
    assert calls[0]['target'] == 'users'


def test_signals_redux_and_states_rebuilder_declarations_are_detected(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: state_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n"
        "  signals: ^6.0.0\n"
        "  flutter_redux: ^0.10.0\n"
        "  states_rebuilder: ^6.4.0\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "state.dart").write_text(
        "final count = signal(0);\n"
        "final doubled = computed(() => count.value * 2);\n"
        "final appStore = Store<AppState>(reducer, initialState: AppState());\n"
        "final counter = RM.inject<int>(() => 0);\n"
        "class AppState {}\n",
        encoding="utf-8",
    )

    data = flutter_scan.scan_flutter(str(tmp_path))
    detected = {(p['name'], p['type']) for p in data['providers']}

    assert ('count', 'Signals') in detected
    assert ('doubled', 'Signals') in detected
    assert ('appStore', 'Redux Store') in detected
    assert ('counter', 'States Rebuilder') in detected


def test_common_flutter_state_management_classes_are_classified(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: state_management_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n"
        "  flutter_bloc: ^8.0.0\n"
        "  flutter_riverpod: ^2.0.0\n"
        "  provider: ^6.0.0\n"
        "  get: ^4.0.0\n"
        "  mobx: ^2.0.0\n"
        "  stacked: ^3.0.0\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "state.dart").write_text(
        "class HomeScreen extends StatelessWidget {}\n"
        "class CounterCubit extends Cubit<int> {}\n"
        "class CounterBloc extends Bloc<CounterEvent, CounterState> {}\n"
        "class AppNotifier extends AsyncNotifier<int> {}\n"
        "class ProfileController extends GetxController {}\n"
        "class ProfileViewModel extends BaseViewModel {}\n"
        "class _CounterStore with Store {}\n"
        "@riverpod\nclass AppSession extends _$AppSession {}\n",
        encoding="utf-8",
    )

    data = flutter_scan.scan_flutter(str(tmp_path))
    state_kinds = {item['kind'] for item in data['stateHolders']}
    state_names = {item['name'] for item in data['stateHolders']}

    assert {'Cubit', 'Bloc', 'Notifier (Riverpod)', 'GetX controller',
            'Stacked ViewModel', 'MobX store', 'Riverpod generator'} <= state_kinds
    assert {'CounterCubit', 'CounterBloc', 'AppNotifier', 'ProfileController',
            'ProfileViewModel', '_CounterStore', 'AppSession'} <= state_names
    assert any(screen['name'] == 'HomeScreen' for screen in data['screens'])


def test_firebase_storage_and_realtime_database_child_paths_are_resolved():
    src = (
        "FirebaseStorage.instance.ref().child('avatars').child(userId).putFile(file);\n"
        "FirebaseDatabase.instance.ref().child('users').child(userId).set(data);"
    )
    nc, st = flutter_scan.strip_dart(src)
    calls = flutter_scan.scan_calls(nc, st, {'firebase': True, 'supabase': False})

    storage = next(call for call in calls if call['kind'] == 'storage')
    realtime = next(call for call in calls if call['kind'] == 'rtdb')

    assert storage['target'] == 'avatars/{id}'
    assert storage['ops'] == ['putFile']
    assert realtime['target'] == 'users/{id}'
    assert realtime['ops'] == ['set']


def test_firebase_custom_config_paths_are_scanned(tmp_path):
    config_dir = tmp_path / "config" / "security"
    functions_dir = tmp_path / "backend" / "cloud_functions"
    config_dir.mkdir(parents=True)
    functions_dir.mkdir(parents=True)

    (tmp_path / "firebase.json").write_text(
        '{"firestore":{"rules":"config/security/firestore.rules",'
        '"indexes":"config/security/firestore.indexes.json"},'
        '"storage":{"rules":"config/security/storage.rules"},'
        '"functions":{"source":"backend/cloud_functions"}}',
        encoding="utf-8",
    )
    (config_dir / "firestore.rules").write_text(
        "service cloud.firestore {\n"
        "  match /databases/{database}/documents {\n"
        "    match /users/{userId} { allow read: if request.auth != null; }\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    (config_dir / "storage.rules").write_text(
        "service firebase.storage { match /b/{bucket}/o { match /avatars/{file} { allow read: if true; } } }",
        encoding="utf-8",
    )
    (config_dir / "firestore.indexes.json").write_text(
        '{"indexes":[{},{}]}',
        encoding="utf-8",
    )
    (functions_dir / "index.js").write_text(
        "exports.cleanup = functions.https.onRequest((req, res) => res.send('ok'));",
        encoding="utf-8",
    )

    data = flutter_scan.scan_firebase_project(str(tmp_path))

    assert 'config/security/firestore.rules' in data['rulesFiles']
    assert 'config/security/storage.rules' in data['rulesFiles']
    assert data['indexes'] == 2
    assert any(fn['name'] == 'cleanup' and fn['file'] == 'backend/cloud_functions/index.js'
               for fn in data['cloudFunctions'])


def test_stripe_test_and_restricted_keys_are_reported(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: security_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "stripe_test.dart").write_text(
        "const stripeSecret = 'sk_test_1234567890123456';",
        encoding="utf-8",
    )
    (lib / "restricted_key.dart").write_text(
        "const restrictedKey = 'rk_live_1234567890123456';",
        encoding="utf-8",
    )

    data = flutter_scan.scan_flutter(str(tmp_path))
    stripe_findings = [f for f in data['findings'] if f['title'] == 'Stripe secret key inside the app']

    assert len(stripe_findings) == 2


def test_plain_bloc_state_and_event_classes_are_included_as_models(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: bloc_state_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "states.dart").write_text(
        "class CounterState {}\n"
        "class IncrementEvent {}\n",
        encoding="utf-8",
    )

    data = flutter_scan.scan_flutter(str(tmp_path))
    state_models = {model['name'] for model in data['models'] if model.get('stateClass')}

    assert state_models == {'CounterState', 'IncrementEvent'}


def test_navigation_edges_are_attributed_to_the_screen_class(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: navigation_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "main.dart").write_text(
        "final routes = {\n"
        "  '/details': (context) => const DetailsScreen(),\n"
        "  '/settings': (context) => const SettingsScreen(),\n"
        "};\n"
        "class HomeScreen extends StatelessWidget {\n"
        "  void open(BuildContext context) { Navigator.of(context).pushNamed('/details'); }\n"
        "}\n"
        "class DetailsScreen extends StatelessWidget {}\n"
        "class ProfileScreen extends StatelessWidget {\n"
        "  void open() { Get.toNamed('/settings'); }\n"
        "}\n"
        "class SettingsScreen extends StatelessWidget {}\n",
        encoding="utf-8",
    )

    data = flutter_scan.scan_flutter(str(tmp_path))
    screens = {screen['name']: screen for screen in data['screens']}

    assert screens['HomeScreen']['navigatesTo'] == ['DetailsScreen']
    assert screens['ProfileScreen']['navigatesTo'] == ['SettingsScreen']
    assert screens['DetailsScreen']['navigatesTo'] == []


def test_feature_grouping_handles_hybrid_layer_first_directories():
    assert flutter_scan.feature_of('lib/data/auth/repository.dart', True) == 'auth'
    assert flutter_scan.feature_of('lib/data/shared/widgets/date_picker.dart', True) == 'core'
    assert flutter_scan.feature_of('lib/features/profile/data/profile_repository.dart', True) == 'profile'


def test_typed_go_router_routes_and_location_navigation_are_detected(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: typed_routes_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n"
        "  go_router: ^14.0.0\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "routes.dart").write_text(
        "@TypedGoRoute<HomeRoute>(path: '/home')\n"
        "class HomeRoute extends GoRouteData {\n"
        "  @override Widget build(BuildContext context, GoRouterState state) => const HomeScreen();\n"
        "}\n"
        "@TypedGoRoute<ProfileRoute>(path: '/profile', routes: [\n"
        "  TypedGoRoute<SettingsRoute>(path: 'settings'),\n"
        "])\n"
        "class ProfileRoute extends GoRouteData {\n"
        "  @override Widget build(BuildContext context, GoRouterState state) => const ProfileScreen();\n"
        "}\n"
        "class SettingsRoute extends GoRouteData {\n"
        "  @override Widget build(BuildContext context, GoRouterState state) { return const SettingsScreen(); }\n"
        "}\n"
        "class DashboardScreen extends StatelessWidget {\n"
        "  void open() { context.go(const HomeRoute().location); }\n"
        "}\n"
        "class HomeScreen extends StatelessWidget {}\n"
        "class ProfileScreen extends StatelessWidget {}\n"
        "class SettingsScreen extends StatelessWidget {}\n",
        encoding="utf-8",
    )

    data = flutter_scan.scan_flutter(str(tmp_path))
    routes = {route['name']: route for route in data['routes']}
    screens = {screen['name']: screen for screen in data['screens']}

    assert routes['HomeRoute']['fullPath'] == '/home'
    assert routes['HomeRoute']['target'] == 'HomeScreen'
    assert routes['SettingsRoute']['fullPath'] == '/profile/settings'
    assert screens['DashboardScreen']['navigatesTo'] == ['HomeScreen']


def test_route_constants_are_resolved_across_dart_files(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: route_constants_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n"
        "  go_router: ^14.0.0\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "app_routes.dart").write_text(
        "class AppRoutes {\n"
        "  static const home = '/home';\n"
        "}\n",
        encoding="utf-8",
    )
    (lib / "router.dart").write_text(
        "final router = GoRouter(routes: [\n"
        "  GoRoute(path: AppRoutes.home, builder: (context, state) => const HomeScreen()),\n"
        "]);",
        encoding="utf-8",
    )
    (lib / "dashboard_screen.dart").write_text(
        "class DashboardScreen extends StatelessWidget {\n"
        "  void open() { context.go(AppRoutes.home); }\n"
        "}\n"
        "class HomeScreen extends StatelessWidget {}",
        encoding="utf-8",
    )

    nav_nc, nav_st = flutter_scan.strip_dart('context.go(AppRoutes.home);')
    assert any(kind == 'constant' and value == 'AppRoutes.home'
               for kind, value, _ in flutter_scan.scan_navigation(nav_nc))

    data = flutter_scan.scan_flutter(str(tmp_path))
    route = next(r for r in data['routes'] if r['target'] == 'HomeScreen')
    dashboard = next(s for s in data['screens'] if s['name'] == 'DashboardScreen')

    assert route['fullPath'] == '/home'
    assert dashboard['navigatesTo'] == ['HomeScreen']


def test_embedded_private_keys_and_access_tokens_are_reported(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: secrets_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "private_key.dart").write_text(
        "const privateKey = '-----BEGIN PRIVATE KEY-----\\nMIIEvQIBADANBgkqhkiG9w0BAQEFA';",
        encoding="utf-8",
    )
    (lib / "access_token.dart").write_text(
        "const accessToken = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signature123456';",
        encoding="utf-8",
    )

    data = flutter_scan.scan_flutter(str(tmp_path))
    titles = {finding['title'] for finding in data['findings']}

    assert 'Private key embedded in the Flutter app' in titles
    assert 'Hard-coded secret-looking string' in titles


def test_dart_enums_are_included_as_models(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: enum_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "status.dart").write_text(
        "enum AuthStatus { unknown, authenticated, unauthenticated }\n"
        "enum PaymentStatus {\n"
        "  pending,\n"
        "  paid,\n"
        "  failed,\n"
        "}\n",
        encoding="utf-8",
    )

    data = flutter_scan.scan_flutter(str(tmp_path))
    enums = {model['name']: model['values'] for model in data['models'] if model.get('enum')}

    assert enums['AuthStatus'] == ['unknown', 'authenticated', 'unauthenticated']
    assert enums['PaymentStatus'] == ['pending', 'paid', 'failed']


def test_flutter_html_generator_writes_all_architecture_artifacts(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: html_smoke_app\n"
        "dependencies:\n"
        "  flutter:\n"
        "    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "main.dart").write_text(
        "enum AppStatus { idle, loading, ready }\n"
        "class HomeScreen extends StatelessWidget {}\n",
        encoding="utf-8",
    )
    out = tmp_path / "architecture-output"

    data = flutter_html.generate(str(tmp_path), str(out))

    assert (out / "architecture.json").is_file()
    assert (out / "ARCHITECTURE.md").is_file()
    assert (out / "architecture.html").is_file()
    assert any(model['name'] == 'AppStatus' and model.get('enum') for model in data['models'])
    assert 'Models and enums' in (out / "ARCHITECTURE.md").read_text(encoding="utf-8")
    html = (out / "architecture.html").read_text(encoding="utf-8")
    enum_model = next(model for model in data['models'] if model['name'] == 'AppStatus')
    assert enum_model['values'] == ['idle', 'loading', 'ready']
    assert 'AppStatus' in html and 'm.values||[]' in html
    assert '<span class="chip">enum</span>' in html


def test_layer_first_data_files_are_grouped_by_feature_not_layer_folder():
    assert flutter_scan.feature_of(
        "lib/data/datasources/remote/todo_remote_datasource.dart", False
    ) == "todo"
    assert flutter_scan.feature_of(
        "lib/data/datasources/local/todo_local_datasource.dart", False
    ) == "todo"
    assert flutter_scan.feature_of(
        "lib/domain/usescases/todo_usecase.dart", False
    ) == "todo"
    assert flutter_scan.feature_of(
        "lib/data/models/todo_model.dart", False
    ) == "todo"
    assert flutter_scan.feature_of(
        "lib/data/datasources/local/local_database/base_local_database.dart", False
    ) == "core"
    assert flutter_scan.feature_of(
        "lib/common/http/http_client.dart", False
    ) == "core"


def test_layer_first_presentation_journey_uses_nested_feature_name():
    assert flutter_scan.feature_of(
        "lib/presentation/journey/todo/bloc/todo_bloc.dart", False
    ) == "todo"
    assert flutter_scan.feature_of(
        "lib/presentation/journey/dashboard/dashboard_screen.dart", False
    ) == "dashboard"


def test_domain_entity_folder_classes_are_reported_as_models(tmp_path):
    (tmp_path / "pubspec.yaml").write_text("name: entity_app\ndependencies:\n  flutter:\n    sdk: flutter\n", encoding="utf-8")
    entities = tmp_path / "lib" / "core" / "shared" / "domain" / "entities"; entities.mkdir(parents=True)
    (entities / "smart_room.dart").write_text("class SmartDevice {}\nclass SmartRoom {}\nclass MusicInfo {}\nclass Song {}\n", encoding="utf-8")
    data = flutter_scan.scan_flutter(str(tmp_path))
    assert {'SmartDevice', 'SmartRoom', 'MusicInfo', 'Song'} <= {m['name'] for m in data['models']}


def test_value_notifier_fields_are_reported_as_providers(tmp_path):
    (tmp_path / "pubspec.yaml").write_text("name: notifier_app\ndependencies:\n  flutter:\n    sdk: flutter\n", encoding="utf-8")
    lib = tmp_path / "lib"; lib.mkdir()
    (lib / "home_screen.dart").write_text("class HomeScreen extends StatefulWidget {}\nclass _HomeScreenState extends State<HomeScreen> { final ValueNotifier<double> pageNotifier = ValueNotifier(0); final ValueNotifier<int> roomSelectorNotifier = ValueNotifier(-1); }", encoding="utf-8")
    data = flutter_scan.scan_flutter(str(tmp_path))
    found = {(p['name'], p['type']) for p in data['providers']}
    assert ('pageNotifier', 'ValueNotifier') in found and ('roomSelectorNotifier', 'ValueNotifier') in found


def test_page_view_named_widget_is_not_automatically_a_screen():
    cls = {'name': 'SmartRoomsPageView', 'extends': 'StatelessWidget', 'with': '', 'implements': '', 'abstract': False, 'annotations': []}
    assert flutter_scan.classify(cls)[0] == 'widget'


def test_repository_extends_relationship_is_preserved(tmp_path):
    (tmp_path / "pubspec.yaml").write_text("name: relation_app\ndependencies:\n  flutter:\n    sdk: flutter\n", encoding="utf-8")
    lib = tmp_path / "lib"; lib.mkdir()
    (lib / "todo_repository.dart").write_text("abstract class TodoRepository {}\nclass TodoRepositoryImpl extends TodoRepository {}\n", encoding="utf-8")
    data = flutter_scan.scan_flutter(str(tmp_path))
    impl = next(r for r in data['repositories'] if r['name'] == 'TodoRepositoryImpl')
    assert impl['extends'] == 'TodoRepository' and 'TodoRepository' in impl['uses']


def test_dynamic_http_client_methods_are_detected_as_rest_calls():
    nc, st = flutter_scan.strip_dart("httpClient.get(endpoint); httpClient.post(TodoEndpoints.create, body);")
    calls = flutter_scan.scan_calls(nc, st, {'firebase': False, 'supabase': False})
    assert [(c['ops'][0], c['target']) for c in calls if c['kind'] == 'rest'] == [('GET', 'endpoint'), ('POST', 'TodoEndpoints.create')]


def test_page_route_builder_wrapped_destination_is_detected():
    nav = flutter_scan.scan_navigation("Navigator.push(context, PageRouteBuilder<void>(pageBuilder: (_, a, __) => FadeTransition(child: RoomDetailScreen())));")
    assert any(kind == 'class' and value == 'RoomDetailScreen' for kind, value, _ in nav)


def test_named_route_constant_map_entry_is_extracted():
    nc, st = flutter_scan.strip_dart(
        "final routes = { RouteList.todoList: (context) => TodoListScreen(), };"
    )
    routes = flutter_scan.scan_routes(nc, st)
    assert any(
        route['path'] == 'RouteList.todoList' and route['target'] == 'TodoListScreen'
        for route in routes
    )



def test_cross_file_relationships_resolve_only_through_imported_symbols(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: import_resolution_app\ndependencies:\n  flutter:\n    sdk: flutter\n",
        encoding="utf-8",
    )
    todo = tmp_path / "lib" / "features" / "todo"
    presentation = todo / "presentation"
    data = todo / "data"
    other_data = tmp_path / "lib" / "features" / "users" / "data"
    presentation.mkdir(parents=True)
    data.mkdir(parents=True)
    other_data.mkdir(parents=True)

    (data / "todo_repository.dart").write_text(
        "abstract class TodoRepository {}\n", encoding="utf-8"
    )
    # A duplicate symbol in another feature must not be selected merely
    # because it appears first in the project-wide file walk.
    (other_data / "todo_repository.dart").write_text(
        "abstract class TodoRepository {}\n", encoding="utf-8"
    )
    (presentation / "todo_screen.dart").write_text(
        "import '../data/todo_repository.dart';\n"
        "class TodoScreen extends StatelessWidget {\n"
        "  final TodoRepository repository;\n"
        "}\n",
        encoding="utf-8",
    )

    result = flutter_scan.scan_flutter(str(tmp_path))
    screen = next(item for item in result["screens"] if item["name"] == "TodoScreen")
    assert "TodoRepository" in screen["uses"]


def test_cross_file_relationships_do_not_guess_when_imports_are_ambiguous(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: ambiguous_import_app\ndependencies:\n  flutter:\n    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "first.dart").write_text("class SharedRepository {}\n", encoding="utf-8")
    (lib / "second.dart").write_text("class SharedRepository {}\n", encoding="utf-8")
    (lib / "home_screen.dart").write_text(
        "import 'first.dart';\nimport 'second.dart';\n"
        "class HomeScreen extends StatelessWidget {\n"
        "  final SharedRepository repository;\n"
        "}\n",
        encoding="utf-8",
    )

    result = flutter_scan.scan_flutter(str(tmp_path))
    screen = next(item for item in result["screens"] if item["name"] == "HomeScreen")
    assert "SharedRepository" not in screen["uses"]



def test_screen_constructor_dependencies_link_imported_state_and_repository(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: constructor_injection_app\ndependencies:\n  flutter:\n    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    presentation = lib / "features" / "todo" / "presentation"
    domain = lib / "features" / "todo" / "domain"
    data = lib / "features" / "todo" / "data"
    presentation.mkdir(parents=True)
    domain.mkdir(parents=True)
    data.mkdir(parents=True)

    (domain / "todo_cubit.dart").write_text(
        "class TodoCubit extends Cubit<TodoState> {}\n", encoding="utf-8"
    )
    (data / "todo_repository.dart").write_text(
        "abstract class TodoRepository {}\n", encoding="utf-8"
    )
    (presentation / "todo_screen.dart").write_text(
        "import '../domain/todo_cubit.dart';\n"
        "import '../data/todo_repository.dart';\n"
        "class TodoScreen extends StatelessWidget {\n"
        "  final TodoCubit cubit;\n"
        "  final TodoRepository repository;\n"
        "  const TodoScreen({super.key, required this.cubit, required this.repository});\n"
        "}\n",
        encoding="utf-8",
    )

    result = flutter_scan.scan_flutter(str(tmp_path))
    screen = next(item for item in result["screens"] if item["name"] == "TodoScreen")
    assert screen["constructorDependencies"] == ["TodoCubit", "TodoRepository"]
    assert {"TodoCubit", "TodoRepository"} <= set(screen["uses"])


def test_screen_constructor_does_not_link_unimported_duplicate_dependencies(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: constructor_scope_app\ndependencies:\n  flutter:\n    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"
    feature = lib / "features" / "todo"
    screen_dir = feature / "presentation"
    screen_dir.mkdir(parents=True)
    (feature / "data").mkdir()
    (lib / "features" / "users" / "data").mkdir(parents=True)
    (feature / "data" / "todo_repository.dart").write_text(
        "abstract class TodoRepository {}\n", encoding="utf-8"
    )
    (lib / "features" / "users" / "data" / "todo_repository.dart").write_text(
        "abstract class TodoRepository {}\n", encoding="utf-8"
    )
    (screen_dir / "todo_screen.dart").write_text(
        "class TodoScreen extends StatelessWidget {\n"
        "  final TodoRepository repository;\n"
        "  const TodoScreen({required this.repository});\n"
        "}\n",
        encoding="utf-8",
    )

    result = flutter_scan.scan_flutter(str(tmp_path))
    screen = next(item for item in result["screens"] if item["name"] == "TodoScreen")
    assert screen["constructorDependencies"] == []
    assert "TodoRepository" not in screen["uses"]


def test_bloc_provider_binding_links_wrapped_screen_to_created_cubit(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: provider_binding_app\ndependencies:\n  flutter:\n    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"; lib.mkdir()
    (lib / "todo_screen.dart").write_text(
        "class TodoCubit extends Cubit<int> {}\n"
        "class TodoScreen extends StatelessWidget {}\n"
        "Widget buildTodo() => BlocProvider<TodoCubit>(\n"
        "  create: (_) => TodoCubit(),\n"
        "  child: TodoScreen(),\n"
        ");\n",
        encoding="utf-8",
    )
    result = flutter_scan.scan_flutter(str(tmp_path))
    screen = next(item for item in result["screens"] if item["name"] == "TodoScreen")
    assert "TodoCubit" in screen["diDependencies"]
    assert "TodoCubit" in screen["uses"]
    assert any(binding["registration"] == "BlocProvider"
               and binding["implementation"] == "TodoCubit"
               for binding in result["dependencyBindings"])


def test_get_it_registration_is_exposed_as_dependency_binding(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: getit_binding_app\ndependencies:\n  flutter:\n    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"; lib.mkdir()
    (lib / "service_locator.dart").write_text(
        "class TodoRepositoryImpl {}\n"
        "final getIt = GetIt.instance;\n"
        "void setup() { getIt.registerLazySingleton<TodoRepository>(\n"
        "  () => TodoRepositoryImpl(),\n"
        "); }\n",
        encoding="utf-8",
    )
    result = flutter_scan.scan_flutter(str(tmp_path))
    bindings = result["dependencyBindings"]
    assert any(binding["framework"] == "get_it"
               and binding["registration"] == "registerLazySingleton"
               and binding["type"] == "TodoRepository"
               and binding["implementation"] == "TodoRepositoryImpl"
               for binding in bindings)


def test_injectable_registration_and_getit_lookup_link_screen(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: injectable_lookup_app\ndependencies:\n  flutter:\n    sdk: flutter\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"; lib.mkdir()
    (lib / "todo_repository.dart").write_text(
        "abstract class TodoRepository {}\n"
        "@LazySingleton()\n"
        "class TodoRepositoryImpl implements TodoRepository {}\n",
        encoding="utf-8",
    )
    (lib / "todo_screen.dart").write_text(
        "import 'todo_repository.dart';\n"
        "class TodoScreen extends StatelessWidget {\n"
        "  final getIt = GetIt.instance;\n"
        "  void load() { final repo = getIt<TodoRepository>(); }\n"
        "}\n",
        encoding="utf-8",
    )
    result = flutter_scan.scan_flutter(str(tmp_path))
    screen = next(item for item in result["screens"] if item["name"] == "TodoScreen")
    assert "TodoRepositoryImpl" in screen["diDependencies"]
    assert "TodoRepositoryImpl" in screen["uses"]
    assert any(binding["framework"] == "injectable"
               and binding["type"] == "TodoRepository"
               and binding["implementation"] == "TodoRepositoryImpl"
               for binding in result["dependencyBindings"])


def test_riverpod_provider_consumption_links_screen_to_created_symbol(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: riverpod_consumption_app\ndependencies:\n  flutter:\n    sdk: flutter\n  flutter_riverpod: ^2.0.0\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"; lib.mkdir()
    (lib / "todo_provider.dart").write_text(
        "class TodoCubit extends Cubit<int> {}\n"
        "final todoCubitProvider = Provider<TodoCubit>((ref) => TodoCubit());\n",
        encoding="utf-8",
    )
    (lib / "todo_screen.dart").write_text(
        "import 'todo_provider.dart';\n"
        "class TodoScreen extends StatelessWidget {\n"
        "  void build(WidgetRef ref) { ref.watch(todoCubitProvider); }\n"
        "}\n",
        encoding="utf-8",
    )
    result = flutter_scan.scan_flutter(str(tmp_path))
    screen = next(item for item in result["screens"] if item["name"] == "TodoScreen")
    assert "TodoCubit" in screen["diDependencies"]


def test_getx_find_links_to_get_put_registration(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: getx_consumption_app\ndependencies:\n  flutter:\n    sdk: flutter\n  get: ^4.0.0\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"; lib.mkdir()
    (lib / "todo_controller.dart").write_text(
        "class TodoController extends GetxController {}\n"
        "void setup() { Get.put<TodoController>(TodoController()); }\n",
        encoding="utf-8",
    )
    (lib / "todo_screen.dart").write_text(
        "import 'todo_controller.dart';\n"
        "class TodoScreen extends StatelessWidget {\n"
        "  void load() { final c = Get.find<TodoController>(); }\n"
        "}\n",
        encoding="utf-8",
    )
    result = flutter_scan.scan_flutter(str(tmp_path))
    screen = next(item for item in result["screens"] if item["name"] == "TodoScreen")
    assert "TodoController" in screen["diDependencies"]
    assert any(binding["framework"] == "getx"
               and binding["type"] == "TodoController"
               and binding["implementation"] == "TodoController"
               for binding in result["dependencyBindings"])


def test_markdown_report_includes_di_bindings_and_screen_links():
    data = {
        "meta": {"displayName": "DI sample", "generatedAt": "today", "architectureStyle": "feature"},
        "stack": {},
        "stats": {"dartFiles": 1, "screens": 1, "stateHolders": 0, "repositories": 1},
        "features": [],
        "screens": [{"name": "TodoScreen", "diDependencies": ["TodoCubit"]}],
        "dependencyBindings": [{
            "framework": "flutter_bloc", "registration": "BlocProvider",
            "type": "TodoCubit", "implementation": "TodoCubit",
            "file": "lib/todo_screen.dart", "line": 10,
        }],
        "routes": [], "backend": {}, "findings": [], "models": [],
    }
    markdown = flutter_html.build_markdown(data)
    assert "## Dependency injection" in markdown
    assert "BlocProvider" in markdown and "TodoCubit" in markdown
    assert "TodoScreen** DI dependencies" in markdown
    assert "Dependency injection bindings" in flutter_html.PAGE
    assert "D.dependencyBindings.map" in flutter_html.PAGE


def test_multi_bloc_provider_links_all_registered_dependencies_to_child_screen(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: multi_provider_app\ndependencies:\n  flutter:\n    sdk: flutter\n  flutter_bloc: ^8.0.0\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"; lib.mkdir()
    (lib / "dashboard_screen.dart").write_text(
        "class TodoCubit extends Cubit<int> {}\n"
        "class ProfileCubit extends Cubit<int> {}\n"
        "class DashboardScreen extends StatelessWidget {}\n"
        "Widget buildDashboard() => MultiBlocProvider(\n"
        "  providers: [\n"
        "    BlocProvider(create: (_) => TodoCubit()),\n"
        "    BlocProvider(create: (_) => ProfileCubit()),\n"
        "  ],\n"
        "  child: DashboardScreen(),\n"
        ");\n",
        encoding="utf-8",
    )
    result = flutter_scan.scan_flutter(str(tmp_path))
    screen = next(item for item in result["screens"] if item["name"] == "DashboardScreen")
    assert {"TodoCubit", "ProfileCubit"} <= set(screen["diDependencies"])
    scoped = [binding for binding in result["dependencyBindings"]
              if binding.get("scope") == "MultiBlocProvider"]
    assert {binding["implementation"] for binding in scoped} >= {"TodoCubit", "ProfileCubit"}


def test_provider_of_and_context_read_link_only_consuming_screen(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: provider_consumption_app\ndependencies:\n  flutter:\n    sdk: flutter\n  provider: ^6.0.0\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"; lib.mkdir()
    (lib / "repository_provider.dart").write_text(
        "abstract class TodoRepository {}\n"
        "class TodoRepositoryImpl implements TodoRepository {}\n"
        "final todoRepositoryProvider = Provider<TodoRepository>(\n"
        "  create: (_) => TodoRepositoryImpl(),\n"
        ");\n",
        encoding="utf-8",
    )
    (lib / "todo_screen.dart").write_text(
        "import 'repository_provider.dart';\n"
        "class TodoScreen extends StatelessWidget {\n"
        "  void load(BuildContext context) { Provider.of<TodoRepository>(context); }\n"
        "  void refresh(BuildContext context) { context.read<TodoRepository>(); }\n"
        "}\n"
        "class OtherScreen extends StatelessWidget {}\n",
        encoding="utf-8",
    )
    result = flutter_scan.scan_flutter(str(tmp_path))
    todo = next(item for item in result["screens"] if item["name"] == "TodoScreen")
    other = next(item for item in result["screens"] if item["name"] == "OtherScreen")
    assert "TodoRepositoryImpl" in todo["diDependencies"]
    assert other["diDependencies"] == []


def test_generated_riverpod_function_provider_links_consuming_screen(tmp_path):
    (tmp_path / "pubspec.yaml").write_text(
        "name: generated_riverpod_app\ndependencies:\n  flutter:\n    sdk: flutter\n  flutter_riverpod: ^2.0.0\n",
        encoding="utf-8",
    )
    lib = tmp_path / "lib"; lib.mkdir()
    (lib / "todo_provider.dart").write_text(
        "class TodoCubit extends Cubit<int> {}\n"
        "@riverpod\n"
        "TodoCubit todoCubit(Ref ref) => TodoCubit();\n",
        encoding="utf-8",
    )
    (lib / "todo_screen.dart").write_text(
        "import 'todo_provider.dart';\n"
        "class TodoScreen extends StatelessWidget {\n"
        "  void build(WidgetRef ref) { ref.watch(todoCubitProvider); }\n"
        "}\n",
        encoding="utf-8",
    )
    result = flutter_scan.scan_flutter(str(tmp_path))
    screen = next(item for item in result["screens"] if item["name"] == "TodoScreen")
    assert "TodoCubit" in screen["diDependencies"]


def test_page_route_builder_page_builder_detects_nested_screen_navigation():
    src = (
        "Navigator.push(context, PageRouteBuilder<void>("
        "pageBuilder: (_, animation, __) => FadeTransition("
        "opacity: animation, child: RoomDetailScreen(room: room))));"
    )
    nc, _ = flutter_scan.strip_dart(src)

    events = flutter_scan.scan_navigation(nc)
    assert ('class', 'RoomDetailScreen', nc.index('PageRouteBuilder')) in events



def test_generic_args_stops_at_the_matching_type_argument_delimiter():
    assert flutter_scan._generic_args(
        "Provider<MyRepository>(create: (_) => MyRepository(), child: SampleScreen())"
    ) == ["MyRepository"]
    assert flutter_scan._generic_args(
        "BlocProvider<Map<String, List<SampleCubit>>>(create: (_) => SampleCubit())"
    ) == ["Map<String, List<SampleCubit>>"]
    assert flutter_scan._generic_args(
        "Registry<String, Map<int, List<double>>>(factory: () => RegistryImpl())"
    ) == ["String", "Map<int, List<double>>"]


def test_generic_args_preserves_commas_inside_function_and_record_types():
    assert flutter_scan._generic_args(
        "Provider<void Function(String, int)>(create: makeProvider)"
    ) == ["void Function(String, int)"]
    assert flutter_scan._generic_args(
        "Provider<(String, int)>(create: makeProvider)"
    ) == ["(String, int)"]



def test_ast_rest_calls_detect_only_imported_dio_and_http_clients():
    ast = {
        "networkImports": [
            {"uri": "package:dio/dio.dart", "prefix": ""},
            {"uri": "package:http/http.dart", "prefix": "net"},
        ],
        "networkClients": [
            {"name": "_dio", "type": "Dio", "initializer": ""},
            {"name": "client", "type": "net.Client", "initializer": ""},
        ],
        "invocations": [
            {"method": "get", "target": "_dio", "arguments": ["'/users'"], "offset": 10},
            {"method": "post", "target": "client", "arguments": ["Uri.parse('/orders')"], "offset": 30},
            {"method": "delete", "target": "net", "arguments": ["'/sessions'"], "offset": 50},
            {"method": "get", "target": "unrelated", "arguments": ["'/not-api'"], "offset": 70},
            {"method": "where", "target": "_db.collection('users')", "arguments": ["'active'"], "offset": 90},
        ],
    }
    calls = flutter_scan._scan_ast_rest_calls(ast, [])
    assert [(call["target"], call["ops"]) for call in calls] == [
        ("/users", ["GET"]),
        ("/orders", ["POST"]),
        ("/sessions", ["DELETE"]),
    ]


def test_ast_rest_calls_support_dio_created_without_explicit_variable_type():
    ast = {
        "networkImports": [{"uri": "package:dio/dio.dart", "prefix": ""}],
        "networkClients": [
            {"name": "api", "type": "", "initializer": "Dio(BaseOptions())"},
        ],
        "invocations": [
            {"method": "put", "target": "api", "arguments": ["endpoint"], "offset": 5},
        ],
    }
    calls = flutter_scan._scan_ast_rest_calls(ast, [])
    assert calls == [{
        "kind": "rest", "target": "endpoint", "ops": ["PUT"], "pos": 5,
    }]



def test_ast_rest_calls_extract_uri_https_endpoint_and_this_receiver():
    ast = {
        "networkImports": [{"uri": "package:dio/dio.dart", "prefix": ""}],
        "networkClients": [{"name": "_dio", "type": "Dio", "initializer": ""}],
        "invocations": [{
            "method": "get",
            "target": "this._dio",
            "arguments": ["Uri.https('api.example.com', '/v1/doctors')"],
            "offset": 42,
        }],
    }
    calls = flutter_scan._scan_ast_rest_calls(ast, [])
    assert calls[0]["target"] == "https://api.example.com/v1/doctors"
    assert calls[0]["ops"] == ["GET"]



def test_ast_firebase_firestore_calls_extract_collection_and_query_operations():
    ast = {
        "imports": ["package:cloud_firestore/cloud_firestore.dart"],
        "backendClients": [{"name": "_db", "type": "FirebaseFirestore"}],
        "invocations": [
            {"method": "collection", "target": "_db", "arguments": ["'doctors'"],
             "source": "_db.collection('doctors')", "offset": 10},
            {"method": "where", "target": "_db.collection('doctors')",
             "arguments": ["'active'", "isEqualTo: true"],
             "source": "_db.collection('doctors').where('active', isEqualTo: true)", "offset": 40},
            {"method": "get", "target": "_db.collection('doctors').where('active', isEqualTo: true)",
             "arguments": [], "source": "_db.collection('doctors').where('active', isEqualTo: true).get()", "offset": 90},
        ],
    }
    calls = flutter_scan._scan_ast_firebase_calls(ast)
    assert calls == [{
        "kind": "collection", "target": "doctors", "ops": ["get"],
        "pos": 10, "group": False,
    }]


def test_ast_supabase_calls_extract_table_operations_and_filters():
    ast = {
        "imports": ["package:supabase_flutter/supabase_flutter.dart"],
        "backendClients": [{"name": "_client", "type": "SupabaseClient"}],
        "invocations": [
            {"method": "from", "target": "_client", "arguments": ["'orders'"],
             "source": "_client.from('orders')", "offset": 5},
            {"method": "select", "target": "_client.from('orders')",
             "arguments": ["'*'"], "source": "_client.from('orders').select('*')", "offset": 30},
            {"method": "eq", "target": "_client.from('orders').select('*')",
             "arguments": ["'user_id'", "userId"], "source": "_client.from('orders').select('*').eq('user_id', userId)", "offset": 60},
        ],
    }
    calls = flutter_scan._scan_ast_supabase_calls(ast)
    assert calls == [{
        "kind": "table", "target": "orders", "ops": ["select"],
        "pos": 5, "filters": ["user_id"], "dynamic": False,
    }]


def test_ast_rest_resolves_local_uri_variable_and_cross_file_string_constant():
    ast = {
        "networkImports": [{"uri": "package:http/http.dart", "prefix": "http"}],
        "networkClients": [{"name": "_http", "type": "http.Client"}],
        "variables": [{
            "name": "url", "initializer": "Uri.parse(AppConstants.cloudFunUrl)",
            "context": "method:send@100", "className": "", "offset": 120,
        }],
        "invocations": [{
            "method": "post", "target": "http", "arguments": ["url"],
            "context": "method:send@100", "offset": 160,
        }],
    }
    constants = {
        "AppConstants.cloudFunUrl":
            "'https://us-central1-test-medical-80e1b.cloudfunctions.net/app'"
    }
    calls = flutter_scan._scan_ast_rest_calls(ast, ast.get("imports", []), constants)
    assert calls[0]["target"] == "https://us-central1-test-medical-80e1b.cloudfunctions.net/app"


def test_ast_firestore_operations_are_scoped_to_enclosing_method():
    ast = {
        "imports": ["package:cloud_firestore/cloud_firestore.dart"],
        "backendClients": [{"name": "_db", "type": "FirebaseFirestore"}],
        "invocations": [
            {"method": "collection", "target": "_db", "arguments": ["'deals'"],
             "source": "_db.collection('deals')", "context": "method:create@1", "offset": 10},
            {"method": "add", "target": "_db.collection('deals')", "arguments": ["data"],
             "source": "_db.collection('deals').add(data)", "context": "method:create@1", "offset": 20},
            {"method": "collection", "target": "_db", "arguments": ["'deals'"],
             "source": "_db.collection('deals')", "context": "method:delete@100", "offset": 110},
            {"method": "delete", "target": "_db.collection('deals')", "arguments": [],
             "source": "_db.collection('deals').doc(id).delete()", "context": "method:delete@100", "offset": 120},
        ],
    }
    calls = flutter_scan._scan_ast_firebase_calls(ast)
    assert calls[0]["ops"] == ["add"]
    assert calls[1]["ops"] == ["delete"]



def test_data_flow_links_screen_state_repository_remote_source_and_backend_method(tmp_path):
    (tmp_path / 'pubspec.yaml').write_text(
        'name: data_flow_app\ndependencies:\n  flutter:\n    sdk: flutter\n  flutter_bloc: ^8.0.0\n  dio: ^5.0.0\n',
        encoding='utf-8',
    )
    lib = tmp_path / 'lib'
    lib.mkdir()
    (lib / 'orders.dart').write_text(
        "import 'package:dio/dio.dart';\n"
        "import 'package:flutter_bloc/flutter_bloc.dart';\n"
        'abstract class OrdersRepository {}\n'
        'class OrdersCubit extends Cubit<int> {\n'
        '  final OrdersRepository repository;\n'
        '  OrdersCubit(this.repository);\n'
        '}\n'
        'class OrdersRepositoryImpl implements OrdersRepository {\n'
        '  final OrdersRemoteDataSource remote;\n'
        '  OrdersRepositoryImpl(this.remote);\n'
        '}\n'
        'class OrdersRemoteDataSource {\n'
        '  final Dio dio;\n'
        '  OrdersRemoteDataSource(this.dio);\n'
        '  Future<void> loadOrders() async { await dio.get(\'/orders\'); }\n'
        '}\n'
        'class OrdersScreen extends StatelessWidget {\n'
        '  final OrdersCubit cubit;\n'
        '  const OrdersScreen({super.key, required this.cubit});\n'
        '}\n',
        encoding='utf-8',
    )
    result = flutter_scan.scan_flutter(str(tmp_path))
    edges = result['dataFlow']['edges']
    pairs = {(edge['from'], edge['to']) for edge in edges}
    assert ('OrdersScreen', 'OrdersCubit') in pairs
    assert ('OrdersCubit', 'OrdersRepositoryImpl') in pairs or ('OrdersCubit', 'OrdersRepository') in pairs
    assert ('OrdersRepositoryImpl', 'OrdersRemoteDataSource') in pairs
    assert ('OrdersRepository', 'OrdersRepositoryImpl') in pairs
    assert ('OrdersRepositoryImpl', 'OrdersRepository') not in pairs
    call = next(call for call in result['backendCalls'] if call['target'] == '/orders')
    assert call['owner'] == 'OrdersRemoteDataSource'
    assert call['method'] == 'loadOrders'
    assert any(edge['from'] == 'OrdersRemoteDataSource' and edge['to'] == 'rest:/orders'
               for edge in edges)



def test_ast_method_context_preserves_full_method_identifier():
    assert flutter_scan._ast_method_name('method:loadOrders@123') == 'loadOrders'
    assert flutter_scan._ast_method_name('function:buildDashboard@456') == 'buildDashboard'
    assert flutter_scan._ast_method_name('closure@789') is None



def test_fallback_method_name_reads_multiline_typed_declaration():
    source = '''class ClientRemoteDataSource {\n  Future<List<ClientModel>> getClients() async {\n    return <ClientModel>[];\n  }\n'''
    assert flutter_scan._fallback_method_name(source) == 'getClients'
