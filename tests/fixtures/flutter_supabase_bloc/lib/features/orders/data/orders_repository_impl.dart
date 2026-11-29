import 'package:supabase_flutter/supabase_flutter.dart';
class OrdersRepositoryImpl implements OrdersRepository {
  final SupabaseClient _client;
  OrdersRepositoryImpl(this._client);
  @override
  Future<List<OrderModel>> fetchOrders() async {
    final rows = await _client.from('orders').select('*, order_items(*)').eq('user_id', _client.auth.currentUser!.id).order('created_at');
    return rows.map(OrderModel.fromJson).toList();
  }
  @override
  Future<void> cancel(String id) async {
    await _client.from('orders').update({'status': 'cancelled'}).eq('id', id);
    await _client.rpc('restock_items', params: {'order_id': id});
  }
  Future<String> uploadReceipt(List<int> bytes) async {
    await _client.storage.from('receipts').uploadBinary('r.png', bytes);
    final res = await _dio.get('https://api.example.com/rates');
    return '';
  }
}
@freezed
class OrderModel with _$OrderModel { factory OrderModel.fromJson(Map<String, dynamic> j) => _$OrderModelFromJson(j); }
