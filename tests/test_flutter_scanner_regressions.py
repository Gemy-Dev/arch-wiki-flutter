"""Regression tests for Flutter scanner semantics."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'templates'))
import flutter_scan  # noqa: E402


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
