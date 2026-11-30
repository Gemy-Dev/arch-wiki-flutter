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
