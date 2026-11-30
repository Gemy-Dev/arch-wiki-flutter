import 'package:dio/dio.dart';
import 'package:http/http.dart' as http;
import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

class BackendApiRepository {
  final Dio _dio = Dio();
  final http.Client _http = http.Client();
  final FirebaseFirestore _db = FirebaseFirestore.instance;
  final SupabaseClient _supabase = Supabase.instance.client;

  Future<void> load() async {
    await _dio.get('/v1/doctors');
    await _http.post(Uri.parse('/v1/orders'), body: {});
    await _db.collection('doctors').where('active', isEqualTo: true).get();
    await _supabase.from('orders').select('*').eq('status', 'open');
  }
}
